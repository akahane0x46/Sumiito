"""Exercise the SDK's real refresh mechanism with a local test credential helper."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta

import pytest

from sumiito import bedrock
from sumiito.app import App, Store


@pytest.fixture(autouse=True)
def isolated_sdk(tmp_path, monkeypatch):
    bedrock._session.cache_clear()
    for var in (
        "AWS_ACCESS_KEY_ID",
        "AWS_SESSION_TOKEN",
        "AWS_SECRET_ACCESS_KEY",
        "AWS_PROFILE",
        "AWS_DEFAULT_PROFILE",
        "AWS_CONTAINER_CREDENTIALS_FULL_URI",
        "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
        "AWS_WEB_IDENTITY_TOKEN_FILE",
        "AWS_ROLE_ARN",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "empty"))
    monkeypatch.setenv("BOTO_CONFIG", str(tmp_path / "unused"))
    yield
    bedrock._session.cache_clear()


def test_refreshable_process_cached_then_refreshed_without_keys_in_history(tmp_path):
    issuances = tmp_path / "calls"
    helper = tmp_path / "helper.py"
    helper.write_text(
        "from pathlib import Path\n"
        "import json\n"
        f"p=Path({str(issuances)!r})\n"
        "n=p.read_text()+'x' if p.exists() else 'x'\n"
        "p.write_text(n)\n"
        "print(json.dumps(dict(Version=1,AccessKeyId='test-'+n,SecretAccessKey='dummy-value',"
        "SessionToken='test-only',Expiration='2099-01-01T00:00:00Z')))\n",
        encoding="utf-8",
    )
    (tmp_path / "config").write_text(
        f'[profile vm]\ncredential_process = "{sys.executable}" "{helper}"\n', encoding="utf-8"
    )
    app = App("CLI", Store(tmp_path / "private"))
    app.dispatch("settings", {"profile": "vm"})
    status = app.dispatch("auth")
    assert "credential_process" in status and "自動更新" in status
    session = bedrock._session("vm", "ap-northeast-1")
    cred = session.get_credentials()
    assert cred.get_frozen_credentials().access_key == "test-x"
    assert issuances.read_text() == "x"
    cred._expiry_time = datetime.now(UTC) - timedelta(seconds=5)
    assert cred.get_frozen_credentials().access_key == "test-xx"
    assert issuances.read_text() == "xx"
    assert not app.state()["threads"]
    for value in ("test-xx", "test-only", "dummy-value"):
        assert value not in status + json.dumps(app.state())
        assert value.encode() not in app.store.path.read_bytes()
    app.close()


def test_missing_credentials_is_local_error_and_offline_features_work(tmp_path):
    app = App("CLI", Store(tmp_path / "private"))
    with pytest.raises(RuntimeError, match="IAM ロール"):
        app.dispatch("auth")
    app.start()
    definition = app.state()["agents"][0]
    assert "模擬応答" in app.dispatch("dry", {"definition": definition})
    app.close()
