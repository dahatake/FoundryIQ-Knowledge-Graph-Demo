"""Foundry IQ のナレッジ（エンティティグラフ付きナレッジソース + ナレッジベース）を構築する。

azd の postprovision フックから実行される。単体実行も可能:
    python scripts/setup_knowledge.py            # 未作成なら作成、作成済みなら同期状態を確認
    python scripts/setup_knowledge.py --recreate # ナレッジソース/ベースを削除して作り直す（オントロジー変更時）
"""
from __future__ import annotations

import argparse
import collections
from datetime import datetime
import ipaddress
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

if __package__:
    from .upload_via_container import upload_via_container
else:
    from upload_via_container import upload_via_container

ROOT = Path(__file__).resolve().parent.parent
API = "2026-11-01-preview"
SEARCH_SCOPE = "https://search.azure.com/.default"
STORAGE_SCOPE = "https://storage.azure.com/.default"
ARM_SCOPE = "https://management.azure.com/.default"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)


def load_env() -> dict[str, str]:
    env = dict(os.environ)
    if "SEARCH_ENDPOINT" not in env:
        out = subprocess.run(["azd", "env", "get-values", "--output", "json"], capture_output=True, text=True, shell=os.name == "nt")
        if out.returncode == 0:
            env.update(json.loads(out.stdout))
    for key in ["SEARCH_ENDPOINT", "STORAGE_ACCOUNT_NAME", "STORAGE_RESOURCE_ID", "CORPUS_CONTAINER", "OPENAI_ENDPOINT",
                "CHAT_DEPLOYMENT", "CHAT_MODEL", "IQ_DEPLOYMENT", "IQ_MODEL", "EMBEDDING_DEPLOYMENT", "EMBEDDING_MODEL",
                "KNOWLEDGE_SOURCE_NAME", "KNOWLEDGE_BASE_NAME", "GRAPH_NAME"]:
        if not env.get(key):
            sys.exit(f"環境変数 {key} が見つかりません。先に `azd provision` を実行してください。")
    return env


class Client:
    def __init__(self, env: dict[str, str]):
        self.env = env
        self.http = httpx.Client(timeout=120)
        self.search = env["SEARCH_ENDPOINT"].rstrip("/")
        self._tokens: dict[str, tuple[str, float]] = {}

    def _token(self, scope: str) -> str:
        # azure-identity（cryptography）に依存しないよう、azd / az CLI のトークンを使う（ARM64 Windows 等でも動作）
        tok, exp = self._tokens.get(scope, ("", 0))
        if time.time() < exp - 300:
            return tok
        cmds = [["azd", "auth", "token", "--scope", scope, "--output", "json"],
                ["az", "account", "get-access-token", "--scope", scope, "--output", "json"]]
        for cmd in cmds:
            out = subprocess.run(cmd, capture_output=True, text=True, shell=os.name == "nt")
            if out.returncode == 0:
                d = json.loads(out.stdout)
                tok = d.get("token") or d.get("accessToken")
                try:
                    if "expires_on" in d:
                        expires = float(d["expires_on"])
                    elif isinstance(d.get("expiresOn"), str):
                        expires = datetime.fromisoformat(d["expiresOn"].replace("Z", "+00:00")).timestamp()
                    else:
                        continue
                except (TypeError, ValueError):
                    continue
                if isinstance(tok, str) and tok and math.isfinite(expires) and expires > time.time():
                    self._tokens[scope] = (tok, expires)
                    return tok
        sys.exit(f"アクセストークンを取得できません（{scope}）。`azd auth login` を実行してください。")

    def _h(self, scope: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token(scope)}", "Content-Type": "application/json"}

    def request(self, method: str, path: str, body: dict | None = None,
                ok=(200, 201, 202, 204), retry_forbidden=True) -> httpx.Response:
        url = f"{self.search}/{path}{'&' if '?' in path else '?'}api-version={API}"
        r: httpx.Response | None = None
        for attempt in range(20):
            try:
                r = self.http.request(method, url, headers=self._h(SEARCH_SCOPE), json=body)
            except httpx.TransportError as e:
                if attempt >= 8:
                    raise
                print(f"  … 通信エラー ({e.__class__.__name__}) 10 秒後に再試行")
                time.sleep(10)
                continue
            # ロール割り当ての反映待ち（最大 ~5 分）
            if r.status_code == 403 and retry_forbidden and attempt < 19:
                print(f"  … RBAC の反映待ち ({method} {path}) 15 秒後に再試行")
                time.sleep(15)
                continue
            if (r.status_code == 429 or r.status_code >= 500) and attempt < 8:
                time.sleep(10)
                continue
            break
        if r is None:
            raise RuntimeError(f"{method} {path}: 応答を取得できませんでした。")
        if r.status_code not in ok:
            raise RuntimeError(f"{method} {path} -> {r.status_code}\n{r.text[:2000]}")
        return r

    def s(self, method: str, path: str, body: dict | None = None, ok=(200, 201, 202, 204), retry_forbidden=True):
        r = self.request(method, path, body, ok, retry_forbidden)
        return r.json() if r.content else {}

    def allow_deployer_ip(self):
        """NSP の受信規則に、デプロイ実行者の現在のグローバル IP を追加する（コーパスのアップロード用）。"""
        profile = self.env.get("NSP_PROFILE_ID")
        if not profile:
            return
        ip_response = httpx.get("https://api.ipify.org", timeout=30)
        ip_response.raise_for_status()
        ip = ipaddress.ip_address(ip_response.text.strip())
        cidrs = {f"{ip}/{ip.max_prefixlen}"}
        cidrs.update(str(ipaddress.ip_network(value.strip(), strict=False))
                     for value in self.env.get("DEMO_ALLOWED_CIDR", "").split(",") if value.strip())
        if any(ipaddress.ip_network(value).prefixlen == 0 for value in cidrs):
            raise ValueError("NSP のアップロード許可範囲に全インターネットは指定できません。")
        url = f"https://management.azure.com{profile}/accessRules/allow-deployer?api-version=2024-07-01"
        body = {"location": self.env.get("AZURE_LOCATION", "japaneast"),
                "properties": {"direction": "Inbound", "addressPrefixes": sorted(cidrs)}}
        r = self.http.put(url, headers=self._h("https://management.azure.com/.default"), json=body)
        if r.status_code not in (200, 201):
            raise RuntimeError(f"NSP 規則の追加に失敗: {r.status_code} {r.text[:500]}")
        print(f"  ✓ NSP にデプロイ実行者の許可 CIDR {len(cidrs)} 件を設定（反映まで最大数分）")

    def upload_corpus(self):
        acct, container = self.env["STORAGE_ACCOUNT_NAME"], self.env["CORPUS_CONTAINER"]
        files = sorted((ROOT / "data" / "corpus").glob("*.md"))
        if not files:
            raise RuntimeError("アップロードするコーパスが見つかりません。")
        print(f"[1/4] コーパス {len(files)} 件を Blob ({acct}/{container}) にアップロード")
        self.allow_deployer_ip()
        for f in files:
            url = f"https://{acct}.blob.core.windows.net/{container}/{f.name}"
            r = None
            for attempt in range(40):
                h = self._h(STORAGE_SCOPE)
                h.update({"x-ms-version": "2023-11-03", "x-ms-blob-type": "BlockBlob",
                          "Content-Type": "text/markdown; charset=utf-8"})
                try:
                    r = self.http.put(url, headers=h, content=f.read_bytes())
                except httpx.TransportError as e:
                    print(f"  … ネットワークエラー（{e}）。10 秒後に再試行")
                    time.sleep(10)
                    continue
                if r.status_code == 403 and r.headers.get("x-ms-error-code") == "AuthorizationFailure":
                    if self.env.get("ALLOW_CONTAINER_UPLOAD", "").lower() != "true":
                        raise RuntimeError(
                            "NSP がローカル接続を拒否しました。Container Apps 経由の投入は実環境での"
                            "一括検証が未完了のため既定では無効です。検証を承認した場合のみ"
                            " ALLOW_CONTAINER_UPLOAD=true を指定してください。"
                        )
                    print("  … NSP がローカル接続を拒否したため、期限付き権限で Container Apps から投入")
                    upload_via_container(self.http, lambda: self._h(ARM_SCOPE), self.env, files)
                    print("  ✓ アップロード完了")
                    return
                if r.status_code == 403 and attempt < 39:
                    print(f"  … RBAC / ネットワーク境界の反映待ち（{r.headers.get('x-ms-error-code')}）15 秒後に再試行")
                    time.sleep(15)
                    continue
                break
            if r is None or r.status_code not in (200, 201):
                raise RuntimeError(f"upload {f.name} -> {getattr(r, 'status_code', None)} {getattr(r, 'text', '')[:500]}")
        print("  ✓ アップロード完了")


def knowledge_source_body(env: dict[str, str]) -> dict:
    ontology = json.loads((ROOT / "data" / "ontology.json").read_text(encoding="utf-8"))
    model = lambda dep, name: {"kind": "azureOpenAI", "azureOpenAIParameters": {
        "resourceUri": env["OPENAI_ENDPOINT"].rstrip("/"), "deploymentId": dep, "modelName": name}}
    return {
        "name": env["KNOWLEDGE_SOURCE_NAME"],
        "kind": "azureBlob",
        "description": "架空の自動車サプライチェーン（素材→部品→ユニット→車種→工場）とリコール調査に関する日本語文書。",
        "azureBlobParameters": {
            "connectionString": f"ResourceId={env['STORAGE_RESOURCE_ID']};",
            "containerName": env["CORPUS_CONTAINER"],
            "ingestionParameters": {
                "contentExtractionMode": "minimal",
                "disableImageVerbalization": True,
                "chatCompletionModel": model(env["IQ_DEPLOYMENT"], env["IQ_MODEL"]),
                "embeddingModel": model(env["EMBEDDING_DEPLOYMENT"], env["EMBEDDING_MODEL"]),
            },
            "graphExtraction": {
                "graphName": env["GRAPH_NAME"],
                "pageDegreeOfParallelism": 2,
                "ontology": {"kind": "inline", "name": "supplychain-recall", "value": json.dumps(ontology, ensure_ascii=False)},
            },
        },
    }


def knowledge_base_body(env: dict[str, str]) -> dict:
    return {
        "name": env["KNOWLEDGE_BASE_NAME"],
        "description": "サプライチェーン影響調査用ナレッジベース（エンティティグラフ）",
        "knowledgeSources": [{"name": env["KNOWLEDGE_SOURCE_NAME"]}],
        "models": [{"kind": "azureOpenAI", "azureOpenAIParameters": {
            "resourceUri": env["OPENAI_ENDPOINT"].rstrip("/"), "deploymentId": env["IQ_DEPLOYMENT"], "modelName": env["IQ_MODEL"]}}],
        "retrievalReasoningEffort": {"kind": "medium"},
        "outputMode": "extractiveData",
        "retrievalInstructions": (
            "素材・ロット・部品・ユニット・車種・工場・組織・人物の関係をたどる質問（影響範囲、経路、一覧、共通点、責任者）には"
            "graph search を使う。企業名には株式会社の有無や略称の表記揺れがあるため、"
            "企業名の WHERE は完全一致ではなく CONTAINS を使う。TSK と東邦精密は同じ会社なので両方を OR で検索する。"
            "車種への影響経路では componentOf の1段と2段を UNION DISTINCT で調べる。"
            "変数長パスは未対応。巨大なクエリにせず、調査を小さな複数クエリに分ける。"
            "メーカーや工場など不要な完全一致の結合条件を加えない。"
            "manufactures → installedIn ← producesVehicle の経路は車種への採用関係を示すが、"
            "メーカーへの直接納入の証拠とは限らない。直接納入は文書で確認する。"
            "同じ企業の manufactures と suppliesTo を結合しても、製造する全製品がその納入先に供給された証拠にはならない。"
            "個別の製品と納入先の対応は原文の調達・納入記録で確認する。"
            "経路が0件でも影響なしとは断定できない。否定を問う質問やグラフにない責任範囲の質問では"
            "必ず文書検索も使い、部品構成・事故の対象条件・議事録の原文を確認する。"
            "単一の事実や定義を問う質問には通常の検索を使うこと。"
        ),
    }


def start_indexer_run(c: Client, ks: str, deadline: float) -> str | None:
    while time.monotonic() < deadline:
        st = c.s("GET", f"knowledgesources('{ks}')/status")
        if st.get("currentSynchronizationState") is None:
            indexer = created_resources(c, ks).get("indexer")
            if indexer:
                previous_start = (st.get("lastSynchronizationState") or {}).get("startTime")
                response = c.request("POST", f"indexers('{indexer}')/run", ok=(200, 202, 409))
                if response.status_code != 409:
                    return previous_start
                print("  … 別の同期が実行中のため、終了後に再実行")
        time.sleep(20)
    raise TimeoutError("新しい同期を開始できませんでした。インデクサーの状態を確認してください。")


def wait_for_sync(c: Client, ks: str, timeout_min: int = 40, *, force_run: bool = False):
    print("[3/4] 取り込み（チャンク化・埋め込み・エンティティ/関係抽出）の完了を待機")
    start = time.monotonic()
    deadline = start + timeout_min * 60
    reran = 0
    previous_start = start_indexer_run(c, ks, deadline) if force_run else None
    require_new_run = force_run
    while time.monotonic() < deadline:
        st = c.s("GET", f"knowledgesources('{ks}')/status")
        last = st.get("lastSynchronizationState") or {}
        cur = st.get("currentSynchronizationState")
        failed = last.get("itemsUpdatesFailed")
        processed = last.get("itemsUpdatesProcessed")
        errors = last.get("errors") or []
        print(f"  状態={st.get('synchronizationStatus')} 実行中={cur is not None} "
              f"処理済={processed} 失敗={failed} 経過={int(time.monotonic() - start)}s")
        new_run = last.get("startTime") and (not require_new_run or last["startTime"] != previous_start)
        if last.get("endTime") and cur is None and new_run:
            if not isinstance(failed, int) or not isinstance(processed, int) or failed < 0 or processed < 0:
                raise RuntimeError(f"同期結果の処理件数が不正です: {json.dumps(st, ensure_ascii=False)[:3000]}")
            if failed == 0 and not errors and (force_run or processed > 0):
                print("  ✓ 同期完了")
                return st
            if reran < 3:
                # 初回は RBAC 反映前に走って失敗することがあるため、インデクサーを再実行する
                indexer = created_resources(c, ks).get("indexer")
                if indexer:
                    print(f"  ↻ 失敗/未処理があるためインデクサー {indexer} を再実行 ({reran + 1}/3)")
                    if failed or errors:
                        reset = c.request("POST", f"indexers('{indexer}')/reset", ok=(200, 204, 409))
                        if reset.status_code == 409:
                            time.sleep(20)
                            continue
                    previous_start = start_indexer_run(c, ks, deadline)
                    require_new_run = True
                    reran += 1
                    time.sleep(20)
                    continue
            raise RuntimeError(f"同期に失敗しました: {json.dumps(st, ensure_ascii=False)[:3000]}")
        time.sleep(20)
    raise TimeoutError("同期がタイムアウトしました。Azure ポータルでインデクサーの状態を確認してください。")


def created_resources(c: Client, ks: str) -> dict:
    return (c.s("GET", f"knowledgesources('{ks}')").get("azureBlobParameters") or {}).get("createdResources") or {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--recreate", action="store_true")
    ap.add_argument("--skip-upload", action="store_true",
                    default=os.getenv("SKIP_CORPUS_UPLOAD", "").lower() == "true",
                    help="変更のない、取り込み済み原本を再利用する（KB 設定だけを更新する場合）")
    args = ap.parse_args()
    env = load_env()
    c = Client(env)
    ks, kb = env["KNOWLEDGE_SOURCE_NAME"], env["KNOWLEDGE_BASE_NAME"]

    exists = c.s("GET", f"knowledgesources('{ks}')", ok=(200, 404)).get("name") == ks
    if args.skip_upload:
        if not exists or args.recreate:
            ap.error("--skip-upload は既存ナレッジの更新時のみ使用でき、--recreate とは併用できません。")
        print("[1/4] 明示指定によりアップロードを省略。変更のない取り込み済み原本を再利用します。")
    else:
        c.upload_corpus()
    if exists and args.recreate:
        print("  既存のナレッジベース/ソースを削除")
        c.s("DELETE", f"knowledgebases('{kb}')", ok=(200, 204, 404))
        c.s("DELETE", f"knowledgesources('{ks}')", ok=(200, 204, 404))
        exists = False
    if exists:
        print(f"[2/4] ナレッジソース {ks} は作成済み（オントロジーは作成後に変更できないため再作成時は --recreate）")
    else:
        print(f"[2/4] エンティティグラフ付きナレッジソース {ks} を作成（オントロジー: data/ontology.json）")
        c.s("PUT", f"knowledgesources('{ks}')", knowledge_source_body(env))

    wait_for_sync(c, ks, force_run=exists and not args.skip_upload)

    print(f"[4/4] ナレッジベース {kb} を作成/更新")
    c.s("PUT", f"knowledgebases('{kb}')", knowledge_base_body(env))

    res = {}
    for _ in range(30):
        res = created_resources(c, ks)
        if res.get("graphIndex"):
            break
        time.sleep(10)
    print("  生成リソース:", json.dumps(res, ensure_ascii=False))
    gi = res.get("graphIndex")
    if gi:
        triples = c.s("POST", f"indexes('{gi}')/docs/search", {
            "search": "*", "top": 1000, "select": "subject_type,predicate,object_type"}).get("value", [])
        stats = collections.Counter((t["subject_type"], t["predicate"], t["object_type"]) for t in triples)
        print(f"  グラフ統計: トリプル {len(triples)} 件（型 × 述語）")
        for (st, p, ot), n in stats.most_common():
            print(f"    {n:4d}  ({st})-[{p}]->({ot})")
    print("✓ Foundry IQ ナレッジの準備完了")


if __name__ == "__main__":
    main()
