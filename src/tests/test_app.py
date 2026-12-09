import base64
import json
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app import main


class ComparisonTests(unittest.IsolatedAsyncioTestCase):
    def test_blob_document_name(self):
        url = "https://example.blob.core.windows.net/corpus/d01_hokuriku_incident_report.md"
        encoded = base64.urlsafe_b64encode(url.encode()).decode()
        padding = len(encoded) - len(encoded.rstrip("="))
        key = encoded.rstrip("=") + str(padding)
        self.assertEqual(main.doc_name(url), "d01_hokuriku_incident_report.md")
        self.assertEqual(main.doc_name(key), main.doc_name(url))
        self.assertIsNone(main.doc_name("not-a-document"))

    def test_score_distinguishes_excluded_vehicle(self):
        result = {"answer": {"answer": "ソラリスとミズホが対象。カゼは対象外。",
                             "answer_items": ["ソラリス", "ミズホ"], "path": []}}
        self.assertTrue(main.score("Q1", result)["correct"])
        result["answer"]["answer_items"].append("カゼ")
        self.assertFalse(main.score("Q1", result)["correct"])

    def test_citations_do_not_count_as_answers(self):
        result = {"answer": {"answer": "判断できない", "answer_items": [], "path": [],
                             "citations": ["ソラリス", "ミズホ"]}}
        self.assertFalse(main.score("Q1", result)["correct"])

    def test_list_score_does_not_count_an_entity_mentioned_as_unproven(self):
        result = {"answer": {"answer": "南海ポンプは判断できない。",
                             "answer_items": ["瀬戸内電装", "信州センサー"], "path": ["南海ポンプ"]}}
        scored = main.score("Q3", result)
        self.assertFalse(scored["correct"])
        self.assertIn("南海ポンプ", scored["missing"])
        result["answer"]["answer_items"] += ["南海ポンプ", "北陸化成"]
        self.assertFalse(main.score("Q3", result)["correct"])

    def test_chain_score_checks_order(self):
        result = {"answer": {"answer": "ミズホ、EWP-40、PCB-P2、HX-220", "answer_items": [], "path": []}}
        self.assertFalse(main.score("Q2", result)["correct"])
        result["answer"]["path"] = ["HX-220", "PCB-P2", "EWP-40", "ミズホ"]
        self.assertTrue(main.score("Q2", result)["correct"])
        result["answer"]["path"].insert(1, "ECU-K5")
        self.assertIn("ECU-K5", main.score("Q2", result)["forbidden_hit"])
        self.assertFalse(main.score("Q2", result)["correct"])

    async def test_unrelated_question_cannot_use_another_questions_score(self):
        fn = AsyncMock(return_value={"answer": {"answer": "ソラリス ミズホ", "answer_items": [], "path": []}})
        result = await main._run(fn, main.Ask(question="別の質問", qid="Q1", judge=False))
        self.assertIsNone(result["score"])

    async def test_retrieve_rows_and_hydrated_provenance(self):
        snippet = {"blob_url": "https://example/corpus/d06_yamato_vehicle_parts.md",
                   "snippet": "ECU-K5 はソラリスに搭載"}
        response = {
            "activity": [{"type": "graphSearch", "count": 1, "elapsedMs": 110,
                          "graphSearchArguments": {"gql": "MATCH ...", "attempts": 1,
                                                   "outcome": "Success", "modelElapsedMs": 100}}],
            "references": [
                {"sourceData": {"columns": ["vehicle"], "rows": [{"vehicle": "ソラリス"}]}},
                {"sourceData": snippet}, {"sourceData": snippet},
            ],
        }
        answer = {"answer": "ソラリス", "answer_items": ["ソラリス"], "path": ["ECU-K5", "ソラリス"]}
        with patch.object(main, "search", AsyncMock(return_value=response)), patch.object(
            main, "chat_json", AsyncMock(return_value=(answer, {"ms": 10, "tokens": 50}))
        ) as chat:
            result = await main.run_graph("搭載車種は？")
        self.assertEqual(result["rows"], [{"vehicle": "ソラリス"}])
        self.assertEqual(result["gql"], ["MATCH ..."])
        self.assertEqual(result["hits"], ["ソラリス"])
        self.assertEqual(len(result["evidence"]), 1)
        self.assertEqual(result["evidence"][0]["doc"], "d06_yamato_vehicle_parts.md")
        self.assertIn("ECU-K5 はソラリスに搭載", chat.call_args.args[1])

    async def test_primary_failure_is_not_a_success_response(self):
        with self.assertRaises(HTTPException):
            await main._run(AsyncMock(side_effect=HTTPException(503, "upstream unavailable")),
                            main.Ask(question="質問", judge=False))

    async def test_baseline_uses_requested_retrieval_budget(self):
        resources = {"index": "chunks", "fields": ["uid", "snippet", "blob_url"]}
        with patch.object(main, "resources", AsyncMock(return_value=resources)), patch.object(
            main, "search", AsyncMock(return_value={"value": []})
        ) as search, patch.object(main, "chat_json", AsyncMock(return_value=(
            {"answer": "判断できない", "answer_items": [], "path": [], "citations": []},
            {"ms": 0, "tokens": 0}
        ))):
            result = await main.run_baseline("質問", 15)
        self.assertEqual(search.call_args.args[2]["top"], 15)
        self.assertIn("15", result["trace"][0]["detail"])

    async def test_run_records_azure_calls_with_retry_and_token_cache(self):
        class Tok:
            token, expires_on = "t", 10 ** 12

        class Resp:
            def __init__(self, status, content=b"{}"):
                self.status_code, self.content, self.headers, self.text = status, content, {"retry-after": "0"}, ""

            def json(self):
                return {}

        main._cache.pop("tok:https://search.azure.com/.default", None)
        http = AsyncMock(side_effect=[Resp(429), Resp(200, b'{"value":[]}')])

        async def fn(_question):
            await main.search("POST", "indexes('chunks')/docs/search", {"search": "質問"})
            return {"answer": {"answer": "", "answer_items": [], "path": []}}

        with patch.object(main.cred, "get_token", AsyncMock(return_value=Tok())) as get_token, \
                patch.object(main.http, "request", http):
            result = await main._run(fn, main.Ask(question="質問", judge=False))
        self.assertEqual(get_token.await_count, 1)
        self.assertEqual([(c["key"], c.get("cached"), c["status"]) for c in result["calls"]], [
            ("entra:search", False, 200), ("search:docs", None, 429),
            ("entra:search", True, 200), ("search:docs", None, 200)])
        self.assertEqual(result["calls"][3]["attempt"], 2)
        self.assertEqual(result["calls"][3]["resp_bytes"], 12)
        self.assertNotIn("api-version", result["calls"][3]["path"])

    def test_classify_maps_endpoints_to_diagram_keys(self):
        with patch.object(main, "SEARCH", "https://srch-x.search.windows.net"):
            self.assertEqual(main.classify("POST", "https://srch-x.search.windows.net/knowledgebases('kb')/retrieve?api-version=1"), "search:retrieve")
            self.assertEqual(main.classify("GET", "https://srch-x.search.windows.net/indexes('i')?api-version=1"), "search:meta")
        self.assertEqual(main.classify("POST", "https://aif.openai.azure.com/openai/v1/chat/completions"), "openai:chat")
        self.assertEqual(main.classify("POST", "https://aif.services.ai.azure.com/providers/microsoft/v1/systemone"), "foundry:decision")

    async def test_architecture_resolves_resource_names(self):
        with patch.object(main, "SEARCH", "https://srch-abc123.search.windows.net"):
            spec = await main.architecture()
        web = next(c for c in spec["components"] if c["id"] == "web")
        self.assertEqual(spec["resolved"]["token"], "abc123")
        self.assertNotIn("{", web["sub"] + web["name"])
        self.assertIn("crabc123", next(c for c in spec["components"] if c["id"] == "acr")["name"])

    def test_ui_assets_are_revalidated_after_redeploy(self):
        from fastapi.testclient import TestClient
        client = TestClient(main.app)
        for path in ("/", "/static/app.js"):
            self.assertEqual(client.get(path).headers["cache-control"], "no-cache", path)

    def test_ingestion_snapshot_matches_local_corpus_and_ontology(self):
        from fastapi.testclient import TestClient
        r = TestClient(main.app).get("/api/ingestion")
        self.assertEqual(r.status_code, 200)
        self.assertNotRegex(r.text, r"\{token\}")
        checks = {c["id"]: c for c in r.json()["checks"]}
        self.assertEqual([c for c in checks.values() if c["status"] == "fail"], [])
        for cid in ("corpus", "ontology-hash", "domain-range", "predicates", "sync", "provenance"):
            self.assertEqual(checks[cid]["status"], "pass", cid)
        self.assertIn(["北陸化成", "北陸化成株式会社"], [sorted(g["names"]) for g in checks["aliases"]["evidence"]])

    def test_ingestion_checks_flag_mismatches(self):
        onto = {"@graph": [{"@id": "sc:supplies", "rdfs:domain": {"@id": "sc:Company"}, "rdfs:range": {"@id": "sc:Part"}}]}
        snap = {"chunks": [{"doc": "a.md", "page": 0, "text": "別の本文"}],
                "triples": [{"subject": "X", "subject_type": "Part", "predicate": "supplies", "object": "Y",
                             "object_type": "Part", "doc": "a.md", "edge_hash": "h"}]}
        checks = {c["id"]: c["status"] for c in main.ingestion_checks(snap, onto, {"a.md": "本文", "b.md": "本文"})}
        self.assertEqual(checks["corpus"], "fail")
        self.assertEqual(checks["ontology-hash"], "fail")
        self.assertEqual(checks["domain-range"], "fail")
        self.assertEqual(checks["no-triples"], "warn")

    def test_ingestion_tab_is_served(self):
        from fastapi.testclient import TestClient
        client = TestClient(main.app)
        self.assertIn('data-view="ingest"', client.get("/").text)
        page = client.get("/static/ingestion.html")
        self.assertEqual(page.status_code, 200)
        self.assertIn("データ取り込みプロセス", page.text)

    def test_email_domain_gate(self):
        from fastapi.testclient import TestClient
        client = TestClient(main.app)

        def principal(upn):
            claims = {"claims": [{"typ": "preferred_username", "val": upn}]}
            return {"X-MS-CLIENT-PRINCIPAL": base64.b64encode(json.dumps(claims).encode()).decode().rstrip("=")}

        with patch.object(main, "ALLOWED_EMAIL_DOMAIN", "microsoft.com"):
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual(client.get("/").status_code, 401)
            self.assertEqual(client.get("/", headers=principal("alice@contoso.com")).status_code, 403)
            self.assertEqual(client.get("/", headers=principal("bob@notmicrosoft.com")).status_code, 403)
            self.assertEqual(client.get("/", headers=principal("Carol@Microsoft.com")).status_code, 200)
            self.assertEqual(client.get("/", headers={"X-MS-CLIENT-PRINCIPAL-NAME": "dave@microsoft.com"}).status_code, 200)
        self.assertEqual(client.get("/").status_code, 200)


if __name__ == "__main__":
    unittest.main()
