import base64
from contextlib import redirect_stdout
from email.message import Message
import hashlib
import io
import json
import shlex
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError

from scripts import upload_via_container as upload


SUBSCRIPTION = "11111111-1111-1111-1111-111111111111"
PRINCIPAL = "22222222-2222-2222-2222-222222222222"
GROUP = f"/subscriptions/{SUBSCRIPTION}/resourceGroups/rg-test"
ENV = {
    "STORAGE_RESOURCE_ID": f"{GROUP}/providers/Microsoft.Storage/storageAccounts/storage123",
    "STORAGE_ACCOUNT_NAME": "storage123",
    "CORPUS_CONTAINER": "corpus",
    "WEB_RESOURCE_ID": f"{GROUP}/providers/Microsoft.App/containerApps/test",
    "WEB_IDENTITY_PRINCIPAL_ID": PRINCIPAL,
}


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.files = [Path(self.temp.name) / "a.md", Path(self.temp.name) / "b.md"]
        self.files[0].write_bytes("日本語".encode("utf-8"))
        self.files[1].write_bytes(b"second")
        self.http = Mock()
        self.arm = Mock()
        self.arm.request.return_value.json.return_value = {"id": "test-role"}
        self.shell = Mock()
        self.shell.run.side_effect = [(75, "RBAC_WAIT"), (0, "UPLOAD_OK"), (0, "UPLOAD_OK")]

    def run_upload(self):
        with patch.object(upload, "Management", return_value=self.arm), \
             patch.object(upload, "_open_shell", return_value=(self.shell, "https://app.test")), \
             patch.object(upload.time, "sleep"), \
             patch.object(upload, "_remove") as remove:
            upload.upload_via_container(self.http, lambda: {}, ENV, self.files)
        return remove

    def test_upload_restricts_paths_and_expiry_and_removes_both_roles(self):
        remove = self.run_upload()
        requests = self.arm.request.call_args_list
        role = requests[0].kwargs["body"]["properties"]
        assignment = requests[1].kwargs["body"]["properties"]
        self.assertEqual(role["permissions"][0]["dataActions"], [
            f"{upload.BLOB_ACTION}/read", f"{upload.BLOB_ACTION}/write"
        ])
        self.assertEqual(role["permissions"][0]["actions"], [])
        self.assertIn("@Environment[UtcNow] DateTimeLessThan", assignment["condition"])
        self.assertIn("StringEquals 'a.md'", assignment["condition"])
        self.assertIn("StringEquals 'b.md'", assignment["condition"])
        self.assertEqual(assignment["principalId"], PRINCIPAL)
        self.assertEqual(self.shell.run.call_count, 3)
        self.assertEqual(remove.call_count, 2)
        self.assertIn("roleAssignments", remove.call_args_list[0].args[1])
        self.assertIn("roleDefinitions", remove.call_args_list[1].args[1])
        self.shell.close.assert_called_once()

        staged = self.shell.stage.call_args_list
        self.assertEqual(staged[1].args[0], self.files[0].read_bytes())
        self.assertEqual(staged[2].args[0], self.files[1].read_bytes())
        command = shlex.split(self.shell.run.call_args_list[-1].args[0])
        self.assertEqual(command[-2], "b.md")
        self.assertEqual(command[-1], base64.b64encode(hashlib.md5(b"second").digest()).decode("ascii"))

    def test_missing_success_marker_fails_and_still_revokes_permissions(self):
        self.shell.run.side_effect = [(0, "")]
        with patch.object(upload, "Management", return_value=self.arm), \
             patch.object(upload, "_open_shell", return_value=(self.shell, "https://app.test")), \
             patch.object(upload, "_remove") as remove:
            with self.assertRaisesRegex(RuntimeError, "アップロードに失敗"):
                upload.upload_via_container(self.http, lambda: {}, ENV, self.files)
        self.assertEqual(remove.call_count, 2)
        self.shell.close.assert_called_once()

    def test_cleanup_attempts_both_resources_and_reports_failures(self):
        self.shell.run.side_effect = [(0, "UPLOAD_OK"), (0, "UPLOAD_OK")]
        with patch.object(upload, "Management", return_value=self.arm), \
             patch.object(upload, "_open_shell", return_value=(self.shell, "https://app.test")), \
             patch.object(upload, "_remove", side_effect=[RuntimeError("not removed"), None]) as remove:
            with self.assertRaisesRegex(RuntimeError, "roleAssignments.*not removed"):
                upload.upload_via_container(self.http, lambda: {}, ENV, self.files)
        self.assertEqual(remove.call_count, 2)
        self.shell.close.assert_called_once()

    def test_invalid_filenames_and_missing_outputs_fail_before_access(self):
        with self.assertRaisesRegex(ValueError, "安全な名前"):
            upload._validate(ENV, [Path("bad'name.md")])
        with self.assertRaisesRegex(RuntimeError, "出力がありません"):
            upload._validate({**ENV, "WEB_RESOURCE_ID": ""}, self.files)

    def execute_remote_python(self, response):
        code = upload.REMOTE_UPLOADER.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        identity = io.BytesIO(json.dumps({"access_token": "dummy-token"}).encode("utf-8"))
        opener = Mock()
        opener.open.side_effect = [identity, response]
        digest = base64.b64encode(hashlib.md5(self.files[0].read_bytes()).digest()).decode("ascii")
        with patch("urllib.request.build_opener", return_value=opener), \
             patch.dict("os.environ", {"AZURE_CLIENT_ID": PRINCIPAL, "IDENTITY_ENDPOINT": "http://identity.test",
                                       "IDENTITY_HEADER": "dummy-header"}), \
             patch("sys.argv", ["upload", str(self.files[0]), "storage123", "corpus", "a.md", digest]), \
             redirect_stdout(io.StringIO()):
            exec(compile(code, "<remote uploader>", "exec"), {"__name__": "__main__"})
        return opener

    def test_remote_python_sends_exact_bytes_with_server_validated_digest(self):
        response = MagicMock(status=201)
        response.__enter__.return_value = response
        opener = self.execute_remote_python(response)
        request = opener.open.call_args_list[1].args[0]
        self.assertEqual(request.data, self.files[0].read_bytes())
        self.assertEqual(request.get_header("Content-md5"),
                         base64.b64encode(hashlib.md5(request.data).digest()).decode("ascii"))
        self.assertEqual(request.get_header("Authorization"), "Bearer dummy-token")

    def test_remote_python_only_retries_permission_propagation_errors(self):
        for error, status, expected_exit in (("AuthorizationPermissionMismatch", 403, 75), ("Md5Mismatch", 400, 1)):
            with self.subTest(error=error):
                headers = Message()
                headers["x-ms-error-code"] = error
                response = HTTPError("https://storage.test/a.md", status, "denied", headers, None)
                with self.assertRaises(SystemExit) as result:
                    self.execute_remote_python(response)
                self.assertEqual(result.exception.code, expected_exit)

    @patch.object(upload.time, "sleep")
    def test_delete_waits_until_resource_is_not_found(self, _sleep):
        arm = Mock()
        arm.request.side_effect = [
            Mock(status_code=204), Mock(status_code=200),
            Mock(status_code=204), Mock(status_code=404),
        ]
        upload._remove(arm, "/test-role")
        self.assertEqual([request.args[0] for request in arm.request.call_args_list],
                         ["DELETE", "GET", "DELETE", "GET"])


if __name__ == "__main__":
    unittest.main()
