"""Foundry IQ ナレッジグラフ デモ — バックエンド。

同じコーパス・同じ回答モデル（gpt-6.2-sol）で 2 つの検索パイプラインを比較する。
  * 通常検索: ナレッジソースが生成したチャンクインデックスにハイブリッド検索（上位 k 件）→ LLM 回答
  * ナレッジグラフ: ナレッジベース retrieve（graph search + 来歴ハイドレート）→ LLM 回答
回答は正解データ（data/eval/ground_truth.json）と機械的に照合し、Microsoft Decision で
質問ルーティングと根拠性（回答が証拠で支持されているか）を独立に判定する。
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import collections
import contextvars
import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

import httpx
from azure.identity.aio import DefaultAzureCredential
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import JSONResponse
from pydantic import BaseModel, Field

BASE = Path(__file__).resolve().parent
DATA = Path(os.getenv("DATA_DIR", BASE.parent.parent / "data"))
API = "2026-11-01-preview"
SEARCH = os.getenv("SEARCH_ENDPOINT", "").rstrip("/")
OPENAI = os.getenv("OPENAI_ENDPOINT", "").rstrip("/")
FOUNDRY = os.getenv("FOUNDRY_ENDPOINT", "").rstrip("/")
CHAT = os.getenv("CHAT_DEPLOYMENT", "gpt-6.2-sol")
DECISION = os.getenv("DECISION_DEPLOYMENT", "decision-1-1")
KS = os.getenv("KNOWLEDGE_SOURCE_NAME", "ks-supplychain-graph")
KB = os.getenv("KNOWLEDGE_BASE_NAME", "kb-supplychain-graph")
GRAPH = os.getenv("GRAPH_NAME", "supplychain")
TOP_K = int(os.getenv("BASELINE_TOP_K", "5"))
ALLOWED_EMAIL_DOMAIN = os.getenv("ALLOWED_EMAIL_DOMAIN", "").strip().lower().lstrip("@")
PUBLIC_PATHS = {"/health"}

app = FastAPI(title="Foundry IQ Knowledge Graph Demo")


def principal_emails(headers) -> set[str]:
    """Container Apps の組み込み認証が注入したヘッダーから、サインイン者のメール/UPN を集める。"""
    names = {headers.get("x-ms-client-principal-name", "")}
    raw = headers.get("x-ms-client-principal", "")
    if raw:
        try:
            claims = json.loads(base64.b64decode(raw + "=" * (-len(raw) % 4)))["claims"]
            names |= {c.get("val", "") for c in claims if c.get("typ", "").rsplit("/", 1)[-1] in {"preferred_username", "upn", "email", "emailaddress"}}
        except (binascii.Error, ValueError, KeyError, TypeError):
            pass
    return {n.strip().lower() for n in names if "@" in n}


@app.middleware("http")
async def require_email_domain(request, call_next):
    # 組み込み認証の背後での多層防御。許可ドメイン以外を有料の推論 API に到達させない
    if ALLOWED_EMAIL_DOMAIN and request.url.path not in PUBLIC_PATHS:
        emails = principal_emails(request.headers)
        if not emails:
            return JSONResponse({"detail": "サインインが必要です。"}, status_code=401)
        if not any(e.endswith("@" + ALLOWED_EMAIL_DOMAIN) for e in emails):
            return JSONResponse({"detail": f"@{ALLOWED_EMAIL_DOMAIN} のアカウントのみ利用できます。"}, status_code=403)
    return await call_next(request)
cred = DefaultAzureCredential()
http = httpx.AsyncClient(timeout=180)
_cache: dict[str, Any] = {}

GT = json.loads((DATA / "eval" / "ground_truth.json").read_text(encoding="utf-8"))["questions"]
GT_BY_ID = {q["id"]: q for q in GT}
CORPUS_TITLES = {}
for f in sorted((DATA / "corpus").glob("*.md")):
    first = f.read_text(encoding="utf-8").splitlines()[0].lstrip("# ").strip()
    CORPUS_TITLES[f.name] = first


# 1リクエストの間に実際に呼び出した Azure エンドポイントを記録し、アーキテクチャ図で再生する
_calls: contextvars.ContextVar[list | None] = contextvars.ContextVar("calls", default=None)


def _record(**hop) -> None:
    calls = _calls.get()
    if calls is not None:
        hop["seq"] = len(calls) + 1
        calls.append(hop)


def classify(method: str, url: str) -> str:
    path = url.split("?")[0]
    if "/retrieve" in path:
        return "search:retrieve"
    if "/docs/search" in path:
        return "search:docs"
    if "/chat/completions" in path:
        return "openai:chat"
    if "/systemone" in path:
        return "foundry:decision"
    if SEARCH and url.startswith(SEARCH):
        return "search:meta"
    return "other"


async def token(scope: str) -> str:
    key = f"tok:{scope}"
    t = _cache.get(key)
    target = "entra:search" if "search.azure.com" in scope else "entra:cognitive"
    t0 = time.perf_counter()
    cached = bool(t and t.expires_on - time.time() >= 300)
    if not cached:
        t = await cred.get_token(scope)
        _cache[key] = t
    _record(key=target, method="TOKEN", path=scope, status=200, cached=cached,
            ms=int((time.perf_counter() - t0) * 1000))
    return t.token


async def call(method: str, url: str, scope: str, body: dict | None = None, retries: int = 4) -> dict:
    for attempt in range(retries):
        auth = await token(scope)
        t0 = time.perf_counter()
        try:
            r = await http.request(method, url, json=body, headers={
                "Authorization": f"Bearer {auth}", "Content-Type": "application/json"})
        except httpx.TransportError as e:
            raise HTTPException(503, f"Azure への通信に失敗しました: {e.__class__.__name__}") from e
        _record(key=classify(method, url), method=method, path=url.split("?")[0].split("://", 1)[-1],
                status=r.status_code, ms=int((time.perf_counter() - t0) * 1000), attempt=attempt + 1,
                req_bytes=len(json.dumps(body, ensure_ascii=False).encode()) if body is not None else 0,
                resp_bytes=len(r.content))
        if r.status_code in (429, 502, 503) and attempt < retries - 1:
            await asyncio.sleep(float(r.headers.get("retry-after", 4 * (attempt + 1))))
            continue
        if r.status_code >= 400:
            raise HTTPException(r.status_code, f"{method} {url.split('?')[0]} -> {r.text[:1500]}")
        return r.json() if r.content else {}
    return {}


def s_url(path: str) -> str:
    return f"{SEARCH}/{path}{'&' if '?' in path else '?'}api-version={API}"


async def search(method: str, path: str, body: dict | None = None) -> dict:
    return await call(method, s_url(path), "https://search.azure.com/.default", body)


async def resources() -> dict:
    """ナレッジソースが自動生成したインデックス（チャンク / グラフ）を取得してキャッシュする。"""
    if "res" not in _cache:
        ks = await search("GET", f"knowledgesources('{KS}')")
        res = (ks.get("azureBlobParameters") or {}).get("createdResources") or {}
        idx = await search("GET", f"indexes('{res['index']}')")
        fields = idx.get("fields", [])
        res["vectorField"] = next((f["name"] for f in fields if f.get("dimensions")), None)
        res["semantic"] = ((idx.get("semantic") or {}).get("configurations") or [{}])[0].get("name")
        res["fields"] = [f["name"] for f in fields]
        _cache["res"] = res
    return _cache["res"]


def doc_name(url_or_id: str | None) -> str | None:
    if not url_or_id:
        return None
    m = re.search(r"(d\d{2}_[A-Za-z0-9_]+\.md)", url_or_id)
    if not m and re.fullmatch(r"[A-Za-z0-9_\-]+\d", url_or_id):
        # インデクサーの base64 キー（URL セーフ、末尾の数字はパディング数）を復号
        try:
            raw = url_or_id[:-1] + "=" * int(url_or_id[-1])
            m = re.search(r"(d\d{2}_[A-Za-z0-9_]+\.md)", base64.urlsafe_b64decode(raw).decode("utf-8", "ignore"))
        except (ValueError, binascii.Error):
            return None
    return m.group(1) if m else None


# ---------------------------------------------------------------- LLM
ANSWER_SYSTEM = """あなたは自動車メーカーの品質保証部門を支援する調査アナリストです。
与えられた【証拠】だけを根拠に日本語で回答してください。証拠に書かれていないことは推測せず「証拠からは判断できない」と明記します。
会社が部品を製造し別の会社へ納入しているという別々の関係だけでは、その部品をその会社へ納入した証拠にはなりません。
部品と納入先の組み合わせを述べる際は、その組み合わせが原文に記されているか確認してください。確認できなければ断定しません。
出力は次の JSON のみ:
{"answer": "結論を先に述べた回答（Markdown 可、300字以内）",
 "answer_items": ["質問への直接の答えとなる固有名（車種・会社・人物・ロット等）。否定の答えなら空配列"],
 "path": ["結論に至る関係の連鎖を順に並べた固有名（例: 事故→ロット→素材→部品→ユニット→車種）"],
 "citations": ["根拠に使った文書ファイル名"],
 "confidence": "高|中|低"}"""


async def chat_json(system: str, user: str) -> tuple[dict, dict]:
    t0 = time.perf_counter()
    r = await call("POST", f"{OPENAI}/openai/v1/chat/completions", "https://cognitiveservices.azure.com/.default", {
        "model": CHAT,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
        "max_completion_tokens": 4000,
    })
    content = r["choices"][0]["message"]["content"]
    try:
        out = json.loads(content)
    except json.JSONDecodeError as e:
        raise HTTPException(502, "回答モデルから有効な JSON が返されませんでした。") from e
    if not isinstance(out, dict) or not isinstance(out.get("answer"), str) or any(
        not isinstance(out.get(k), list) or not all(isinstance(v, str) for v in out[k])
        for k in ("answer_items", "path", "citations")
    ):
        raise HTTPException(502, "回答モデルの JSON が指定の回答形式を満たしていません。")
    usage = r.get("usage", {})
    return out, {"ms": int((time.perf_counter() - t0) * 1000), "tokens": usage.get("total_tokens")}


# ---------------------------------------------------------------- 通常検索
async def run_baseline(question: str, top_k: int = TOP_K) -> dict:
    t0 = time.perf_counter()
    res = await resources()
    body: dict[str, Any] = {"search": question, "top": top_k, "select": "uid,snippet,snippet_parent_id,blob_url"}
    if res.get("vectorField"):
        body["vectorQueries"] = [{"kind": "text", "text": question, "fields": res["vectorField"], "k": 50}]
    if res.get("semantic"):
        body.update({"queryType": "semantic", "semanticConfiguration": res["semantic"]})
    body["select"] = ",".join(x for x in body["select"].split(",") if x in res["fields"])
    hits = (await search("POST", f"indexes('{res['index']}')/docs/search", body)).get("value", [])
    evidence = [{"doc": doc_name(h.get("blob_url") or h.get("snippet_parent_id")), "text": h.get("snippet", ""),
                 "score": h.get("@search.rerankerScore") or h.get("@search.score")} for h in hits]
    search_ms = int((time.perf_counter() - t0) * 1000)
    ctx = "\n\n".join(f"[{i + 1}] 出典: {e['doc']}\n{e['text']}" for i, e in enumerate(evidence))
    out, meta = await chat_json(ANSWER_SYSTEM, f"【質問】{question}\n\n【証拠】\n{ctx}")
    return {"mode": "search", "evidence": evidence, "answer": out, "timing": {"retrieve_ms": search_ms, "llm_ms": meta["ms"]},
            "tokens": meta["tokens"], "trace": [{"step": "ハイブリッド検索", "detail": f"上位 {top_k} チャンク（キーワード + ベクトル{' + セマンティック再ランク' if res.get('semantic') else ''}）"}]}


# ---------------------------------------------------------------- ナレッジグラフ
async def run_graph(question: str) -> dict:
    t0 = time.perf_counter()
    body = {
        "messages": [{"role": "user", "content": [{"type": "text", "text": question}]}],
        "includeActivity": True,
        "outputMode": "extractiveData",
        "maxRuntimeInSeconds": 90,
        "knowledgeSourceParams": [{
            "kind": "azureBlob", "knowledgeSourceName": KS, "includeReferences": True,
            "includeReferenceSourceData": True, "failOnError": False,
            "graphParameters": {"includeQuery": True, "provenance": {
                "kind": "hydrate", "hydrateDocuments": {"select": "uid,snippet,snippet_parent_id,blob_url", "top": 12}}},
        }],
    }
    r = await search("POST", f"knowledgebases('{KB}')/retrieve", body)
    retrieve_ms = int((time.perf_counter() - t0) * 1000)

    # GQL と経路（活動ログ）
    gqls, trace = [], []
    for a in r.get("activity", []):
        t = a.get("type", "")
        q = a.get("graphSearchArguments") or a.get("searchArguments") or {}
        if t == "modelQueryPlanning":
            trace.append({"step": "クエリ計画（LLM）", "detail": f"{(a.get('model') or {}).get('modelName', '')}", "ms": a.get("elapsedMs")})
        elif t == "graphSearch":
            if q.get("gql"):
                gqls.append(q["gql"])
            trace.append({"step": "自然言語 → GQL 変換", "detail": q.get("naturalLanguageQuery", ""), "ms": q.get("modelElapsedMs")})
            trace.append({"step": "グラフ探索（GQL 実行）", "detail": f"結果 {a.get('count')} 行 / 試行 {q.get('attempts')} 回 / {q.get('outcome')}",
                          "ms": (a.get("elapsedMs") or 0) - (q.get("modelElapsedMs") or 0)})
        elif t and t != "agenticReasoning":
            trace.append({"step": t, "detail": (q.get("search") if isinstance(q, dict) else "") or "", "count": a.get("count"), "ms": a.get("elapsedMs")})

    # グラフ結果の表（columns/rows）と、来歴としてハイドレートされた根拠チャンク
    columns, rows, evidence = [], [], []
    for ref in r.get("references", []):
        sd = ref.get("sourceData") or {}
        if not isinstance(sd, dict):
            continue
        if "rows" in sd:
            for c in sd.get("columns") or []:
                if c not in columns:
                    columns.append(c)
            rows.extend(sd.get("rows") or [])
        elif sd.get("snippet"):
            evidence.append({"doc": doc_name(sd.get("blob_url") or sd.get("snippet_parent_id")), "text": sd["snippet"]})
    seen, uniq = set(), []
    for e in evidence:
        k = (e["doc"], e["text"][:80])
        if k not in seen:
            seen.add(k)
            uniq.append(e)
    evidence = uniq

    hits: list[str] = []
    for row in rows:
        for v in row.values():
            for x in (v if isinstance(v, list) else [v]):
                if isinstance(x, str) and x and len(x) < 40 and x not in hits:
                    hits.append(x)

    ctx = ("■ グラフ探索の結果（複数 GQL の返却行。列が異なる結果は共通の識別子で照合する）\n" + json.dumps({"columns": columns, "rows": rows[:80]}, ensure_ascii=False)
           + "\n\n■ 経路の根拠チャンク\n" + "\n\n".join(f"出典: {e['doc']}\n{e['text']}" for e in evidence))
    out, meta = await chat_json(ANSWER_SYSTEM, f"【質問】{question}\n\n【証拠（ナレッジグラフ検索の結果）】\n{ctx[:60000]}")
    return {"mode": "graph", "evidence": evidence, "columns": columns, "rows": rows[:80], "hits": hits, "edges": [], "gql": gqls,
            "answer": out, "timing": {"retrieve_ms": retrieve_ms, "llm_ms": meta["ms"]}, "tokens": meta["tokens"],
            "trace": trace}


# ---------------------------------------------------------------- Microsoft Decision
async def decision(state: str, questions: dict) -> dict:
    t0 = time.perf_counter()
    r = await call("POST", f"{FOUNDRY}/providers/microsoft/v1/systemone", "https://cognitiveservices.azure.com/.default",
                   {"model": DECISION, "state": state, "questions": questions}, retries=3)
    return {"answers": r.get("answers", r), "ms": int((time.perf_counter() - t0) * 1000)}


async def route(question: str) -> dict:
    return await decision(
        f"社内文書検索システムに次の質問が来た。文書は自動車サプライチェーン（素材・ロット・部品・ユニット・車種・工場・会社・人物）"
        f"に関する15件の報告書・仕様書・メール・議事録で、事実は複数の文書に分散している。\n質問: {question}",
        {"strategy": {"type": "choice",
                      "instructions": "この質問に正しく答えるために最も適した検索方式を選べ。",
                      "criteria": {
                          "graph": "複数の文書にまたがる関係を何段もたどる、影響範囲を列挙する、共通点や責任者を関係から特定する必要がある",
                          "search": "1つの文書の1か所に答えが書かれており、キーワードや意味の近さで見つければ十分"}}})


async def grounded(question: str, result: dict) -> dict:
    ev = "\n".join(f"- ({e.get('doc')}) {e.get('text', '')[:600]}" for e in result.get("evidence", [])[:25])
    if result.get("rows"):
        ev += "\nグラフ探索の結果行:\n" + "\n".join(json.dumps(x, ensure_ascii=False) for x in result["rows"][:40])
    return await decision(
        f"質問: {question}\n\n回答: {result['answer'].get('answer', '')}\n\n検索で得られた証拠:\n{ev}",
        {"supported": {"type": "noul",
                       "instructions": "回答の結論（列挙された対象を含む）が、上の証拠だけで裏付けられているかを判定せよ。証拠にない飛躍や推測があれば偽。",
                       "criteria": {"true": "結論のすべてが証拠で裏付けられている", "false": "証拠で裏付けられない主張や欠落がある"}}})


# ---------------------------------------------------------------- 採点
def norm(s: str) -> str:
    return re.sub(r"[\s　・]", "", s or "")


def score(qid: str | None, result: dict) -> dict | None:
    q = GT_BY_ID.get(qid or "")
    if not q:
        return None
    ans = result["answer"]
    items = norm(" ".join(ans.get("answer_items") or []))
    text = items if qid in {"Q1", "Q3", "Q4", "Q5", "Q10"} else norm(
        " ".join([ans.get("answer", ""), *ans.get("path", [])])
    )
    hits = [any(norm(alt) in text for alt in group) for group in q["expected"]]
    sequence_ok = True
    if qid == "Q2":
        def in_order(source: str) -> bool:
            pos = 0
            for group in q["expected"]:
                matches = [(source.find(norm(alt), pos), norm(alt)) for alt in group]
                matches = [(index, alt) for index, alt in matches if index >= 0]
                if not matches:
                    return False
                index, alt = min(matches)
                pos = index + len(alt)
            return True
        sequence_ok = any(in_order(norm(source)) for source in (
            ans.get("answer", ""), " ".join(ans.get("path") or [])
        ))
    forbidden_text = items
    if qid == "Q2":
        forbidden_text += norm(" ".join(ans.get("path") or []))
    bad = [f for f in q["forbidden"] if norm(f) in forbidden_text]
    docs = {e["doc"] for e in result.get("evidence", []) if e.get("doc")}
    cov = [d for d in q["required_docs"] if d in docs]
    return {
        "correct": all(hits) and not bad and sequence_ok,
        "recall": round(sum(hits) / len(hits), 2),
        "matched": [g[0] for g, h in zip(q["expected"], hits) if h],
        "missing": [g[0] for g, h in zip(q["expected"], hits) if not h],
        "forbidden_hit": bad,
        "sequence_ok": sequence_ok,
        "evidence_coverage": round(len(cov) / len(q["required_docs"]), 2),
        "evidence_docs_found": cov,
        "evidence_docs_missing": [d for d in q["required_docs"] if d not in docs],
    }


# ---------------------------------------------------------------- API
class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=1200)
    qid: str | None = None
    judge: bool = True
    top_k: int = Field(default=TOP_K, ge=1, le=15)


@app.exception_handler(HTTPException)
async def api_error(_request, exc: HTTPException):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code, headers=exc.headers)


async def _run(fn, req: Ask) -> dict:
    calls: list = []
    _calls.set(calls)
    res = await fn(req.question)
    # 自由質問に既知の qid を付けても、別の問題の正解データでは採点しない。
    q = GT_BY_ID.get(req.qid or "")
    res["score"] = score(req.qid, res) if q and req.question == q["question"] else None
    if req.judge:
        try:
            res["grounded"] = await grounded(req.question, res)
        except HTTPException as e:
            res["grounded"] = {"error": e.detail}
    res["calls"] = calls
    return res


@app.post("/api/ask/search")
async def ask_search(req: Ask):
    return await _run(lambda question: run_baseline(question, req.top_k), req)


@app.post("/api/ask/graph")
async def ask_graph(req: Ask):
    return await _run(run_graph, req)


@app.post("/api/route")
async def ask_route(req: Ask):
    calls: list = []
    _calls.set(calls)
    return {**await route(req.question), "calls": calls}


def architecture_names() -> dict[str, str]:
    """Bicep の命名規則（<接頭辞>-<token>）と実行環境の設定値から、実リソース名を解決する。"""
    host = SEARCH.split("://", 1)[-1].split(".")[0]
    tok = host[5:] if host.startswith("srch-") else "<token>"
    return {"token": tok, "kb": KB, "ks": KS, "graph": GRAPH, "chat": CHAT, "decision": DECISION,
            "iq": os.getenv("IQ_MODEL", "gpt-6.1-sol"), "embedding": os.getenv("EMBEDDING_DEPLOYMENT", "text-embedding-3-small"),
            "app": os.getenv("CONTAINER_APP_NAME", f"ca-web-{tok}"), "revision": os.getenv("CONTAINER_APP_REVISION", "local"),
            "api": API, "topk": str(TOP_K)}


def fill(value: Any, names: dict[str, str]) -> Any:
    if isinstance(value, str):
        return re.sub(r"\{(\w+)\}", lambda m: names.get(m.group(1), m.group(0)), value)
    if isinstance(value, list):
        return [fill(v, names) for v in value]
    if isinstance(value, dict):
        return {k: fill(v, names) for k, v in value.items()}
    return value


@app.get("/api/architecture")
async def architecture():
    spec = json.loads((DATA / "architecture.json").read_text(encoding="utf-8"))
    names = architecture_names()
    return {**fill(spec, names), "resolved": names}


@app.get("/api/questions")
async def questions():
    return [{k: q[k] for k in ("id", "type", "type_label", "title", "question", "strategy", "reasoning_path", "required_docs",
                               "forbidden_note")} for q in GT]


@app.get("/api/corpus")
async def corpus():
    return [{"doc": k, "title": v} for k, v in CORPUS_TITLES.items()]


@app.get("/api/corpus/{name}")
async def corpus_doc(name: str):
    p = DATA / "corpus" / Path(name).name
    if not p.exists():
        raise HTTPException(404)
    return {"doc": p.name, "text": p.read_text(encoding="utf-8")}


@app.get("/api/graph")
async def graph():
    """グラフインデックスの全 triple（可視化用）。"""
    if "graph" in _cache:
        return _cache["graph"]
    res = await resources()
    gi = res.get("graphIndex")
    if not gi:
        raise HTTPException(503, "グラフインデックスがまだ作成されていません")
    triples, skip = [], 0
    while True:
        page = await search("POST", f"indexes('{gi}')/docs/search", {
            "search": "*", "top": 1000, "skip": skip,
            "select": "subject,subject_type,predicate,object,object_type,parent_id"})
        rows = page.get("value", [])
        triples += rows
        if len(rows) < 1000:
            break
        skip += 1000
    nodes: dict[str, dict] = {}
    edges = []
    for t in triples:
        s, o = t.get("subject"), t.get("object")
        if not s or not o:
            continue
        for name, typ in ((s, t.get("subject_type")), (o, t.get("object_type"))):
            n = nodes.setdefault(name, {"id": name, "type": typ or "Entity", "docs": set(), "degree": 0})
            n["degree"] += 1
            if doc_name(t.get("parent_id")):
                n["docs"].add(doc_name(t.get("parent_id")))
        edges.append({"source": s, "target": o, "predicate": t.get("predicate"), "doc": doc_name(t.get("parent_id"))})
    out = {"nodes": [{**n, "docs": sorted(n["docs"])} for n in nodes.values()], "edges": edges, "graphIndex": gi}
    _cache["graph"] = out
    return out


@app.get("/api/info")
async def info():
    res = await resources()
    return {"chat": CHAT, "iqModel": os.getenv("IQ_MODEL", "gpt-6.1-sol"), "decision": DECISION, "knowledgeSource": KS, "knowledgeBase": KB, "graphName": GRAPH,
            "chunkIndex": res.get("index"), "graphIndex": res.get("graphIndex"), "topK": TOP_K,
            "semantic": res.get("semantic"), "docs": len(CORPUS_TITLES)}


@app.get("/api/ontology")
async def ontology():
    return json.loads((DATA / "ontology.json").read_text(encoding="utf-8"))


def _alias_key(name: str) -> str:
    return re.sub(r"株式会社|[\s　の]", "", name)


def ingestion_checks(snap: dict, onto: dict, corpus: dict[str, str]) -> list[dict]:
    """スナップショット（Azure の実応答）を、ローカル原本とオントロジーで機械的に照合する。"""
    checks: list[dict] = []

    def add(cid: str, label: str, ok: bool | None, detail: str, evidence: Any = None):
        checks.append({"id": cid, "label": label, "status": "pass" if ok else ("warn" if ok is None else "fail"),
                       "detail": detail, "evidence": evidence})

    pages: dict[str, list[dict]] = {}
    for c in snap.get("chunks", []):
        pages.setdefault(c["doc"], []).append(c)
    unify = lambda s: s.replace("\r\n", "\n").strip()
    same = [d for d, text in corpus.items()
            if d in pages and unify("".join(p["text"] for p in sorted(pages[d], key=lambda p: p["page"]))) == unify(text)]
    add("corpus", "チャンク本文 = ローカル原本", len(same) == len(corpus) == len(pages),
        f"{len(same)}/{len(corpus)} 文書が改行コードと末尾空白を除いて一致（索引側 {len(pages)} 文書）",
        sorted(set(corpus) ^ set(same)))

    deployed = ((snap.get("knowledgeSource", {}).get("azureBlobParameters") or {}).get("graphExtraction") or {}).get("ontology", {})
    local = hashlib.sha256(json.dumps(onto, ensure_ascii=False).encode("utf-8")).hexdigest()
    add("ontology-hash", "デプロイ済みオントロジー = data/ontology.json", deployed.get("sha256") == local,
        f"SHA-256 {local[:12]}… / デプロイ側 {str(deployed.get('sha256'))[:12]}…")

    props = {x["@id"].split(":")[-1]: (x["rdfs:domain"]["@id"].split(":")[-1], x["rdfs:range"]["@id"].split(":")[-1])
             for x in onto.get("@graph", []) if "rdfs:domain" in x}
    triples = snap.get("triples", [])
    bad = [f"({t['subject_type']}){t['subject']} -{t['predicate']}-> ({t['object_type']}){t['object']}"
           for t in triples if props.get(t["predicate"]) != (t["subject_type"], t["object_type"])]
    add("domain-range", "全トリプルがオントロジーの domain / range に適合", not bad,
        f"{len(triples) - len(bad)}/{len(triples)} 件が適合", bad[:20])
    used = {t["predicate"] for t in triples}
    add("predicates", "定義した関係がすべて抽出された", used >= set(props),
        f"{len(used & set(props))}/{len(props)} 種類を使用", sorted(set(props) - used))

    run = snap.get("indexerRun", {})
    add("sync", "インデクサーが全原本を失敗なく処理",
        run.get("status") == "success" and run.get("itemsProcessed") == len(corpus) and not run.get("itemsFailed") and not run.get("errors"),
        f"処理 {run.get('itemsProcessed')} / 失敗 {run.get('itemsFailed')} / エラー {len(run.get('errors') or [])}")
    if run.get("warningCount"):
        add("warnings", "警告", None, f"{run['warningCount']} 件（内容は取り込みステップを参照）",
            [{"name": g["name"], "count": g["count"]} for g in run.get("warningGroups", [])])

    by_doc = collections.Counter(t["doc"] for t in triples)
    add("provenance", "全トリプルの来歴が原本に解決できる", all(t.get("doc") in corpus for t in triples),
        f"{sum(by_doc.values())} 件が {len(by_doc)} 文書に帰属")
    empty = sorted(set(corpus) - set(by_doc))
    add("no-triples", "トリプルが抽出されなかった文書", None if empty else True,
        ("、".join(empty) + " はオントロジーの型に合うエンティティを含まない") if empty else "なし", empty)

    # 同じ型で、正規化した名前の一方が他方を含むノードを同じ組にまとめる（union-find）
    nodes = sorted({(t[s], t[f"{s}_type"]) for t in triples for s in ("subject", "object")})
    parent = {n: n for n in nodes}

    def root(n):
        while parent[n] != n:
            n = parent[n]
        return n
    for a in nodes:
        for b in nodes:
            ka, kb = _alias_key(a[0]), _alias_key(b[0])
            if a < b and a[1] == b[1] and min(len(ka), len(kb)) >= 2 and (ka in kb or kb in ka):
                parent[root(b)] = root(a)
    grouped: dict[tuple[str, str], list[str]] = {}
    for n in nodes:
        grouped.setdefault(root(n), []).append(n[0])
    alias = [{"type": r[1], "names": v} for r, v in sorted(grouped.items(), key=lambda x: (x[0][1], x[0][0])) if len(v) > 1]
    add("aliases", "表記揺れで分かれたノード（自動統合されない）", None if alias else True,
        f"{len(alias)} 組。グラフ照会では CONTAINS や別名展開で補う", alias)

    facts: dict[str, set[str]] = {}
    for t in triples:
        facts.setdefault(t["edge_hash"], set()).add(t["doc"])
    multi = sum(1 for d in facts.values() if len(d) > 1)
    add("corroboration", "複数文書で裏付けられた事実", True,
        f"アサーション {len(triples)} 件 → 一意の事実（edge_hash）{len(facts)} 件。うち {multi} 件は 2 文書以上から抽出")
    return checks


@app.get("/api/ingestion")
async def ingestion():
    p = DATA / "ingestion" / "snapshot.json"
    if not p.exists():
        raise HTTPException(404, "取り込みスナップショットがありません。scripts/export_ingestion_snapshot.py を実行してください。")
    snap = json.loads(p.read_text(encoding="utf-8"))
    onto = json.loads((DATA / "ontology.json").read_text(encoding="utf-8"))
    corpus = {f.name: f.read_text(encoding="utf-8") for f in sorted((DATA / "corpus").glob("*.md"))}
    return {**fill(snap, architecture_names()), "ontology": onto, "checks": ingestion_checks(snap, onto, corpus)}


@app.get("/health")
async def health():
    return {"status": "ok"}


class RevalidatedStaticFiles(StaticFiles):
    # 再デプロイ後に古い app.js が使われないよう、毎回 ETag で再検証させる
    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static", RevalidatedStaticFiles(directory=BASE / "static"), name="static")


@app.get("/")
async def index():
    return FileResponse(BASE / "static" / "index.html", headers={"Cache-Control": "no-cache"})
