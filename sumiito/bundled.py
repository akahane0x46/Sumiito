"""Two text-only stdio MCP servers. No filesystem, shell or network tools."""

import ast
import json
import re
import sys
from difflib import unified_diff

from . import __version__

_TOOLS = {
    "research": {
        "extract_links": (
            "与えられた文章から重複しない HTTP(S) リンクを順に抽出します。通信はしません。",
            ["text"],
        ),
        "compare_notes": ("入力した 2 つの資料の違いを行単位で比較します。", ["before", "after"]),
    },
    "coding": {
        "python_symbols": (
            "入力した Python コードを実行せず、クラス・関数の定義行を調べます。",
            ["source"],
        ),
        "test_failures": (
            "入力したテストログから失敗や例外の候補を行番号付きで抜き出します。",
            ["text"],
        ),
    },
}
_LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
_MODERN = "2026-07-28"
_MAX_INPUT = 64000


def catalog(name: str) -> list[dict]:
    return [
        {
            "name": tool,
            "description": description,
            "inputSchema": {
                "type": "object",
                "properties": {key: {"type": "string", "maxLength": _MAX_INPUT} for key in keys},
                "required": keys.copy(),
                "additionalProperties": False,
            },
        }
        for tool, (description, keys) in _TOOLS[name].items()
    ]


def _run(name: str, tool: str, args: dict) -> str:
    if tool not in _TOOLS[name] or not isinstance(args, dict) or set(args) != set(_TOOLS[name][tool][1]):
        raise ValueError("ツール名または引数が正しくありません。")
    if not all(isinstance(value, str) and len(value) <= _MAX_INPUT for value in args.values()):
        raise ValueError("引数ごとに 64,000 文字以内の文章を指定してください。")
    if tool == "extract_links":
        links = re.findall(r"""https?://[^\s<>"'【】「」]+""", args["text"])
        return (
            "\n".join(dict.fromkeys(link.rstrip(".,;:。、「」）)]") for link in links)) or "リンクなし"
        )
    if tool == "compare_notes":
        lines = unified_diff(
            args["before"].splitlines(),
            args["after"].splitlines(),
            fromfile="before",
            tofile="after",
            lineterm="",
        )
        return "\n".join(lines) or "差分なし"
    if tool == "python_symbols":
        try:
            tree = ast.parse(args["source"])
        except (SyntaxError, RecursionError) as exc:
            raise ValueError(f"構文を確認してください（{getattr(exc, 'lineno', '?')} 行目）。") from None
        rows = sorted(
            (node.lineno, node.name)
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        )
        return "\n".join(f"{line}: {symbol}" for line, symbol in rows) or "定義なし"
    matches = (
        f"{n}: {line}"
        for n, line in enumerate(args["text"].splitlines(), 1)
        if re.search(
            r"(?i)\b(?:fail(?:ed|ure)?|[\w.]*error|[\w.]*exception|traceback)\b|失敗|例外", line
        )
    )
    return "\n".join(matches) or "失敗を示す行は見つかりません。"


def _response(name: str, msg: dict) -> dict:
    result = {"jsonrpc": "2.0", "id": msg.get("id")}
    info = {"name": "sumiito-" + name, "version": __version__}
    method = msg.get("method")
    params = msg.get("params", {})
    if not isinstance(params, dict) or not isinstance(params.get("_meta", {}), dict):
        return {**result, "error": {"code": -32602, "message": "Invalid params"}}
    version = params.get("_meta", {}).get("io.modelcontextprotocol/protocolVersion")
    if version and version != _MODERN:
        return {
            **result,
            "error": {
                "code": -32022,
                "message": "Unsupported protocol version",
                "data": {"supported": [_MODERN, *_LEGACY], "requested": version},
            },
        }
    data = {}
    if method == "server/discover":
        data = {"supportedVersions": [_MODERN, *_LEGACY], "capabilities": {"tools": {}}}
    elif method == "initialize":
        legacy = params.get("protocolVersion")
        data = {
            "protocolVersion": legacy if legacy in _LEGACY else _LEGACY[0],
            "capabilities": {"tools": {}},
            "serverInfo": info,
        }
    elif method == "tools/list":
        data = {"tools": catalog(name)}
    elif method == "tools/call":
        try:
            text = _run(name, params.get("name"), params.get("arguments", {}))
        except (TypeError, ValueError) as exc:
            text = str(exc)
            data["isError"] = True
        data["content"] = [{"type": "text", "text": text}]
    elif method != "ping":
        return {**result, "error": {"code": -32601, "message": "Unknown method"}}
    if version:
        data.update(resultType="complete", _meta={"io.modelcontextprotocol/serverInfo": info})
    return {**result, "result": data}


def serve(name: str) -> int:
    if name not in _TOOLS:
        raise ValueError("標準サーバーを指定してください。")
    while line := sys.stdin.buffer.readline(1024 * 1024 + 1):
        if len(line) > 1024 * 1024:
            return 1
        try:
            msg = json.loads(line)
            if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
                raise ValueError()
            if "id" not in msg:
                continue
            reply = _response(name, msg)
        except (ValueError, RecursionError):
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        sys.stdout.buffer.write((json.dumps(reply, ensure_ascii=False) + "\n").encode())
        sys.stdout.buffer.flush()
    return 0
