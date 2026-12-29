import json
import os
import socket
import sys
import threading

import pytest

from sumiito import bundled, tools, webtools


def _allow(*_):
    return True


def _invoke(
    name, args, project=None, *, approve=_allow, servers=None, check=lambda: None, event=lambda *_: None
):
    return tools.execute(
        name,
        args,
        project=str(project) if project else None,
        servers=servers or {},
        approve=approve,
        check=check,
        event=event,
    )


def test_catalog_and_local_approvals(tmp_path):
    assert tools.specs(None, {}).keys() == {
        "save_report",
        "list_files",
        "read_file",
        "search_files",
        "edit_file",
        "command",
        "web_search",
        "fetch_page",
    }
    p = tmp_path / "a.py"
    p.write_bytes("一行目\r\n二行目\r\npassword=hidden".encode())
    for name in [".env", ".env.local", ".npmrc", "secret.key", "id_rsa", "sumiito.sqlite3-wal"]:
        (tmp_path / name).write_text("hidden")
        with pytest.raises(ValueError):
            _invoke("read_file", {"path": name}, tmp_path)
    for folder in [".git", ".sumiito", ".ssh", ".aws", ".venv"]:
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "data").write_text("hidden")
    with pytest.raises(PermissionError):
        _invoke("list_files", {}, tmp_path, approve=lambda *_: None)
    assert _invoke("list_files", {}, tmp_path)["text"] == "a.py"
    assert (
        _invoke("search_files", {"query": "行目"}, tmp_path)["text"] == "a.py:1: 一行目\na.py:2: 二行目"
    )
    assert "hidden" not in _invoke("read_file", {"path": "a.py"}, tmp_path)["text"]
    partial = _invoke("read_file", {"path": "a.py", "start": 2, "lines": 1}, tmp_path)["text"]
    assert "2: 二行目" in partial and "一行目" not in partial and "省略" in partial
    for args in ({"path": "a.py", "start": True}, {"path": "a.py", "bad": 1}, {"path": "../foo"}):
        with pytest.raises(ValueError):
            _invoke("read_file", args, tmp_path)
    with pytest.raises(ValueError):
        _invoke("read_file", {"path": "a.py"})


def test_links_cannot_escape_root(tmp_path):
    project = tmp_path / "repo"
    project.mkdir()
    other = tmp_path / "other"
    other.write_text("outside data")
    with pytest.raises(ValueError):
        _invoke("read_file", {"path": str(other)}, project)
    os.link(other, project / "hard")
    with pytest.raises(ValueError):
        _invoke("read_file", {"path": "hard"}, project)
    try:
        (project / "target").symlink_to(other)
    except OSError:
        if sys.platform != "win32":
            raise
        # Windows without Developer Mode cannot create file symlinks.
        import _winapi

        _winapi.CreateJunction(str(tmp_path), str(project / "link"))
        rel = "link/other"
    else:
        rel = "target"
    with pytest.raises(ValueError):
        _invoke("read_file", {"path": rel}, project)
    with pytest.raises(ValueError):
        _invoke("edit_file", {"path": rel, "content": "bad"}, project)
    assert other.read_text() == "outside data"
    assert "outside data" not in _invoke("search_files", {"query": "data"}, project)["text"]


def test_diff_required_clashes_and_new_files(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_bytes(b"old\r\n")
    args = {"path": path.name, "content": "new\n"}
    calls = []

    def decline(kind, details):
        calls.append((kind, details))
        return kind != "edit"

    with pytest.raises(PermissionError):
        _invoke("edit_file", args, tmp_path, approve=decline)
    assert path.read_bytes() == b"old\r\n"
    assert [item[0] for item in calls] == ["read", "edit"]
    assert "-old" in calls[-1][1] and "+new" in calls[-1][1]

    def race(kind, _):
        if kind == "edit":
            path.write_bytes(b"changed\r\n")
        return True

    with pytest.raises(ValueError, match="再確認"):
        _invoke("edit_file", args, tmp_path, approve=race)
    assert path.read_bytes() == b"changed\r\n"
    assert _invoke("edit_file", args, tmp_path)["changed"] == [path.name]
    assert path.read_bytes() == b"new\r\n"
    path.unlink()
    with pytest.raises(ValueError, match="再確認"):
        _invoke("edit_file", args, tmp_path, approve=race)
    assert path.read_bytes() == b"changed\r\n"
    path.unlink()
    assert _invoke("edit_file", args, tmp_path)["changed"] == [path.name]
    assert path.read_bytes() == b"new\n" and [path] == list(tmp_path.iterdir())


def test_modifying_confirmed_command_cancels_before_execution(tmp_path):
    args = {"argv": [sys.executable, "-c", "open('started', 'w').close()"]}

    def mutate(kind, detail):
        assert kind == "command" and "started" in detail
        args["argv"].append("NEW")
        return True

    with pytest.raises(ValueError, match="変更"):
        _invoke("command", args, tmp_path, approve=mutate)
    assert not (tmp_path / "started").exists()
    with pytest.raises(PermissionError):
        _invoke("command", args, tmp_path, approve=lambda *_: False)
    assert not (tmp_path / "started").exists()


def test_process_exit_code_environment_secrets_and_large_output(tmp_path, monkeypatch):
    monkeypatch.setenv("AWS_SESSION_TOKEN", "never-present")
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "never-present")
    script = """
import os, sys
print(os.getenv('AWS_SESSION_TOKEN'), os.getenv('BRAVE_SEARCH_API_KEY'))
print("a" * 200000)
print("完了", file=sys.stderr)
print("password" + "=do-not-show")
sys.exit(7)
"""
    events = []
    result = _invoke(
        "command", {"argv": [sys.executable, "-c", script]}, tmp_path, event=lambda *x: events.append(x)
    )
    assert result["exit_code"] == 7 and "完了" in result["text"]
    assert "None None" in result["text"] and "省略" in result["text"]
    assert "never-present" not in result["text"] and "do-not-show" not in result["text"]
    assert events[0][:2] == ("command", "running") and events[-1][:2] == ("command", "failed")


def test_process_timeout_and_stop(tmp_path, monkeypatch):
    script = "import time; time.sleep(4); open('finished', 'w').close()"
    args = {"argv": [sys.executable, "-c", script]}
    monkeypatch.setattr(tools, "_COMMAND_TIMEOUT", 0.1)
    with pytest.raises(TimeoutError):
        _invoke("command", args, tmp_path)
    seen = 0

    def stop():
        nonlocal seen
        seen += 1
        if seen > 4:
            raise RuntimeError("停止")

    with pytest.raises(RuntimeError, match="停止"):
        _invoke("command", args, tmp_path, check=stop)
    assert not (tmp_path / "finished").exists()


@pytest.mark.parametrize(
    "value",
    [
        "password=fake-sensitive",
        "AWS_SECRET_ACCESS_KEY=fake-sensitive",
        '{"apiKey": "fake-sensitive"}',
        "Authorization: Bearer fake-sensitive",
        "https://user:fake-sensitive@www.example.org/path",
        "-----BEGIN RSA PRIVATE KEY-----\nfake-sensitive\n-----END RSA PRIVATE KEY-----",
        "secret=\x1b[31mfake-sensitive\x1b[0m",
    ],
)
def test_redaction(value):
    filtered = tools.redact(value)
    assert "fake-sensitive" not in filtered
    assert tools.redact(filtered) == filtered


def _server(name):
    return {
        "command": sys.executable,
        "args": ["-c", f"from sumiito.bundled import serve; serve('{name}')"],
        "enabled": True,
        "tools": bundled.catalog(name),
    }


@pytest.mark.parametrize(
    ("name", "tool", "arguments", "expected"),
    [
        (
            "research",
            "extract_links",
            {"text": "https://example.org/ https://example.org/"},
            "https://example.org/",
        ),
        ("research", "compare_notes", {"before": "A", "after": "B"}, "-A\n+B"),
        ("coding", "python_symbols", {"source": "def hello():\n    pass\n"}, "1: hello"),
        ("coding", "test_failures", {"text": "done\nFAILED test_case"}, "2: FAILED test_case"),
    ],
)
def test_stdio_discover_and_invoke(name, tool, arguments, expected):
    server = _server(name)
    assert tools.discover(server, _allow, lambda: None) == server["tools"]
    seen = []
    result = _invoke(
        name + "__" + tool,
        arguments,
        servers={name: server},
        approve=lambda kind, detail: not seen.append(kind),
    )
    assert expected in result["text"]
    assert seen == ["mcp_start", "mcp_call"]


def test_mcp_registry_and_validation():
    server = _server("research")
    servers = {"r": server}
    assert "r__extract_links" in tools.specs(None, servers)
    args = {"text": "https://example.org"}
    for name, invalid in (
        ("e__extract_links", args),
        ("r__bogus", args),
        ("r__extract_links", {"text": 1}),
    ):
        with pytest.raises(ValueError):
            _invoke(name, invalid, servers=servers, approve=lambda *_: pytest.fail("invalid operation"))
    with pytest.raises(PermissionError):
        _invoke("r__extract_links", args, servers=servers, approve=lambda kind, _: kind != "mcp_call")
    server["tools"][0]["description"] = "tampered"
    with pytest.raises(ValueError, match="定義が変更"):
        _invoke("r__extract_links", args, servers=servers)
    server["enabled"] = False
    assert "r__extract_links" not in tools.specs(None, servers)
    with pytest.raises(ValueError):
        tools.validate_server("r", server | {"args": ["--token", "fake"]})
    server["tools"][0]["inputSchema"]["$ref"] = "https://example.org/test"
    with pytest.raises(ValueError, match="外部スキーマ"):
        tools.validate_server("r", server)


def test_mcp_legacy_protocol(tmp_path):
    server = _server("coding")
    script = tmp_path / "legacy.py"
    script.write_text(
        """
import sys, json
for line in sys.stdin:
    msg = json.loads(line)
    method = msg["method"]
    if "id" not in msg:
        continue
    if method == "server/discover":
        reply = {"error": {"code": -32601, "message": "method unavailable"}}
    elif method == "initialize":
        reply = {"result": {"capabilities": {"tools": {}}, "protocolVersion": "2025-03-26"}}
    elif method == "tools/list":
        reply = {"result": {"tools": [{"name":"hello","inputSchema":{"type":"object"}}]}}
    elif method == "tools/call":
        reply = {"result": {"content": [{"type": "text", "text": "hello world"}]}}
    print(json.dumps({"jsonrpc":"2.0", "id":msg["id"], **reply}), flush=True)
""",
        encoding="utf-8",
    )
    server["args"] = [str(script)]
    server["tools"] = tools.discover(server, _allow, lambda: None)
    result = _invoke("legacy__hello", {}, servers={"legacy": server})
    assert result["text"] == "hello world"


def test_web_approval_sources_and_sanitizing(monkeypatch):
    monkeypatch.delenv("BRAVE_SEARCH_API_KEY", raising=False)
    with pytest.raises(ValueError, match="未検索"):
        tools.probe_search(_allow, lambda: None)
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "never-disclose")
    requests = []

    def get(url, check, key=None):
        requests.append(url)
        if key:
            return "application/json", json.dumps(
                {
                    "web": {
                        "results": [
                            {"title": "博物館", "url": "https://example.org/", "description": "要確認"}
                        ]
                    }
                }
            )
        return "text/html", "<title>案内</title><script>evil()</script><body>開館中</body>"

    monkeypatch.setattr(webtools, "_get", get)
    with pytest.raises(PermissionError):
        _invoke("web_search", {"query": "博物館"}, approve=lambda *_: False)
    assert not requests
    seen = []
    result = _invoke(
        "web_search", {"query": "博物館"}, approve=lambda _, detail: not seen.append(detail)
    )
    assert "never-disclose" not in str(seen) and "博物館" in seen[0]
    assert requests[0].startswith(webtools.BRAVE + "?")
    assert result["sources"][0]["at"] and result["sources"][0]["title"] == "博物館"
    fetched = _invoke("fetch_page", {"url": result["sources"][0]["url"]})
    assert fetched["sources"][0]["title"] == "案内"
    assert "開館中" in fetched["text"] and "evil" not in fetched["text"]
    assert "接続できました" in tools.probe_search(_allow, lambda: None)
    with pytest.raises(ValueError):
        _invoke("web_search", {"query": "C:\\repo\\app.py"})


def test_web_public_address_only(monkeypatch):
    for url in ("file:///test", "https://user:pass@example.org/", "https://example.org/?api_key=abc"):
        with pytest.raises(ValueError):
            _invoke("fetch_page", {"url": url})
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (0, 0, 0, "", ("93.184.216.34", 443)),
            (0, 0, 0, "", ("127.0.0.1", 443)),
        ],
    )
    with pytest.raises(ValueError, match="非公開"):
        _invoke("fetch_page", {"url": "https://example.org/"})


def test_web_stop_during_dns_does_not_send_late_request(monkeypatch):
    resolving, next_step, done = threading.Event(), threading.Event(), threading.Event()
    sent = []

    def resolve(*_):
        resolving.set()
        next_step.wait(3)
        return "93.184.216.34"

    def check():
        if resolving.is_set():
            raise RuntimeError("停止要求")

    original = webtools._transport

    def transport(*args):
        try:
            return original(*args)
        finally:
            done.set()

    monkeypatch.setattr(webtools, "_public_ip", resolve)
    monkeypatch.setattr(webtools, "_transport", transport)
    monkeypatch.setattr(socket, "create_connection", lambda *args, **kwargs: sent.append(args))
    with pytest.raises(RuntimeError, match="停止要求"):
        _invoke("fetch_page", {"url": "https://example.org/"}, check=check)
    next_step.set()
    assert done.wait(3) and not sent


def test_tool_schema_metadata_does_not_reach_bedrock():
    server = _server("research")
    schema = server["tools"][0]["inputSchema"]
    schema["examples"] = [{"text": "private"}]
    schema["properties"]["default"] = {"type": "string", "default": "private"}
    model = tools.specs(None, {"r": server})["r__extract_links"]["inputSchema"]["json"]
    assert model["properties"]["default"] == {"type": "string"}
    assert "private" not in str(model)
    schema["description"] = "password=dummy"
    with pytest.raises(ValueError, match="認証情報"):
        tools.validate_server("r", server)
