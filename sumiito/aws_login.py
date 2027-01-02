"""IAM Identity Center device login. Tokens never enter the bridge, logs or SQLite."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sys
import time
from contextlib import contextmanager, suppress
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit

import boto3
from botocore import UNSIGNED
from botocore.config import Config
from botocore.exceptions import ClientError
from filelock import FileLock, Timeout

DEVICE = "urn:ietf:params:oauth:grant-type:device_code"
REGION = re.compile(r"[a-z]{2}(?:-[a-z0-9]+)+-\d+")
_MEMORY: dict[str, dict] = {}
_MUTEX = RLock()


def utc(seconds):
    return (
        datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec="seconds") if seconds else None
    )


def checked_region(value):
    if not isinstance(value, str) or not REGION.fullmatch(value):
        raise ValueError("リージョンを確認してください。例 ap-northeast-1")
    return value


def portal(url, region):
    checked_region(region)
    parts = urlsplit(url)
    if not (
        parts.scheme == "https"
        and parts.hostname
        and parts.hostname.endswith(".awsapps.com")
        and parts.netloc == parts.hostname
        and parts.path.rstrip("/") == "/start"
        and not parts.query
        and not parts.fragment
    ):
        raise ValueError(
            "AWS アクセスポータルの開始 URL（https://…awsapps.com/start）を入力してください。"
        )
    return {"start_url": url.rstrip("/"), "sso_region": region}


def _service(name, region):
    return boto3.Session(region_name=checked_region(region)).client(
        name,
        config=Config(
            signature_version=UNSIGNED,
            ignore_configured_endpoint_urls=True,
            retries={"total_max_attempts": 1},
            connect_timeout=5,
            read_timeout=15,
        ),
    )


def _vault():
    # Explicit allowlist. Never accept a third-party plaintext backend.
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring

        vault = WinVaultKeyring()
        vault.persist = "local machine"
        return vault
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring

        return Keyring()
    import os

    if not os.getenv("DBUS_SESSION_BUS_ADDRESS"):
        return None
    from keyring.backends.SecretService import Keyring

    return Keyring()


def _chunks(key, metadata):
    prefix, count = metadata["prefix"], metadata["chunks"]
    if not re.fullmatch("[0-9a-f]{16}", prefix) or not 1 <= count <= 64:
        raise ValueError("保存済みの認証情報を確認できません。")
    return [f"{key}/{prefix}/{i}" for i in range(count)]


def _store_record(backend, key, record):
    # Windows Credential Manager limits individual UTF-16 blobs to 2560 bytes.
    # Publish the new index only once all of its chunks are in the vault.
    service = "Sumiito/IdentityCenter/" + key
    raw = json.dumps(record)
    if sys.platform != "win32":
        backend.set_password(service, key, raw)
        return
    previous = json.loads(backend.get_password(service, key) or "{}")
    parts = [raw[i : i + 1200] for i in range(0, len(raw), 1200)]
    index = dict(prefix=secrets.token_hex(8), chunks=len(parts))
    cleanup = _chunks(key, index)
    try:
        for name, part in zip(cleanup, parts, strict=True):
            backend.set_password("Sumiito/IdentityCenter/" + name, name, part)
        backend.set_password(service, key, json.dumps(index))
        cleanup = _chunks(key, previous) if "chunks" in previous else []
    finally:
        for name in cleanup:
            with suppress(Exception):
                backend.delete_password("Sumiito/IdentityCenter/" + name, name)


class Login:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.pending = {}
        self.lock = FileLock(str(self.root / ".aws-refresh.lock"), timeout=35)

    @contextmanager
    def synchronized(self):
        try:
            with _MUTEX, self.lock:
                yield
        except Timeout:
            raise ValueError(
                "別の画面で認証を更新中です。しばらく待ってから再確認してください。"
            ) from None

    def key(self, ref):
        value = [str(self.root), ref["start_url"], ref["sso_region"]]
        return hashlib.sha256(json.dumps(value).encode()).hexdigest()

    def save(self, key, record):
        try:
            backend = _vault()
            if backend:
                _store_record(backend, key, record)
                _MEMORY.pop(key, None)
                return True
        except Exception:
            pass
        _MEMORY[key] = record
        return False

    def load(self, key):
        if key in _MEMORY:
            return dict(_MEMORY[key]), False
        try:
            backend = _vault()
            raw = backend and backend.get_password("Sumiito/IdentityCenter/" + key, key)
            if raw:
                record = json.loads(raw)
                if "chunks" in record:
                    record = json.loads(
                        "".join(
                            backend.get_password("Sumiito/IdentityCenter/" + name, name)
                            for name in _chunks(key, record)
                        )
                    )
                return record, True
        except Exception:
            pass
        raise ValueError("SSO 未ログインです。AWS 接続または /aws login でログインしてください。")

    def begin(self, ref):
        ref = portal(ref["start_url"], ref["sso_region"])
        oidc = _service("sso-oidc", ref["sso_region"])
        registration = oidc.register_client(
            clientName="Sumiito",
            clientType="public",
            scopes=["sso:account:access"],
            grantTypes=[DEVICE, "refresh_token"],
        )
        client = {key: registration[key] for key in ("clientId", "clientSecret")}
        auth = oidc.start_device_authorization(startUrl=ref["start_url"], **client)
        ticket = secrets.token_hex(16)
        interval = max(int(auth.get("interval") or 5), 1)
        self.pending.clear()
        self.pending[ticket] = dict(
            ref=ref,
            client=client,
            code=auth["deviceCode"],
            registration=registration["clientSecretExpiresAt"],
            interval=interval,
            next=time.monotonic() + interval,
            end=time.monotonic() + auth["expiresIn"],
        )
        return dict(
            ticket=ticket,
            url=auth["verificationUri"],
            code=auth["userCode"],
            interval=interval,
            seconds=auth["expiresIn"],
        )

    def poll(self, ticket):
        state = self.pending.get(ticket)
        if not state or time.monotonic() >= state["end"]:
            self.pending.pop(ticket, None)
            raise ValueError("認証コードが失効しました。もう一度ログインしてください。")
        if time.monotonic() < state["next"]:
            return {"interval": state["interval"]}
        try:
            response = _service("sso-oidc", state["ref"]["sso_region"]).create_token(
                **state["client"], grantType=DEVICE, deviceCode=state["code"]
            )
        except ClientError as exc:
            code = exc.response["Error"]["Code"]
            if code not in {"AuthorizationPendingException", "SlowDownException"}:
                self.pending.pop(ticket, None)
                raise
            if code == "SlowDownException":
                state["interval"] += 5
            state["next"] = time.monotonic() + state["interval"]
            return {"interval": state["interval"]}
        if self.pending.pop(ticket, None) is not state or time.monotonic() >= state["end"]:
            raise ValueError("ログインをキャンセルしました。")
        record = dict(
            **state["client"],
            registration=state["registration"],
            access=response["accessToken"],
            refresh=response.get("refreshToken"),
            expiry=time.time() + response["expiresIn"],
        )
        with self.synchronized():
            saved = self.save(self.key(state["ref"]), record)
        return dict(done=True, saved=saved, access_expiry=utc(record["expiry"]), ref=state["ref"])

    def token(self, ref):
        # Caller holds the per-data-directory lock. Re-read after waiting for another process.
        key = self.key(ref)
        record, saved = self.load(key)
        if record["expiry"] <= time.time() + 30:
            if not record.get("refresh") or record["registration"] <= time.time():
                raise ValueError("SSO の更新期限切れです。/aws login で再認証してください。")
            result = _service("sso-oidc", ref["sso_region"]).create_token(
                clientId=record["clientId"],
                clientSecret=record["clientSecret"],
                grantType="refresh_token",
                refreshToken=record["refresh"],
            )
            record.update(
                access=result["accessToken"],
                expiry=time.time() + result["expiresIn"],
                refresh=result.get("refreshToken") or record["refresh"],
            )
            saved = self.save(key, record)
        return record, saved

    def list(self, ref, account=None):
        ref = portal(ref["start_url"], ref["sso_region"])
        if account is not None and not re.fullmatch("[0-9]{12}", account):
            raise ValueError("12 桁のアカウント ID が必要です。")
        with self.synchronized():
            token, _ = self.token(ref)
            service = _service("sso", ref["sso_region"])
            params = {"accessToken": token["access"]}
            if account:
                params["accountId"] = account
            result = []
            seen = set()
            while True:
                if account:
                    page = service.list_account_roles(**params)
                    result.extend(
                        r["roleName"] for r in page["roleList"] if r.get("accountId", account) == account
                    )
                else:
                    page = service.list_accounts(**params)
                    result.extend(
                        {
                            "account_id": row["accountId"],
                            "account_name": row["accountName"],
                            "origin": "AWS",
                        }
                        for row in page["accountList"]
                    )
                cursor = page.get("nextToken")
                if not cursor:
                    return result
                if cursor in seen:
                    raise ValueError("AWS の一覧取得が完了しませんでした。")
                seen.add(cursor)
                params["nextToken"] = cursor

    def credentials(self, spec):
        token, saved = self.token(spec)
        service = _service("sso", spec["sso_region"])
        data = service.get_role_credentials(
            accessToken=token["access"], accountId=spec["account_id"], roleName=spec["role"]
        )["roleCredentials"]
        return data, dict(
            saved=saved,
            refreshable=bool(token.get("refresh") and token["registration"] > time.time()),
            access_expiry=utc(token["expiry"]),
            provider="IAM Identity Center",
        )
