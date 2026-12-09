"""Upload the demo corpus through the Container App without relaxing the NSP."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import re
import shlex
import time
from pathlib import Path
from typing import Callable
from urllib.parse import quote, urlsplit
from uuid import UUID, uuid4

import httpx
import websocket

ARM = "https://management.azure.com"
ARM_API = "2022-04-01"
APP_API = "2026-07-01"
BLOB_ACTION = "Microsoft.Storage/storageAccounts/blobServices/containers/blobs"
ROLE_MINUTES = 45

REMOTE_UPLOADER = r"""#!/usr/bin/env bash
set -u
file=$1
account=$2
container=$3
blob=$4
md5=$5
if command -v python >/dev/null 2>&1; then
    python - "$file" "$account" "$container" "$blob" "$md5" <<'PY'
import json, os, sys, urllib.error, urllib.parse, urllib.request
file, account, container, blob, md5 = sys.argv[1:]
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
params = urllib.parse.urlencode({"api-version": "2019-08-01", "resource": "https://storage.azure.com/",
                                 "client_id": os.environ["AZURE_CLIENT_ID"]})
identity = urllib.request.Request(os.environ["IDENTITY_ENDPOINT"] + "?" + params,
                                  headers={"X-IDENTITY-HEADER": os.environ["IDENTITY_HEADER"]})
with opener.open(identity, timeout=30) as response:
    token = json.load(response)["access_token"]
with open(file, "rb") as source:
    content = source.read()
url = f"https://{account}.blob.core.windows.net/{container}/{blob}"
request = urllib.request.Request(url, data=content, method="PUT", headers={
    "Authorization": "Bearer " + token, "x-ms-version": "2023-11-03",
    "x-ms-blob-type": "BlockBlob", "Content-Type": "text/markdown; charset=utf-8", "Content-MD5": md5})
try:
    with opener.open(request, timeout=60) as response:
        if response.status != 201:
            raise RuntimeError(f"Unexpected Blob status {response.status}")
except urllib.error.HTTPError as error:
    code = error.headers.get("x-ms-error-code", "")
    if error.code == 403 and code == "AuthorizationPermissionMismatch":
        print("RBAC_WAIT")
        sys.exit(75)
    print(f"Blob upload failed: HTTP {error.code} {code}", file=sys.stderr)
    sys.exit(1)
print("UPLOAD_OK")
PY
    exit $?
fi
set -o pipefail
token="$(printf 'header = "X-IDENTITY-HEADER: %s"\n' "$IDENTITY_HEADER" |
    curl -fsS --noproxy '*' -G --config - "$IDENTITY_ENDPOINT" \
    --data-urlencode 'api-version=2019-08-01' \
    --data-urlencode 'resource=https://storage.azure.com/' \
    --data-urlencode "client_id=$AZURE_CLIENT_ID" |
    sed -n 's/.*"access_token"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p')" || exit 1
if [ -z "$token" ]; then
    echo "Managed identity token was not returned" >&2
    exit 1
fi
result="$(printf 'header = "Authorization: Bearer %s"\n' "$token" |
    curl -sS --config - --max-time 60 -X PUT -D - -o /dev/null -w '\nHTTP_STATUS:%{http_code}' \
    -H 'x-ms-version: 2023-11-03' \
    -H 'x-ms-blob-type: BlockBlob' -H 'Content-Type: text/markdown; charset=utf-8' \
    -H "Content-MD5: $md5" --data-binary "@$file" \
    "https://$account.blob.core.windows.net/$container/$blob")" || exit 1
case "$result" in
    *HTTP_STATUS:201) echo UPLOAD_OK ;;
    *AuthorizationPermissionMismatch*HTTP_STATUS:403) echo RBAC_WAIT; exit 75 ;;
    *) printf '%s\n' "$result" >&2; exit 1 ;;
esac
"""


class Management:
    def __init__(self, http: httpx.Client, headers: Callable[[], dict[str, str]]):
        self.http = http
        self.headers = headers

    def request(self, method: str, path: str, *, body: dict | None = None,
                ok: tuple[int, ...] = (200,)) -> httpx.Response:
        for attempt in range(5):
            try:
                response = self.http.request(method, ARM + path, headers=self.headers(), json=body)
            except httpx.TransportError:
                if attempt == 4:
                    raise
                time.sleep(5)
                continue
            if (response.status_code == 429 or response.status_code >= 500) and attempt < 4:
                retry_after = response.headers.get("Retry-After", "5")
                time.sleep(min(int(retry_after) if retry_after.isdigit() else 5, 60))
                continue
            if response.status_code not in ok:
                raise RuntimeError(f"ARM {method} {path} -> {response.status_code}: {response.text[:1000]}")
            return response
        raise RuntimeError(f"ARM {method} {path}: 応答を取得できませんでした。")


def _wake(http: httpx.Client, endpoint: str):
    # /health は Entra 認証の対象外なので、サインインなしでレプリカを起こせる
    response = http.get(endpoint.rstrip("/") + "/health", timeout=90)
    if response.status_code == 403:
        raise RuntimeError("デモ画面のアクセス制限によりアプリを起動できません。現在の送信元 IP を "
                           "DEMO_ALLOWED_CIDR に設定して azd provision を実行してください。")
    response.raise_for_status()


class Shell:
    def __init__(self, connection: websocket.WebSocket):
        self.connection = connection
        self.connection.settimeout(90)
        self.connection.send_binary(b"\x00\x04" + b'{"Width":80,"Height":24}')
        self.checked("stty -echo && stty -a | grep -Eq '(^|[;[:space:]])-echo([;[:space:]]|$)'")

    def run(self, command: str) -> tuple[int, str]:
        marker = "KGDONE_" + uuid4().hex
        line = f"{{ {command}; }}; kg_status=$?; printf '\\n{marker}:%s\\n' \"$kg_status\"\n"
        self.connection.send_binary(b"\x00\x00" + line.encode("utf-8"))
        output = ""
        pattern = re.compile(rf"(?m)^{marker}:(\d+)\r?$")
        while True:
            packet = self.connection.recv()
            if not isinstance(packet, bytes) or len(packet) < 2:
                raise RuntimeError("Container Apps のコンソール接続が途中で終了しました。")
            if packet[0] == 2:
                raise RuntimeError(f"Container Apps コンソール: {packet[1:].decode('utf-8', 'replace')}")
            if packet[0] == 0 and packet[1] in (1, 2):
                output += packet[2:].decode("utf-8", "replace")
                if len(output) > 1024 * 1024:
                    raise RuntimeError("Container Apps コンソールの応答が大きすぎます。")
                match = pattern.search(output)
                if match:
                    return int(match.group(1)), output[:match.start()].strip()

    def checked(self, command: str) -> str:
        code, output = self.run(command)
        if code:
            raise RuntimeError(f"Container Apps 内の処理に失敗しました ({code}): {output[:1000]}")
        return output

    def stage(self, content: bytes, encoded_path: str, decoded_path: str):
        self.checked(f"rm -f -- {encoded_path} {decoded_path}; : > {encoded_path}")
        encoded = base64.b64encode(content).decode("ascii")
        for start in range(0, len(encoded), 384):
            self.checked(f"printf %s '{encoded[start:start + 384]}' >> {encoded_path}")
        self.checked(f"base64 -d {encoded_path} > {decoded_path}")

    def close(self):
        try:
            self.connection.send_binary(b"\x00\x00exit\n")
        finally:
            self.connection.close()


def _validate(env: dict[str, str], files: list[Path]) -> tuple[str, str, str, str]:
    storage = env["STORAGE_RESOURCE_ID"].rstrip("/")
    app = env.get("WEB_RESOURCE_ID", "").rstrip("/")
    principal = env.get("WEB_IDENTITY_PRINCIPAL_ID", "")
    group = re.match(r"^(/subscriptions/[^/]+/resourceGroups/[^/]+)", storage, re.IGNORECASE)
    if not group or not app or not principal:
        raise RuntimeError("Container Apps の出力がありません。最新の Bicep で azd provision を実行してください。")
    group_id = group.group(1)
    if not storage.lower().startswith((group_id + "/providers/Microsoft.Storage/storageAccounts/").lower()):
        raise ValueError("Storage のリソース ID が不正です。")
    if not app.lower().startswith((group_id + "/providers/Microsoft.App/containerApps/").lower()):
        raise ValueError("Container App は Storage と同じリソースグループに存在する必要があります。")
    UUID(principal)
    if not re.fullmatch(r"[a-z0-9]{3,24}", env["STORAGE_ACCOUNT_NAME"]):
        raise ValueError("Storage アカウント名が不正です。")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{1,61}[a-z0-9])", env["CORPUS_CONTAINER"]):
        raise ValueError("Blob コンテナー名が不正です。")
    if not files or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.md", f.name) for f in files):
        raise ValueError("コーパスには安全な名前の Markdown ファイルが必要です。")
    return storage, app, principal, group_id


def _open_shell(arm: Management, app_id: str, principal: str) -> tuple[Shell, str]:
    app = arm.request("GET", f"{app_id}?api-version={APP_API}").json()
    identities = (app.get("identity") or {}).get("userAssignedIdentities") or {}
    identity = next((value for value in identities.values()
                     if (value.get("principalId") or "").lower() == principal.lower()), None)
    containers = ((app.get("properties") or {}).get("template") or {}).get("containers") or []
    web = next((value for value in containers if value.get("name") == "web"), None)
    app_env = {entry.get("name"): entry.get("value") for entry in (web or {}).get("env", [])}
    if not identity or app_env.get("AZURE_CLIENT_ID") != identity.get("clientId"):
        raise RuntimeError("Container App のマネージド ID がアップロード対象と一致しません。")
    properties = app["properties"]
    fqdn = (properties.get("configuration") or {}).get("ingress", {}).get("fqdn")
    revision = properties.get("latestReadyRevisionName")
    if not fqdn or not revision:
        raise RuntimeError("Container App のエンドポイントまたは revision がありません。")
    endpoint = "https://" + fqdn
    _wake(arm.http, endpoint)
    replica = None
    for _ in range(24):
        replicas = arm.request("GET", f"{app_id}/revisions/{quote(revision, safe='')}/replicas?api-version={APP_API}").json()
        replica = next((item for item in replicas.get("value", [])
                        if any(c.get("name") == "web" for c in item.get("properties", {}).get("containers", []))), None)
        if replica:
            break
        time.sleep(5)
    if not replica:
        raise TimeoutError("Container App の実行中レプリカが見つかりません。")
    container = next(c for c in replica["properties"]["containers"] if c.get("name") == "web")
    stream = urlsplit(container["logStreamEndpoint"])
    if (stream.scheme != "https" or not stream.hostname
            or not stream.hostname.endswith(".azurecontainerapps.dev") or stream.port not in (None, 443)
            or stream.username or stream.password):
        raise RuntimeError("Container Apps のコンソール接続先が不正です。")
    app_path = re.sub(r"/providers/Microsoft\.App", "", app_id, flags=re.IGNORECASE)
    url = (f"wss://{stream.hostname}{app_path}/revisions/{quote(revision, safe='')}"
           f"/replicas/{quote(replica['name'], safe='')}/containers/web/exec?command=bash+-s")
    auth = arm.request("POST", f"{app_id}/getAuthToken?api-version={APP_API}").json()
    token = auth["properties"]["token"]
    connection = websocket.create_connection(url, header=[f"Authorization: Bearer {token}"], timeout=90)
    try:
        return Shell(connection), endpoint
    except (OSError, RuntimeError, websocket.WebSocketException):
        connection.close()
        raise


def _role_condition(names: list[str], expires: datetime) -> str:
    paths = " OR ".join(
        f"@Resource[{BLOB_ACTION}:path] StringEquals '{name}'" for name in names
    )
    deadline = expires.strftime("%Y-%m-%dT%H:%M:%SZ")
    condition = (
        f"((!(ActionMatches{{'{BLOB_ACTION}/read'}}) AND !(ActionMatches{{'{BLOB_ACTION}/write'}})) "
        f"OR (@Environment[UtcNow] DateTimeLessThan '{deadline}' AND ({paths})))"
    )
    if len(condition.encode("utf-8")) > 8192:
        raise ValueError("原本名が多すぎるため、期限付きロール条件を作成できません。")
    return condition


def _remove(arm: Management, path: str):
    for _ in range(18):
        suffix = f"?api-version={ARM_API}&nocache={uuid4()}"
        arm.request("DELETE", path + suffix, ok=(200, 202, 204, 404))
        time.sleep(10)
        response = arm.request("GET", path + f"?api-version={ARM_API}&nocache={uuid4()}", ok=(200, 404))
        if response.status_code == 404:
            return
    raise RuntimeError(f"一時権限の削除を確認できません: {path}")


def upload_via_container(http: httpx.Client, headers: Callable[[], dict[str, str]],
                         env: dict[str, str], files: list[Path]):
    storage, app, principal, group = _validate(env, files)
    documents = [(file.name, file.read_bytes()) for file in files]
    role_id, assignment_id, nonce = str(uuid4()), str(uuid4()), uuid4().hex
    container_scope = f"{storage}/blobServices/default/containers/{env['CORPUS_CONTAINER']}"
    role_path = f"{group}/providers/Microsoft.Authorization/roleDefinitions/{role_id}"
    assignment_path = f"{container_scope}/providers/Microsoft.Authorization/roleAssignments/{assignment_id}"
    arm = Management(http, headers)
    shell, endpoint = _open_shell(arm, app, principal)
    prefix = f"/tmp/kgdemo-{nonce}"
    encoded_path, data_path, helper_path = prefix + ".b64", prefix + ".data", prefix + ".sh"
    role_attempted = False
    assignment_attempted = False
    try:
        shell.checked(f"trap 'rm -f -- {encoded_path} {data_path} {helper_path}' EXIT")
        shell.stage(REMOTE_UPLOADER.encode("utf-8"), encoded_path, helper_path)
        expires = datetime.now(timezone.utc) + timedelta(minutes=ROLE_MINUTES)
        condition = _role_condition([name for name, _ in documents], expires)
        role_body = {"properties": {
            "roleName": f"kgdemo-upload-{role_id}", "description": "Time-limited corpus upload",
            "type": "CustomRole", "assignableScopes": [group],
            "permissions": [{"actions": [], "notActions": [],
                             "dataActions": [f"{BLOB_ACTION}/read", f"{BLOB_ACTION}/write"],
                             "notDataActions": []}],
        }}
        print(f"  一時ロール {role_id} / 割り当て {assignment_id}（期限 {expires.isoformat()}）")
        role_attempted = True
        role = arm.request("PUT", role_path + f"?api-version={ARM_API}", body=role_body, ok=(200, 201)).json()
        assignment_body = {"properties": {
            "principalId": principal, "principalType": "ServicePrincipal", "roleDefinitionId": role["id"],
            "condition": condition, "conditionVersion": "2.0",
        }}
        assignment_attempted = True
        arm.request("PUT", assignment_path + f"?api-version={ARM_API}", body=assignment_body, ok=(200, 201))
        propagation_deadline = time.monotonic() + 20 * 60
        for name, content in documents:
            _wake(http, endpoint)
            shell.stage(content, encoded_path, data_path)
            digest = base64.b64encode(hashlib.md5(content).digest()).decode("ascii")
            args = [helper_path, data_path, env["STORAGE_ACCOUNT_NAME"], env["CORPUS_CONTAINER"], name, digest]
            command = "bash " + " ".join(shlex.quote(value) for value in args)
            while True:
                code, output = shell.run(command)
                marker = output.splitlines()[-1].strip() if output.splitlines() else ""
                if code == 0 and marker == "UPLOAD_OK":
                    break
                if code == 75 and marker == "RBAC_WAIT" and time.monotonic() < propagation_deadline:
                    print("  … 一時ロールの反映待ち（15 秒後に再試行）")
                    _wake(http, endpoint)
                    time.sleep(15)
                    continue
                raise RuntimeError(f"Container Apps からのアップロードに失敗 ({name}, {code}): {output[:1000]}")
            print(f"  ✓ {name}")
    finally:
        cleanup_errors = []
        for attempted, path in ((assignment_attempted, assignment_path), (role_attempted, role_path)):
            if attempted:
                try:
                    _remove(arm, path)
                except (httpx.HTTPError, RuntimeError, SystemExit) as error:
                    cleanup_errors.append(f"{path}: {error}")
        try:
            shell.checked(f"rm -f -- {encoded_path} {data_path} {helper_path}; trap - EXIT")
        except (OSError, RuntimeError, websocket.WebSocketException) as error:
            cleanup_errors.append(f"コンテナー内の一時ファイルを削除できません: {error}")
        try:
            shell.close()
        except (OSError, websocket.WebSocketException) as error:
            cleanup_errors.append(f"コンソールの終了に失敗: {error}")
        if cleanup_errors:
            raise RuntimeError("一時権限の後片付けを確認できません:\n" + "\n".join(cleanup_errors))
