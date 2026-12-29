"""Local stdio MCP client. Server configuration never comes from an agent."""

from __future__ import annotations

import copy
import json
import os
import queue
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from . import __version__
from .tool_safety import (
    Approve,
    Check,
    Event,
    command_details,
    display,
    process,
    redact,
    require,
    validate_argv,
)

_INFO = {"name": "sumiito", "version": __version__}
_META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientInfo": _INFO,
    "io.modelcontextprotocol/clientCapabilities": {},
}
_LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
_LIMIT = 1024 * 1024


def _validate_schema_refs(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in {"$ref", "$dynamicRef", "$recursiveRef"} and (
                not isinstance(v, str) or not v.startswith("#")
            ):
                raise ValueError("外部スキーマを参照する MCP ツールは登録できません。")
            _validate_schema_refs(v)
    elif isinstance(obj, list):
        for item in obj:
            _validate_schema_refs(item)
    elif isinstance(obj, str) and redact(obj) != obj:
        raise ValueError("MCP のスキーマに認証情報または制御文字が含まれています。")


def model_schema(schema):
    """Omit optional example data. Never rename properties such as 'default'."""
    if isinstance(schema, list):
        return [model_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    result = {}
    for key, value in schema.items():
        if key in {"default", "examples", "example", "$comment"}:
            continue
        if key in {
            "properties",
            "$defs",
            "patternProperties",
            "definitions",
            "dependentSchemas",
        } and isinstance(value, dict):
            result[key] = {name: model_schema(sub) for name, sub in value.items()}
        elif key in {"enum", "const"}:
            result[key] = copy.deepcopy(value)
        else:
            result[key] = model_schema(value)
    return result


def _tools(raw: list, prefix: str) -> list[dict]:
    if not isinstance(raw, list) or len(raw) > 200 or len(display(raw)) > _LIMIT:
        raise ValueError("MCP ツール一覧の形式または件数（最大 200 件）を確認してください。")
    result = []
    names = set()
    for item in raw:
        if not isinstance(item, dict):
            raise TypeError("MCP ツールの形式が不正です。")
        name, schema, description = (
            item.get("name"),
            item.get("inputSchema"),
            item.get("description") or "",
        )
        if (
            not isinstance(name, str)
            or not re.fullmatch(r"[a-zA-Z0-9_-]+", name)
            or len(prefix + name) > 64
            or name in names
            or not isinstance(description, str)
            or not isinstance(schema, dict)
            or schema.get("type") != "object"
        ):
            raise ValueError(
                "MCP ツール名または inputSchema が不正です。サーバー名を含め英数字・-・_ 64 文字までです。"
            )
        _validate_schema_refs(schema)
        result.append({"name": name, "description": redact(description)[:2000], "inputSchema": schema})
        names.add(name)
    return result


def validate_server(id: str, server: dict) -> None:
    if (
        not isinstance(id, str)
        or not re.fullmatch(r"[a-zA-Z][A-Za-z0-9_-]{0,31}", id)
        or "__" in id
        or id.endswith("_")
    ):
        raise ValueError("MCP サーバー ID は半角英字始まりの英数字・-・_（32 文字以内）にしてください。")
    if (
        not isinstance(server, dict)
        or not server.keys() <= {"command", "args", "enabled", "tools"}
        or not isinstance(server.get("command"), str)
        or not isinstance(server.get("args", []), list)
        or type(server.get("enabled", True)) is not bool
    ):
        raise ValueError("MCP の登録内容を確認してください。")
    validate_argv([server["command"], *server.get("args", [])])
    _tools(server.get("tools", []), id + "__")


class _RPCError(RuntimeError):
    def __init__(self, error: dict):
        self.code = error.get("code")
        super().__init__(f"MCP エラー ({self.code})  {redact(str(error.get('message', ''))[:500])}")


class _Session:
    def __init__(self, child, check: Check):
        self.child = child
        self.check = check
        self.seq = 0
        self.modern = True
        self.lines = queue.Queue(maxsize=16)
        self.done = threading.Event()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        with self.child.stdout as pipe:
            while not self.done.is_set():
                line = pipe.readline(_LIMIT + 1)
                while not self.done.is_set():
                    try:
                        self.lines.put(line, timeout=0.2)
                        break
                    except queue.Full:
                        continue
                if not line or len(line) > _LIMIT:
                    return

    def _send(self, message: dict):
        data = (display({"jsonrpc": "2.0", **message}) + "\n").encode()
        if len(data) > _LIMIT:
            raise ValueError("MCP リクエストが大きすぎます。")
        self.check()
        # A server can stop reading stdin even after it has listed its tools.
        # Use an independent handle so cleanup can terminate a blocked writer.
        fd = os.dup(self.child.stdin.fileno())
        result = queue.Queue(maxsize=1)

        def write():
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(data)
            except OSError:
                result.put(False)
            else:
                result.put(True)

        threading.Thread(target=write, daemon=True).start()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            self.check()
            try:
                if result.get(timeout=0.1):
                    return
                raise RuntimeError("MCP サーバーへの書き込みに失敗しました。")
            except queue.Empty:
                pass
        raise TimeoutError("MCP の送信が時間切れになりました。結果は不明です。")

    def request(self, method: str, params: dict, timeout: float = 30) -> dict:
        self.seq += 1
        if self.modern:
            params = {**params, "_meta": _META}
        self._send({"id": self.seq, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.check()
            try:
                line = self.lines.get(timeout=0.1)
            except queue.Empty:
                continue
            if not line:
                raise RuntimeError("MCP サーバーが応答せずに終了しました。")
            if len(line) > _LIMIT:
                raise ValueError("MCP 応答が上限（1 MiB）を超えました。")
            try:
                msg = json.loads(line)
            except ValueError:
                raise ValueError("MCP 標準出力に JSON 以外のデータがあります。") from None
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                raise ValueError("MCP JSON-RPC 応答が不正です。")
            if "method" in msg:
                # No roots, sampling, execution or elicitation capabilities.
                if "id" in msg and not self.modern:
                    reply = (
                        {"result": {}}
                        if msg["method"] == "ping"
                        else {"error": {"code": -32601, "message": "Unsupported"}}
                    )
                    self._send({"id": msg["id"], **reply})
                continue
            if msg.get("id") != self.seq:
                continue
            if isinstance(msg.get("error"), dict):
                raise _RPCError(msg["error"])
            if not isinstance(msg.get("result"), dict):
                raise TypeError("MCP の応答に result がありません。")
            return msg["result"]
        raise TimeoutError("MCP の応答が時間切れになりました。結果は不明です。")

    def connect(self):
        try:
            reply = self.request("server/discover", {}, timeout=2)
            if _META["io.modelcontextprotocol/protocolVersion"] not in reply.get(
                "supportedVersions", []
            ):
                raise ValueError("MCP のプロトコル版が一致しません。")
        except (_RPCError, TimeoutError) as exc:
            if isinstance(exc, _RPCError) and exc.code == -32022:
                raise ValueError("MCP のプロトコル版が一致しません。") from None
            self.modern = False
            reply = self.request(
                "initialize", {"protocolVersion": _LEGACY[0], "capabilities": {}, "clientInfo": _INFO}
            )
            if reply.get("protocolVersion") not in _LEGACY:
                raise ValueError("MCP のプロトコル版が一致しません。")
            self._send({"method": "notifications/initialized"})
        if "tools" not in reply.get("capabilities", {}):
            raise ValueError("MCP サーバーがツールを提供していません。")

    def catalog(self):
        tools, params = [], {}
        for _ in range(20):
            page = self.request("tools/list", params)
            if not isinstance(page.get("tools"), list):
                raise TypeError("MCP ツールの一覧を取得できません。")
            tools.extend(page["tools"])
            if not page.get("nextCursor"):
                return _tools(tools, "")
            params = {"cursor": page["nextCursor"]}
        raise ValueError("MCP ツール一覧のページ数が上限に達しました。")


@contextmanager
def _connect(server: dict, approve: Approve, check: Check, event: Event):
    argv = [server["command"], *server.get("args", [])]
    cwd = Path.cwd().resolve()
    require(
        approve,
        check,
        "mcp_start",
        f"MCP サーバー起動・ツール一覧取得（stdio）\n{command_details(argv, cwd)}",
    )
    event("mcp", "running", f"stdio  {display(argv)}")
    check()
    with process(argv, cwd, mcp=True) as child:
        session = _Session(child, check)
        try:
            session.connect()
            yield session
        except Exception:
            event("mcp", "failed", "MCP 接続または操作を中断しました。")
            raise
        finally:
            session.done.set()
    event("mcp", "success", "MCP 接続を終了しました。")


def discover(server: dict, approve: Approve, check: Check) -> list[dict]:
    server = copy.deepcopy(server)
    validate_server("local", server)
    if not server.get("enabled", True):
        raise ValueError("サーバーが無効です。")
    with _connect(server, approve, check, lambda *_: None) as session:
        return session.catalog()


def call(name: str, args: dict, servers: dict, approve: Approve, check: Check, event: Event) -> dict:
    from jsonschema import Draft202012Validator
    from jsonschema.exceptions import SchemaError, ValidationError

    id, sep, tool = name.partition("__")
    if not sep or id not in servers or not servers[id].get("enabled"):
        raise ValueError("未登録または無効なツールです。")
    server = servers[id]
    validate_server(id, server)
    allowed = next((t for t in _tools(server.get("tools", []), id + "__") if t["name"] == tool), None)
    if not allowed:
        raise ValueError("登録されていない MCP ツールです。")
    try:
        schema = allowed["inputSchema"]
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema).validate(args)
    except (SchemaError, ValidationError):
        raise ValueError("MCP ツールの引数または入力スキーマが不正です。") from None
    raw = display(args)
    if redact(raw) != raw:
        raise ValueError("認証情報を含む可能性のある MCP 引数は送信できません。")
    with _connect(server, approve, check, event) as session:
        if allowed not in session.catalog():
            raise ValueError("MCP ツールの定義が変更されました。再取得して内容を確認してください。")
        require(
            approve,
            check,
            "mcp_call",
            f"送信先  stdio {id}  {server['command']}\nツール  {tool}\n引数  {raw}\n外部送信やファイルの変更など、影響は不明です。",
        )
        reply = session.request("tools/call", {"name": tool, "arguments": args})
    text = "\n".join(
        str(item.get("text", ""))
        for item in reply.get("content", [])
        if isinstance(item, dict) and item.get("type") == "text"
    )
    if not text and "structuredContent" in reply:
        text = display(reply["structuredContent"])
    text = redact(text)
    if reply.get("isError"):
        raise RuntimeError("MCP ツールの処理が失敗しました。 " + text[:500])
    if len(text) > 16000:
        text = text[:16000] + "\n…（以下省略）"
    return {"text": text or "MCP の処理が完了しました。テキスト結果はありません。"}
