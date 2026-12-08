"""Foundry IQ が実際に生成した取り込みパイプラインと、その出力を取得してスナップショットに保存する。

「データ取り込みプロセス」タブは、このスナップショット（data/ingestion/snapshot.json）を描画する。
説明用に作った値ではなく、Azure AI Search の REST 応答をそのまま整形して保存する。
    python scripts/export_ingestion_snapshot.py
環境固有のリソーストークンは {token} に置き換え、接続文字列・ベクトル値は保存しない。
"""
from __future__ import annotations

import base64
import binascii
import collections
from datetime import datetime, timezone
import hashlib
import json
import re
import sys
from pathlib import Path

if __package__:
    from .setup_knowledge import API, ROOT, Client, load_env
else:
    from setup_knowledge import API, ROOT, Client, load_env

OUT = ROOT / "data" / "ingestion" / "snapshot.json"
FIELD_KEYS = ("name", "type", "key", "searchable", "filterable", "retrievable", "dimensions")


def key_to_doc(key: str | None) -> str | None:
    """インデクサーの文書キー（base64url + 末尾にパディング数）から原本ファイル名を得る。"""
    if not key:
        return None
    try:
        raw = base64.urlsafe_b64decode(key[:-1] + "=" * int(key[-1])).decode("utf-8")
    except (ValueError, binascii.Error, UnicodeDecodeError):
        return None
    return raw.rsplit("/", 1)[-1]


def compact(value):
    if isinstance(value, dict):
        return {k: compact(v) for k, v in value.items() if not k.startswith("@odata") and v not in (None, [], {})}
    if isinstance(value, list):
        return [compact(v) for v in value]
    return value


def group_warnings(warnings: list[dict]) -> list[dict]:
    groups: dict[tuple[str, str], dict] = {}
    for w in warnings:
        summary = re.split(r"\s=\$\(|\$\(", w.get("message", ""), maxsplit=1)[0].strip()[:200]
        g = groups.setdefault((w.get("name", ""), summary), {
            "name": w.get("name"), "summary": summary, "count": 0, "docs": collections.Counter(),
            "details": collections.Counter(), "documentationLink": w.get("documentationLink")})
        g["count"] += 1
        doc = re.search(r"corpus%2f([^&]+)", w.get("key", ""), re.IGNORECASE)
        if doc:
            g["docs"][doc.group(1)] += 1
        for line in (w.get("details") or "").splitlines():
            if line.strip():
                g["details"][re.sub(r"/\d+(?=/|')", "/*", line.strip())] += 1
    return [{**g, "docs": dict(sorted(g["docs"].items())), "details": dict(g["details"].most_common())}
            for g in sorted(groups.values(), key=lambda g: -g["count"])]


def search_all(c: Client, index: str, select: str) -> list[dict]:
    rows, skip = [], 0
    while True:
        page = c.s("POST", f"indexes('{index}')/docs/search",
                   {"search": "*", "top": 1000, "skip": skip, "select": select}).get("value", [])
        rows += page
        if len(page) < 1000:
            return rows
        skip += 1000


def build_snapshot(c: Client, env: dict[str, str]) -> dict:
    ks_name = env["KNOWLEDGE_SOURCE_NAME"]
    ks = c.s("GET", f"knowledgesources('{ks_name}')")
    blob = ks.get("azureBlobParameters") or {}
    res = blob.get("createdResources") or {}
    if not all(res.get(k) for k in ("datasource", "skillset", "indexer", "index", "graphIndex")):
        sys.exit(f"ナレッジソースの生成リソースが揃っていません: {res}")
    ontology = (blob.get("graphExtraction") or {}).get("ontology") or {}
    ontology_value = ontology.pop("value", "") or ""
    ontology.update({"sha256": hashlib.sha256(ontology_value.encode("utf-8")).hexdigest(), "chars": len(ontology_value)})
    blob.pop("connectionString", None)

    datasource = c.s("GET", f"datasources('{res['datasource']}')")
    skillset = c.s("GET", f"skillsets('{res['skillset']}')")
    indexer = c.s("GET", f"indexers('{res['indexer']}')")
    run = c.s("GET", f"indexers('{res['indexer']}')/status").get("lastResult") or {}
    chunk_index = c.s("GET", f"indexes('{res['index']}')")
    graph_index = c.s("GET", f"indexes('{res['graphIndex']}')")

    chunks = []
    for r in search_all(c, res["index"], "uid,snippet_parent_id,blob_url,snippet"):
        doc = (r.get("blob_url") or "").rsplit("/", 1)[-1]
        page = re.search(r"_pages_(\d+)$", r.get("uid", ""))
        chunks.append({"doc": doc, "page": int(page.group(1)) if page else 0,
                       "uidPrefix": r.get("uid", "").split("_", 1)[0], "chars": len(r.get("snippet") or ""),
                       "text": r.get("snippet") or ""})
    triples = []
    for t in search_all(c, res["graphIndex"], ",".join([
            "edge_hash", "subject", "subject_type", "subject_id", "predicate", "object", "object_type", "object_id",
            "s_confidence", "p_confidence", "o_confidence", "edge_confidence", "parent_id", "chunk_id", "graph_name"])):
        page = re.search(r"_pages_(\d+)$", t.get("chunk_id") or "")
        triples.append({**{k: t.get(k) for k in (
            "subject", "subject_type", "subject_id", "predicate", "object", "object_type", "object_id", "edge_hash",
            "s_confidence", "p_confidence", "o_confidence", "edge_confidence", "graph_name")},
            "doc": key_to_doc(t.get("parent_id")), "page": int(page.group(1)) if page else 0})

    return {
        "capturedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "apiVersion": API,
        "knowledgeSource": compact({k: ks.get(k) for k in ("name", "kind", "description")} | {"azureBlobParameters": blob}),
        "status": compact(c.s("GET", f"knowledgesources('{ks_name}')/status")),
        "datasource": compact({k: datasource.get(k) for k in ("name", "type", "container", "identity")}
                              | {"credentials": "ResourceId 形式（キーなし）。Search のマネージド ID で読み取る"}),
        "indexer": compact({k: indexer.get(k) for k in (
            "name", "dataSourceName", "skillsetName", "targetIndexName", "schedule", "parameters", "fieldMappings")}),
        "skillset": compact({k: skillset.get(k) for k in ("name", "skills", "indexProjections")}),
        "indexes": {
            "chunk": compact({"name": chunk_index["name"], "fields": [{k: f.get(k) for k in FIELD_KEYS} for f in chunk_index["fields"]],
                              "vectorSearch": chunk_index.get("vectorSearch"), "semantic": chunk_index.get("semantic")}),
            "graph": compact({"name": graph_index["name"], "fields": [{k: f.get(k) for k in FIELD_KEYS} for f in graph_index["fields"]],
                              "graphProfile": graph_index.get("graphProfile")}),
        },
        "indexerRun": compact({k: run.get(k) for k in ("status", "startTime", "endTime", "itemsProcessed", "itemsFailed", "mode")}
                              | {"errors": run.get("errors") or [], "warningCount": len(run.get("warnings") or []),
                                 "warningGroups": group_warnings(run.get("warnings") or [])}),
        "chunks": sorted(chunks, key=lambda x: (x["doc"], x["page"])),
        "triples": sorted(triples, key=lambda x: (x["doc"] or "", x["page"], x["subject"] or "", x["predicate"] or "", x["object"] or "")),
    }


def redact(snapshot: dict, env: dict[str, str]) -> dict:
    host = env["SEARCH_ENDPOINT"].split("://", 1)[-1].split(".")[0]
    token = host[5:] if host.startswith("srch-") else ""
    text = json.dumps(snapshot, ensure_ascii=False)
    if token:
        text = text.replace(token, "{token}")
    return json.loads(text)


def main():
    env = load_env()
    snapshot = redact(build_snapshot(Client(env), env), env)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(snapshot, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"✓ {OUT.relative_to(ROOT)}: チャンク {len(snapshot['chunks'])} 件 / トリプル {len(snapshot['triples'])} 件 "
          f"/ 警告 {snapshot['indexerRun']['warningCount']} 件（取得 {snapshot['capturedAt']}）")


if __name__ == "__main__":
    main()
