"""Validate and run portable, single-path workflow graphs without evaluating code."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from time import monotonic

from .tool_safety import redact


def builtins() -> dict[str, dict]:
    """Return independent copies, including when loading PyInstaller data files."""
    folder = Path(__file__).with_name("definitions")
    return {
        name: json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
        for name in ("research", "coding")
    }


_ID = re.compile(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}")
_TOOL = re.compile(r"[a-zA-Z0-9_-]{1,64}")
_TEMPLATE = re.compile(r"{{(input|result|exit_code|iteration)}}")
_BLOCK_TO_TOOL = {
    "search": "web_search",
    "file": "read_file",
    "edit": "edit_file",
    "command": "command",
}
# Fields with a trailing '?' can be omitted. Every other field is required.
_CONFIGS = {
    "input": (),
    "instruction": ("text",),
    "llm": ("text?",),
    "tool": ("name", "args"),
    "search": ("query",),
    "file": ("path",),
    "repeat": ("limit",),
    "condition": ("test", "value?"),
    "confirm": ("text",),
    "edit": ("path", "content"),
    "command": ("argv",),
    "output": ("text?",),
}
_SECRET = re.compile(
    r"(?i)(?:^|--?)(?:aws_secret_access_key|aws_session_token|password|passphrase|"
    r"secret|api[-_]?key|(?:access[-_]?)?token|authorization)(?:\s|[:=]|$)"
)
_ABS_PATH = re.compile(r"(?i)(?:\b[a-z]:[/\\]|\\\\|(?:^|[\s='\"(])(?:~/|/(?!/)[^\s/]))")


def _fields(obj: dict, fields: Iterable[str], location: str) -> None:
    required = {field for field in fields if not field.endswith("?")}
    allowed = {field.rstrip("?") for field in fields}
    if not isinstance(obj, dict) or not required <= obj.keys() <= allowed:
        raise ValueError(f"{location} の必須項目または項目名を確認してください。")


def _text(value: object, label: str, *, empty: bool = False) -> None:
    if not isinstance(value, str) or (not empty and not value.strip()):
        raise ValueError(f"{label} は文字列で指定してください。")


def _portable(value: object, depth: int = 0) -> None:
    if depth > 20:
        raise ValueError("定義の入れ子が深すぎます。")
    if isinstance(value, dict):
        for key, item in value.items():
            _text(key, "項目名")
            _portable(key, depth + 1)
            _portable(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _portable(item, depth + 1)
    elif isinstance(value, str):
        if redact(value) != value or _SECRET.search(value) or _ABS_PATH.search(value):
            raise ValueError(
                "定義に認証情報や絶対パスを含められません。相対パスや入力を使ってください。"
            )
    elif value is not None and not isinstance(value, (int, float, bool)):
        raise ValueError("定義は JSON の型のみ使用できます。")


def _validate_block(node: dict, tools: set[str]) -> None:
    kind, cfg, label = node["type"], node["config"], node["id"]
    if not isinstance(kind, str) or kind not in _CONFIGS:
        raise ValueError(f"{label} は未対応のブロックです。")
    _fields(cfg, _CONFIGS[kind], label)
    for key, value in cfg.items():
        if key == "limit":
            if type(value) is not int or not 1 <= value <= 10:
                raise ValueError(f"{label} の繰り返しは 1〜10 回の整数で指定してください。")
        elif key == "argv":
            if not isinstance(value, list) or not value or not all(isinstance(a, str) for a in value):
                raise ValueError(f"{label} の argv は空でない文字列配列にしてください。")
            _text(value[0], f"{label} の実行ファイル名")
        elif key == "args":
            if not isinstance(value, dict):
                raise ValueError(f"{label} の args はオブジェクトにしてください。")
        else:
            _text(value, f"{label} の {key}", empty=key == "content" or kind in {"llm", "output"})
    if kind == "condition":
        if cfg["test"] not in {"success", "contains", "equals", "starts_with"}:
            raise ValueError(f"{label} の条件が不明です。")
        if cfg["test"] != "success":
            _text(cfg.get("value"), f"{label} の比較値")
    if "path" in cfg and ".." in cfg["path"].replace("\\", "/").split("/"):
        raise ValueError(f"{label} にはプロジェクト内の相対パスを指定してください。")
    tool = cfg["name"] if kind == "tool" else _BLOCK_TO_TOOL.get(kind)
    if tool and tool not in tools:
        raise ValueError(f"{label} が使うツール {tool} が定義にありません。")


def validate(definition: dict, known_tools: Iterable[str] | None = None) -> None:
    """Validate structural portability even on a host without the required MCP servers."""
    _fields(definition, ("schema", "id", "name", "version", "role", "tools", "nodes", "edges"), "定義")
    if type(definition["schema"]) is not int or definition["schema"] != 1:
        raise ValueError("対応する定義形式は schema 1 です。")
    for key in ("id", "name", "version", "role"):
        _text(definition[key], key)
    if not _ID.fullmatch(definition["id"]):
        raise ValueError("ID は半角英字で始まる 64 文字以内の英数字、-、_ で指定してください。")
    _portable(definition)
    if len(json.dumps(definition, ensure_ascii=False, allow_nan=False).encode()) > 512_000:
        raise ValueError("定義が大きすぎます。")
    tools = definition["tools"]
    if not isinstance(tools, list) or not all(isinstance(t, str) and _TOOL.fullmatch(t) for t in tools):
        raise ValueError("tools は有効なツール名の配列にしてください。")
    if len(set(tools)) != len(tools):
        raise ValueError("ツール名が重複しています。")
    if known_tools is not None and (missing := set(tools).difference(known_tools)):
        raise ValueError(
            "未登録のツールがあります。接続と割り当てを確認してください。 " + ", ".join(sorted(missing))
        )

    nodes, edges = definition["nodes"], definition["edges"]
    if not isinstance(nodes, list) or not 2 <= len(nodes) <= 100 or not isinstance(edges, list):
        raise ValueError("2〜100 個のブロックと接続の配列を指定してください。")
    by_id = {}
    for node in nodes:
        _fields(node, ("id", "type", "x", "y", "config"), "ブロック")
        key = node["id"]
        if not isinstance(key, str) or not _TOOL.fullmatch(key) or key in by_id:
            raise ValueError("ブロック ID が無効または重複しています。")
        if not all(type(node[c]) in (int, float) and abs(node[c]) <= 1_000_000 for c in ("x", "y")):
            raise ValueError(f"{key} の座標が無効です。")
        _validate_block(node, set(tools))
        by_id[key] = node
    if sum(node["type"] == "input" for node in nodes) != 1:
        raise ValueError("入力ブロックを 1 個配置してください。")

    parents: dict[str, set[str]] = {key: set() for key in by_id}
    branches: dict[str, set[str]] = {key: set() for key in by_id}
    for edge in edges:
        _fields(edge, ("source", "target", "branch?"), "接続")
        src, dst, branch = edge["source"], edge["target"], edge.get("branch", "")
        if not all(isinstance(i, str) and i in by_id for i in (src, dst)):
            raise ValueError("存在しないブロックへの接続です。")
        if not isinstance(branch, str) or branch in branches[src]:
            raise ValueError(f"{src} の出力先が重複しています。")
        parents[dst].add(src)
        branches[src].add(branch)
    # A cycle is safe only when it must traverse a counted repeat edge.
    # Remove just those edges, then prove that all other paths terminate.
    forward = {key: set() for key in by_id}
    successors = {key: set() for key in by_id}
    for edge in edges:
        src, dst = edge["source"], edge["target"]
        successors[src].add(dst)
        if by_id[src]["type"] != "repeat" or edge.get("branch") != "yes":
            forward[dst].add(src)
    try:
        TopologicalSorter(forward).prepare()
    except CycleError as error:
        raise ValueError("繰り返しブロックを通らない循環があります。") from error

    def reachable(start):
        pending, seen = [start], set()
        while pending:
            current = pending.pop()
            if current not in seen:
                seen.add(current)
                pending.extend(successors[current])
        return seen

    start = next(k for k, node in by_id.items() if node["type"] == "input")
    if reachable(start) != set(by_id) or not any(n["type"] == "output" for n in nodes):
        raise ValueError("未接続のブロックがあるか、出力がありません。")
    for edge in edges:
        src, dst = edge["source"], edge["target"]
        if by_id[src]["type"] == "repeat" and edge.get("branch") == "yes":
            if src == dst or src not in reachable(dst):
                raise ValueError(f"{src} の「戻る」は繰り返す手順の先頭に接続してください。")
    for key, node in by_id.items():
        kind = node["type"]
        required = (
            {"yes", "no"} if kind in {"condition", "repeat"} else set() if kind == "output" else {""}
        )
        if branches[key] != required or bool(parents[key]) != (kind != "input"):
            raise ValueError(f"{key} の接続が不足しているか、入出力が不正です。")
        if kind == "condition" and node["config"]["test"] == "success":
            for p in parents[key]:
                prev = by_id[p]
                if prev["type"] != "command" and prev["config"].get("name") != "command":
                    raise ValueError(f"{key} の終了コード判定はコマンドの直後に接続してください。")


def _fill(value, variables: dict[str, str], budget: list[int] | None = None):
    # One pass only. Project text and tool results are never evaluated as templates.
    if budget is None:
        budget = [1_000_000]
    if isinstance(value, str):
        budget[0] -= len(value) + sum(
            len(variables[m[1]]) - len(m[0]) for m in _TEMPLATE.finditer(value)
        )
        if budget[0] < 0:
            raise ValueError("展開後のブロック設定が大きすぎます。")
        return _TEMPLATE.sub(lambda m: variables[m[1]], value)
    if isinstance(value, list):
        return [_fill(item, variables, budget) for item in value]
    if isinstance(value, dict):
        return {key: _fill(item, variables, budget) for key, item in value.items()}
    return value


def run(
    definition: dict,
    prompt: str,
    *,
    llm: Callable[[str], str],
    invoke: Callable[[str, dict], dict],
    approve: Callable[[str, str], bool],
    check: Callable[[], None],
    event: Callable[[str, str, str], None],
    dry: bool = False,
) -> str:
    """Follow a single deterministic path. All capabilities are supplied by the host."""
    graph = deepcopy(definition)
    validate(graph)
    nodes = {node["id"]: node for node in graph["nodes"]}
    edges = {(e["source"], e.get("branch", "")): e["target"] for e in graph["edges"]}
    key = next(k for k, node in nodes.items() if node["type"] == "input")
    result, exit_code, calls = prompt, "", 0
    deadline = monotonic() + 600
    repeats: dict[str, int] = {}
    iteration = 1
    for _ in range(200):
        check()
        if monotonic() > deadline:
            raise TimeoutError("エージェントの実行時間が 10 分を超えました。")
        kind, branch = nodes[key]["type"], ""
        label = f"{key} ({kind})"
        event("block", "running", label)
        try:
            cfg = _fill(
                nodes[key]["config"],
                {"input": prompt, "result": result, "exit_code": exit_code, "iteration": str(iteration)},
            )
            if kind == "instruction":
                result += "\n" + cfg["text"]
            elif kind == "llm":
                result = "[模擬応答]" if dry else llm(cfg.get("text") or result)
            elif kind == "repeat":
                count = repeats.get(key, 0)
                if count < cfg["limit"]:
                    repeats[key] = count + 1
                    iteration = count + 2
                    branch = "yes"
                else:
                    branch = "no"
                label += f" {repeats[key]}/{cfg['limit']}"
            elif kind == "condition":
                test = cfg["test"]
                if test == "success":
                    passed = exit_code == "0"
                elif test == "starts_with":
                    passed = result.lstrip().startswith(cfg["value"])
                elif test == "contains":
                    passed = cfg["value"] in result
                else:
                    passed = cfg["value"] == result
                branch = "yes" if passed else "no"
            elif kind == "confirm":
                if not dry and not approve("confirm", cfg["text"]):
                    raise PermissionError("確認が拒否されました。以降の処理は未実行です。")
            elif kind == "tool" or kind in _BLOCK_TO_TOOL:
                calls += 1
                if calls > 16:
                    raise ValueError("ツール呼び出しが 16 回を超えます。")
                name, args = (
                    (cfg["name"], cfg["args"]) if kind == "tool" else (_BLOCK_TO_TOOL[kind], cfg)
                )
                answer = {"text": f"[模擬実行 {name}]", "exit_code": 0} if dry else invoke(name, args)
                result, exit_code = answer["text"], str(answer.get("exit_code", ""))
            elif kind == "output":
                result = cfg.get("text") or result
            if len(result) > 1_000_000:
                raise ValueError("ブロックの出力が大きすぎます。")
            check()
        except Exception as error:
            event("block", "denied" if isinstance(error, PermissionError) else "failed", label)
            raise
        event("block", "success", label + (f" → {branch}" if branch else ""))
        if kind == "output":
            return result
        key = edges[key, branch]
    raise ValueError("手順全体の上限（200 ブロック）に達しました。")
