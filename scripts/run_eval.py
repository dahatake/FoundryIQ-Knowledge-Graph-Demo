"""デプロイ済みアプリに対し、正解データ（data/eval/ground_truth.json）の全問を両方式で実行して採点する。

    python scripts/run_eval.py                  # azd env の WEB_URI を使用、各問 3 試行
    python scripts/run_eval.py --trials 5 --url https://<app>

LLM のクエリ計画は確率的なので、試行ごとの自動照合結果を比較する。回答の正確性は原文でも確認する。
結果は data/eval/results-current-top5.json と標準出力（Markdown 表）に出す。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


def web_uri() -> str:
    if os.environ.get("WEB_URI"):
        return os.environ["WEB_URI"]
    out = subprocess.run(["azd", "env", "get-value", "WEB_URI"], capture_output=True, text=True, shell=os.name == "nt")
    if out.returncode != 0 or not out.stdout.strip():
        sys.exit("WEB_URI が見つかりません。--url で指定してください。")
    return out.stdout.strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url")
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--top-k", type=int, choices=range(1, 16), default=5)
    ap.add_argument("--output", type=Path, help="保存先。省略すると data/eval/results-current-topN.json")
    args = ap.parse_args()
    if args.trials < 1 or args.workers < 1:
        ap.error("--trials と --workers は1以上にしてください。")
    base = (args.url or web_uri()).rstrip("/")
    gt = json.loads((ROOT / "data" / "eval" / "ground_truth.json").read_text(encoding="utf-8"))["questions"]
    client = httpx.Client(timeout=300)

    def ask(mode: str, q: dict, trial: int) -> dict:
        for _ in range(3):
            try:
                response = client.post(f"{base}/api/ask/{mode}", json={"question": q["question"], "qid": q["id"], "judge": True,
                                                                     "top_k": args.top_k})
                r = response.json()
                if not response.is_success and not r.get("error"):
                    r = {"error": f"HTTP {response.status_code}: {r}"}
                break
            except (httpx.TransportError, json.JSONDecodeError) as e:
                r = {"error": str(e)}
        sc = r.get("score") or {}
        g = ((r.get("grounded") or {}).get("answers") or {}).get("supported") or {}
        return {"id": q["id"], "mode": mode, "trial": trial, "error": r.get("error"),
                "correct": bool(sc.get("correct")), "recall": sc.get("recall"), "missing": sc.get("missing"),
                "forbidden_hit": sc.get("forbidden_hit"), "evidence_coverage": sc.get("evidence_coverage"),
                "grounded": g.get("noul"), "answer_items": (r.get("answer") or {}).get("answer_items"),
                "answer": (r.get("answer") or {}).get("answer"),
                "path": (r.get("answer") or {}).get("path"), "score": sc,
                "grounded_error": (r.get("grounded") or {}).get("error"),
                "evidence_docs": sorted({e["doc"] for e in r.get("evidence", []) if e.get("doc")}),
                "retrieve_ms": (r.get("timing") or {}).get("retrieve_ms"), "gql": r.get("gql")}

    def route(q: dict) -> dict:
        try:
            response = client.post(f"{base}/api/route", json={"question": q["question"]})
            r = response.json()
            if not response.is_success:
                return {"id": q["id"], "choice": None, "p_graph": None, "error": r.get("error", f"HTTP {response.status_code}")}
            a = (r.get("answers") or {}).get("strategy") or {}
            return {"id": q["id"], "choice": a.get("choice"), "p_graph": (a.get("probabilities") or {}).get("graph")}
        except (httpx.TransportError, json.JSONDecodeError) as e:
            return {"id": q["id"], "choice": None, "p_graph": None, "error": str(e)}

    jobs = [(m, q, t) for q in gt for m in ("search", "graph") for t in range(args.trials)]
    print(f"{base} に {len(jobs)} 件のリクエストを送信（{len(gt)} 問 × 2 方式 × {args.trials} 試行）…", flush=True)
    with ThreadPoolExecutor(args.workers) as ex:
        runs = list(ex.map(lambda j: ask(*j), jobs))
        routes = {r["id"]: r for r in ex.map(route, gt)}

    def agg(qid: str, mode: str) -> dict:
        xs = [r for r in runs if r["id"] == qid and r["mode"] == mode]
        n = len(xs)
        gs = [r["grounded"] for r in xs if isinstance(r["grounded"], (int, float))]
        return {"acc": sum(r["correct"] for r in xs) / n, "cov": sum(r["evidence_coverage"] or 0 for r in xs) / n,
                "grounded": sum(gs) / len(gs) if gs else None, "errors": sum(1 for r in xs if r["error"])}

    print("\n| 問 | 種別 | 想定 | Decision の選択 (P[graph]) | 通常検索 自動一致率 | グラフ 自動一致率 | 根拠文書 取得率 (検索/グラフ) |")
    print("|---|---|---|---|---|---|---|")
    summary = []
    for q in gt:
        s, g, rt = agg(q["id"], "search"), agg(q["id"], "graph"), routes[q["id"]]
        summary.append({"id": q["id"], "type": q["type_label"], "strategy": q["strategy"], "route": rt, "search": s, "graph": g})
        pg = f"{rt['p_graph']:.2f}" if isinstance(rt["p_graph"], (int, float)) else "-"
        print(f"| {q['id']} | {q['type_label']} | {q['strategy']} | {rt['choice']} ({pg}) | {s['acc']:.0%} | {g['acc']:.0%} | {s['cov']:.0%} / {g['cov']:.0%} |")

    def total(mode: str, strategy: str | None = None) -> float:
        ids = {q["id"] for q in gt if strategy is None or q["strategy"] == strategy}
        xs = [r for r in runs if r["mode"] == mode and r["id"] in ids]
        return sum(r["correct"] for r in xs) / len(xs) if xs else 0.0

    route_ok = sum(1 for x in summary if x["route"]["choice"] == x["strategy"]) / len(summary)
    print(f"\n全体の自動一致率: 通常検索 {total('search'):.0%} / グラフ {total('graph'):.0%}")
    print(f"  関係推論問題（想定=graph）: 通常検索 {total('search', 'graph'):.0%} / グラフ {total('graph', 'graph'):.0%}")
    print(f"  単一事実問題（想定=search）: 通常検索 {total('search', 'search'):.0%} / グラフ {total('graph', 'search'):.0%}")
    print(f"Decision ルーティング一致率: {route_ok:.0%}")
    out = args.output or ROOT / "data" / "eval" / f"results-current-top{args.top_k}.json"
    info = client.get(f"{base}/api/info")
    info.raise_for_status()
    out.write_text(json.dumps({"base": base, "completed_at": datetime.now(timezone.utc).isoformat(),
                              "info": info.json(), "top_k": args.top_k, "trials": args.trials, "questions": gt,
                              "summary": summary, "runs": runs}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print(f"詳細: {out}")


if __name__ == "__main__":
    main()
