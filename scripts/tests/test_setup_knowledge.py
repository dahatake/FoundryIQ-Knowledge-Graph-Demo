import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from scripts import setup_knowledge


def status(start, processed=15, current=None):
    return {
        "currentSynchronizationState": current,
        "lastSynchronizationState": {
            "startTime": start,
            "endTime": f"{start}-end",
            "itemsUpdatesProcessed": processed,
            "itemsUpdatesFailed": 0,
        },
    }


class SyncClient(setup_knowledge.Client):
    def __init__(self, states, run_statuses=(202,)):
        self.states = iter(states)
        self.run_statuses = iter(run_statuses)
        self.requests = []

    def s(self, method, path, *args, **kwargs):
        if path.endswith("/status"):
            return next(self.states)
        if method == "GET":
            return {"azureBlobParameters": {"createdResources": {"indexer": "test-indexer"}}}
        raise AssertionError(f"Unexpected request: {method} {path}")

    def request(self, method, path, *args, **kwargs):
        self.requests.append((method, path))
        return httpx.Response(next(self.run_statuses))


class SyncTests(unittest.TestCase):
    @patch.object(setup_knowledge.time, "sleep")
    def test_upload_waits_for_a_new_completed_run(self, _sleep):
        old = status("old")
        new = status("new", processed=0)
        client = SyncClient([old, old, status("old", current={"startTime": "new"}), new])

        result = setup_knowledge.wait_for_sync(client, "ks", force_run=True)

        self.assertEqual(result["lastSynchronizationState"]["startTime"], "new")
        self.assertEqual(client.requests, [("POST", "indexers('test-indexer')/run")])

    @patch.object(setup_knowledge.time, "sleep")
    def test_conflicting_run_does_not_count_as_the_requested_run(self, _sleep):
        old = status("old")
        concurrent = status("concurrent")
        new = status("new")
        client = SyncClient(
            [old, status("old", current={"startTime": "concurrent"}), concurrent, concurrent, new],
            run_statuses=(409, 202),
        )

        result = setup_knowledge.wait_for_sync(client, "ks", force_run=True)

        self.assertEqual(result["lastSynchronizationState"]["startTime"], "new")
        self.assertEqual(len(client.requests), 2)

    @patch.object(setup_knowledge.time, "sleep")
    def test_reusing_existing_documents_does_not_start_a_new_run(self, _sleep):
        client = SyncClient([status("old")])

        result = setup_knowledge.wait_for_sync(client, "ks")

        self.assertEqual(result["lastSynchronizationState"]["startTime"], "old")
        self.assertEqual(client.requests, [])

    @patch.object(setup_knowledge.time, "sleep")
    def test_completed_run_with_errors_is_retried(self, _sleep):
        failed = status("failed", processed=0)
        failed["lastSynchronizationState"]["errors"] = [{"message": "source unavailable"}]
        client = SyncClient([status("old"), failed, failed, status("new", processed=0)],
                            run_statuses=(202, 204, 202))

        result = setup_knowledge.wait_for_sync(client, "ks", force_run=True)

        self.assertEqual(result["lastSynchronizationState"]["startTime"], "new")
        self.assertEqual([path for _, path in client.requests], [
            "indexers('test-indexer')/run",
            "indexers('test-indexer')/reset",
            "indexers('test-indexer')/run",
        ])

    @patch.object(setup_knowledge.time, "sleep")
    def test_completed_run_without_counts_fails_explicitly(self, _sleep):
        incomplete = status("new")
        incomplete["lastSynchronizationState"]["itemsUpdatesProcessed"] = None
        client = SyncClient([status("old"), incomplete])

        with self.assertRaisesRegex(RuntimeError, "処理件数が不正"):
            setup_knowledge.wait_for_sync(client, "ks", force_run=True)

    def test_upload_rejects_an_empty_corpus(self):
        with TemporaryDirectory() as root, patch.object(setup_knowledge, "ROOT", Path(root)):
            client = setup_knowledge.Client({"STORAGE_ACCOUNT_NAME": "storage", "CORPUS_CONTAINER": "corpus",
                                            "SEARCH_ENDPOINT": "https://example.test"})
            self.addCleanup(client.http.close)
            with self.assertRaisesRegex(RuntimeError, "コーパスが見つかりません"):
                client.upload_corpus()

    def test_nsp_denial_uses_container_fallback_for_the_whole_corpus(self):
        with TemporaryDirectory() as root:
            corpus = Path(root) / "data" / "corpus"
            corpus.mkdir(parents=True)
            for name in ("b.md", "a.md"):
                (corpus / name).write_text(name, encoding="utf-8")
            client = setup_knowledge.Client({"STORAGE_ACCOUNT_NAME": "storage", "CORPUS_CONTAINER": "corpus",
                                            "SEARCH_ENDPOINT": "https://example.test",
                                            "ALLOW_CONTAINER_UPLOAD": "true"})
            self.addCleanup(client.http.close)
            denial = httpx.Response(403, headers={"x-ms-error-code": "AuthorizationFailure"})
            with patch.object(setup_knowledge, "ROOT", Path(root)), \
                 patch.object(client, "allow_deployer_ip"), patch.object(client, "_h", return_value={}), \
                 patch.object(client.http, "put", return_value=denial), \
                 patch.object(setup_knowledge, "upload_via_container") as fallback:
                client.upload_corpus()
            self.assertEqual([f.name for f in fallback.call_args.args[3]], ["a.md", "b.md"])

    def test_unverified_fallback_is_disabled_by_default(self):
        with TemporaryDirectory() as root:
            corpus = Path(root) / "data" / "corpus"
            corpus.mkdir(parents=True)
            (corpus / "a.md").write_text("a", encoding="utf-8")
            client = setup_knowledge.Client({"STORAGE_ACCOUNT_NAME": "storage", "CORPUS_CONTAINER": "corpus",
                                            "SEARCH_ENDPOINT": "https://example.test"})
            self.addCleanup(client.http.close)
            denial = httpx.Response(403, headers={"x-ms-error-code": "AuthorizationFailure"})
            with patch.object(setup_knowledge, "ROOT", Path(root)), \
                 patch.object(client, "allow_deployer_ip"), patch.object(client, "_h", return_value={}), \
                 patch.object(client.http, "put", return_value=denial), \
                 patch.object(setup_knowledge, "upload_via_container") as fallback:
                with self.assertRaisesRegex(RuntimeError, "既定では無効"):
                    client.upload_corpus()
            fallback.assert_not_called()

    @patch.object(setup_knowledge.time, "sleep")
    def test_other_storage_denials_do_not_use_the_fallback(self, _sleep):
        with TemporaryDirectory() as root:
            corpus = Path(root) / "data" / "corpus"
            corpus.mkdir(parents=True)
            (corpus / "a.md").write_text("a", encoding="utf-8")
            client = setup_knowledge.Client({"STORAGE_ACCOUNT_NAME": "storage", "CORPUS_CONTAINER": "corpus",
                                            "SEARCH_ENDPOINT": "https://example.test",
                                            "ALLOW_CONTAINER_UPLOAD": "true"})
            self.addCleanup(client.http.close)
            denial = httpx.Response(403, headers={"x-ms-error-code": "AuthorizationPermissionMismatch"})
            with patch.object(setup_knowledge, "ROOT", Path(root)), \
                 patch.object(client, "allow_deployer_ip"), patch.object(client, "_h", return_value={}), \
                 patch.object(client.http, "put", return_value=denial), \
                 patch.object(setup_knowledge, "upload_via_container") as fallback:
                with self.assertRaisesRegex(RuntimeError, "403"):
                    client.upload_corpus()
            fallback.assert_not_called()

    def test_request_preserves_an_expected_conflict_status(self):
        client = setup_knowledge.Client({"SEARCH_ENDPOINT": "https://example.test"})
        self.addCleanup(client.http.close)
        with patch.object(client, "_h", return_value={}), patch.object(
            client.http, "request", return_value=httpx.Response(409)
        ):
            response = client.request("POST", "indexers('test')/run", ok=(202, 409))
        self.assertEqual(response.status_code, 409)

    def test_token_cache_respects_the_actual_expiry(self):
        client = setup_knowledge.Client({"SEARCH_ENDPOINT": "https://example.test"})
        self.addCleanup(client.http.close)
        responses = [
            SimpleNamespace(returncode=0, stdout=json.dumps({"token": "first", "expires_on": 1100})),
            SimpleNamespace(returncode=0, stdout=json.dumps({"token": "second", "expires_on": 2000})),
        ]
        with patch.object(setup_knowledge.subprocess, "run", side_effect=responses) as run, patch.object(
            setup_knowledge.time, "time", return_value=1000
        ):
            self.assertEqual(client._token("scope"), "first")
            self.assertEqual(client._token("scope"), "second")
        self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
