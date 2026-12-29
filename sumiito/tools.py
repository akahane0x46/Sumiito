"""The same permission boundary for model tools and user-defined blocks."""

from __future__ import annotations

import copy
import difflib
import os
import re
import stat
import tempfile
import threading
import time
from pathlib import Path, PureWindowsPath

from . import mcp_client, webtools
from .mcp_client import discover, validate_server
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
from .webtools import probe_search

__all__ = ["discover", "execute", "probe_search", "redact", "specs", "validate_server"]

_MAX_BYTES = 512 * 1024
_MAX_TEXT = 16000
_MAX_FILES = 2000
_COMMAND_TIMEOUT = 120
_EXCLUDED = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "venv",
    ".venv",
    "__pycache__",
    ".sumiito",
    ".aws",
    ".azure",
    ".ssh",
    ".gnupg",
    ".kube",
    ".docker",
    ".config",
    ".netrc",
    "_netrc",
    ".git-credentials",
    ".npmrc",
    ".pypirc",
    ".pgpass",
    ".vault-token",
    "authorized_keys",
    "known_hosts",
    "id_rsa",
    "id_dsa",
    "id_ecdsa",
    "id_ed25519",
}
_SECRET = re.compile(
    r"(?i)(?:^|[._-])(?:env|credentials?|secrets?|passwords?|tokens?|private[_-]?key|api[_-]?keys?)(?:$|[._-])"
    r"|\.(?:pem|key|pfx|p12|kdbx|jks|keystore|ppk|der|sqlite3?|db3?)(?:$|-)"
)
_RULES = "除外対象  リンク、認証ファイル・鍵、環境設定、DB、.git、.sumiito、依存関係のフォルダなど"


def _schema(description: str, required: list[str], **fields: str) -> dict:
    props = {k: {"type": v} for k, v in fields.items()}
    if "argv" in props:
        props["argv"].update(items={"type": "string"}, minItems=1)
    return {
        "description": description,
        "inputSchema": {
            "json": {
                "type": "object",
                "properties": props,
                "required": required,
                "additionalProperties": False,
            }
        },
    }


WORKSPACE_TOOLS = {"list_files", "search_files", "read_file", "edit_file", "command"}
_BUILTINS = {
    "save_report": _schema(
        "利用者が選んだ保存先に調査レポートを保存。path は .md または .txt のファイル名のみ。content は本文。",
        ["path", "content"],
        path="string",
        content="string",
    ),
    "list_files": _schema("プロジェクトの相対パスを再帰的に列挙。path は省略可。", [], path="string"),
    "search_files": _schema(
        "プロジェクト内の文字列を検索。path は対象フォルダ（省略可）。",
        ["query"],
        query="string",
        path="string",
    ),
    "read_file": _schema(
        "相対 path の UTF-8 テキストを行番号付きで読む。start は先頭行（1 始まり）、lines は最大 500。",
        ["path"],
        path="string",
        start="integer",
        lines="integer",
    ),
    "edit_file": _schema(
        "相対 path のファイルを作成・更新。content は変更後の全文。差分は利用者が確認します。",
        ["path", "content"],
        path="string",
        content="string",
    ),
    "command": _schema(
        "プロジェクトでコマンドを実行。argv はプログラム名と各引数からなる配列。", ["argv"], argv="array"
    ),
    "web_search": _schema(
        "Brave Search で公開情報を検索。query にコード・パス・会話を含めない。",
        ["query"],
        query="string",
    ),
    "fetch_page": _schema("公開ページのテキストを URL で取得。", ["url"], url="string"),
}


def specs(project: str | None, servers: dict, folders=None) -> dict[str, dict]:
    """Complete catalog. The caller intersects this with the thread's grants."""
    catalog = {name: {"name": name, **copy.deepcopy(s)} for name, s in _BUILTINS.items()}
    if project and folders:
        for name in WORKSPACE_TOOLS:
            catalog[name]["inputSchema"]["json"]["properties"]["workspace"] = {
                "type": "integer",
                "enum": list(range(1, len(folders) + 2)),
                "description": "作業フォルダ番号。省略時は 1（主プロジェクト）。追加分は 2 から順番。",
            }
    for server_id, server in servers.items():
        validate_server(server_id, server)
        if not server.get("enabled"):
            continue
        for tool in server.get("tools", []):
            name = f"{server_id}__{tool['name']}"
            catalog[name] = {
                "name": name,
                "description": tool.get("description") or name,
                "inputSchema": {"json": mcp_client.model_schema(tool["inputSchema"])},
            }
    return catalog


def _root(project: str | None) -> Path:
    if not project:
        raise ValueError("プロジェクトを選択してください。")
    root = Path(project).resolve(strict=True)
    if root != Path(project).absolute() or not root.is_dir():
        raise ValueError("作業フォルダがありません。")
    return root


def _excluded(name: str) -> bool:
    return (
        name.lower() in _EXCLUDED
        or name.startswith(".sumiito-")
        or bool(_SECRET.search(name))
        or name.endswith((" ", "."))
        or ":" in name
        or PureWindowsPath(name).is_reserved()
        or any(ord(c) < 32 for c in name)
        or redact(name) != name
    )


def _check_entry(path: Path) -> os.stat_result:
    info = path.lstat()
    if (
        stat.S_ISLNK(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or not (stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1))
    ):
        raise ValueError("リンクや特殊なファイルは操作できません。")
    return info


def _path(root: Path, raw: str, *, create: bool = False) -> Path:
    rel = Path(raw)
    if not raw or rel.anchor or PureWindowsPath(raw).anchor or any(_excluded(p) for p in rel.parts):
        raise ValueError("除外対象またはプロジェクト外のパスです。")
    path = root
    for i, part in enumerate(rel.parts):
        path = path / part
        try:
            _check_entry(path)
        except FileNotFoundError:
            if not (create and i == len(rel.parts) - 1):
                raise ValueError("プロジェクト内にファイルまたは親フォルダがありません。") from None
    resolved = path.resolve()
    if not resolved.is_relative_to(root) or any(_excluded(p) for p in resolved.relative_to(root).parts):
        raise ValueError("許可された範囲外のパスです。")
    return path


def _read(path: Path) -> tuple[bytes, os.stat_result]:
    info = _check_entry(path)
    if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_BYTES:
        raise ValueError("読み取り対象は 512 KiB 以下の通常ファイルです。")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as f:
        fd_info = os.fstat(f.fileno())
        if not os.path.samestat(info, fd_info) or fd_info.st_nlink != 1:
            raise ValueError("読み取り前に対象が変更されました。")
        raw = f.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES or b"\0" in raw:
        raise ValueError("バイナリまたは読み取り上限を超えるファイルです。")
    return raw, info


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("UTF-8 のテキストファイルを指定してください。") from None


def _clip(text: str) -> str:
    return text if len(text) <= _MAX_TEXT else text[:_MAX_TEXT] + "\n…（以下省略）"


def _walk(root: Path, folder: Path, query: str | None, check: Check) -> str:
    if not folder.is_dir():
        raise ValueError("検索範囲にはフォルダを指定してください。")
    if query is not None and (not query or len(query) > 1024):
        raise ValueError("検索する文字列を 1～1024 文字で指定してください。")
    found = []
    count = size = 0
    for directory, dirs, files in os.walk(folder, followlinks=False):
        check()
        current = Path(directory)
        dirs.sort()
        for name in dirs.copy():
            try:
                _path(root, str((current / name).relative_to(root)))
            except (OSError, ValueError):
                dirs.remove(name)
        for name in sorted(files):
            check()
            rel = (current / name).relative_to(root).as_posix()
            try:
                path = _path(root, rel)
                count += 1
                if count > _MAX_FILES:
                    return "\n".join(found + ["…（調査件数の上限に到達）"])
                if query is None:
                    found.append(rel)
                    size += len(rel) + 1
                else:
                    text = redact(_decode(_read(path)[0]))
                    for n, line in enumerate(text.splitlines(), 1):
                        if query in line:
                            entry = f"{rel}:{n}: {line[:600]}"
                            found.append(entry)
                            size += len(entry) + 1
                            if size > _MAX_TEXT:
                                break
            except (OSError, ValueError):
                continue
            if size > _MAX_TEXT:
                return _clip("\n".join(found))
    return "\n".join(found) or "該当なし（除外対象、読み取り不能なファイルを除く）"


def _edit(
    root: Path, path: Path, content: str, approve: Approve, check: Check, *, new_only=False
) -> dict:
    rel = path.relative_to(root).as_posix()
    original, info = _read(path) if not new_only and path.exists() else (b"", None)
    before = _decode(original)
    if len(content.encode()) > _MAX_BYTES or "\0" in content:
        raise ValueError("編集対象は 512 KiB 以下のテキストです。")
    if redact(content) != content or redact(before) != before:
        raise ValueError("秘密情報または制御文字の可能性があります。手動で内容を確認してください。")
    # Keep the original UTF-8 BOM and consistent CRLF line endings.
    if b"\r\n" in original and b"\n" not in original.replace(b"\r\n", b""):
        content = content.replace("\r\n", "\n").replace("\n", "\r\n")
    data = (b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b"") + content.encode()
    if data == original and info:
        return {"text": f"{rel} に変更はありません。", "changed": []}
    diff = "".join(
        line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
        for line in difflib.unified_diff(
            before.splitlines(keepends=True),
            content.splitlines(keepends=True),
            fromfile=f"a/{rel}" if info else "/dev/null",
            tofile=f"b/{rel}",
        )
    )
    operation = "変更" if info else "新規作成"
    require(approve, check, "edit", f"{operation} 1 件  {root}\n{display(rel)}\n{diff}")
    conflict = "確認後にファイルが変更されました。差分を再確認してください。"
    _path(root, rel, create=True)
    fd, filename = tempfile.mkstemp(dir=path.parent, prefix=".sumiito-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        if info:
            os.chmod(filename, stat.S_IMODE(info.st_mode) & 0o777)
        check()
        _path(root, rel, create=True)
        if info:
            if not path.exists():
                raise ValueError(conflict)
            current, new_info = _read(path)
            if (
                current != original
                or not os.path.samestat(info, new_info)
                or info.st_mtime_ns != new_info.st_mtime_ns
                or info.st_mode != new_info.st_mode
            ):
                raise ValueError(conflict)
            os.replace(filename, path)
        else:
            try:
                os.link(filename, path)
            except FileExistsError:
                raise ValueError(conflict) from None
    finally:
        Path(filename).unlink(missing_ok=True)
    return {"text": f"{rel} を{operation}しました。", "changed": [rel]}


def _local(name: str, args: dict, root: Path, approve: Approve, check: Check) -> dict:
    raw = args.get("path", ".")
    if not raw or any(ord(c) < 32 for c in raw) or redact(raw) != raw:
        raise ValueError("有効な相対パスを指定してください。")
    location = f"ルート  {root}\n対象  {display(raw)}\n{_RULES}"
    if name == "search_files":
        location += f"\n検索語  {display(redact(args['query']))}"
    if name == "read_file":
        start, lines = args.get("start", 1), args.get("lines", 200)
        if start < 1 or not 1 <= lines <= 500:
            raise ValueError("開始行は 1 以上、行数は 1～500 を指定してください。")
        location += f"\n表示範囲  {start}～{start + lines - 1} 行目"
    require(approve, check, "read", f"ローカル参照（{name}）\n{location}")
    path = _path(root, raw, create=name == "edit_file")
    if name == "edit_file":
        return _edit(root, path, args["content"], approve, check)
    if name == "read_file":
        rows = redact(_decode(_read(path)[0])).splitlines()
        relevant = rows[start - 1 : start - 1 + lines]
        body = "\n".join(f"{n}: {line}" for n, line in enumerate(relevant, start))
        if len(rows) > start - 1 + lines:
            body += "\n…（以下省略）"
        return {"text": _clip(f"{path.relative_to(root).as_posix()} （全 {len(rows)} 行）\n{body}")}
    return {"text": _walk(root, path, args.get("query"), check)}


def _drain(pipe, out: list[str], name: str) -> None:
    """Bound memory even if the child continuously fills both pipes."""
    buf = bytearray()
    omitted = False
    with pipe:
        while chunk := pipe.read1(32768):
            buf.extend(chunk)
            if len(buf) > 65536:
                del buf[16384:-49152]
                omitted = True
    if omitted:
        # Drop the partial line after the gap; it may be missing a secret key label.
        newline = buf.find(b"\n", 16384)
        buf[16384 : newline + 1 if newline != -1 else None] = "\n…（中間出力を省略）\n".encode()
    text = redact(buf.decode("utf-8", errors="replace"))
    if len(text) > _MAX_TEXT:
        text = text[:4000] + "\n…（中間出力を省略）\n" + text[-12000:]
    if text.strip():
        out.append(f"{name}\n{text.rstrip()}")


def _command(argv: list[str], root: Path, approve: Approve, check: Check, event: Event) -> dict:
    validate_argv(argv)
    require(
        approve,
        check,
        "command",
        f"コマンド実行（最長 {_COMMAND_TIMEOUT} 秒）\n{command_details(argv, root)}",
    )
    event("command", "running", f"{root}  {display(argv)}")
    check()
    with process(argv, root) as child:
        deadline = time.monotonic() + _COMMAND_TIMEOUT
        streams = []
        for pipe, title in ((child.stderr, "標準エラー"), (child.stdout, "標準出力")):
            parts = []
            thread = threading.Thread(target=_drain, args=(pipe, parts, title), daemon=True)
            thread.start()
            streams.append((thread, parts))
        while child.poll() is None:
            check()
            if time.monotonic() >= deadline:
                event("command", "failed", "実行時間の上限に達しました。")
                raise TimeoutError("コマンドが時間切れになりました。")
            time.sleep(0.05)
        output = [f"終了コード {child.returncode}"]
        for thread, parts in streams:
            thread.join(timeout=0.5)
            output.extend(parts if not thread.is_alive() else ["…（出力の取得を中断）"])
    event("command", "success" if child.returncode == 0 else "failed", output[0])
    return {"text": "\n".join(output), "exit_code": child.returncode}


def execute(
    name: str,
    args: dict,
    *,
    project: str | None,
    folders=None,
    report_dir=None,
    servers: dict,
    approve: Approve,
    check: Check,
    event: Event,
) -> dict:
    check()
    # Never re-read mutable arguments or registration data after showing a prompt.
    raw_args, raw_servers, prompt = args, servers, approve
    args, servers = copy.deepcopy((args, servers))

    def approve(kind: str, detail: str) -> bool:
        answer = prompt(kind, detail)
        if raw_args != args or raw_servers != servers:
            raise ValueError("確認中に引数または接続設定が変更されました。もう一度確認してください。")
        return answer

    if not isinstance(args, dict):
        raise TypeError("ツール引数はオブジェクトで指定してください。")
    if name not in _BUILTINS:
        return mcp_client.call(name, args, servers, approve, check, event)
    workspace = args.get("workspace", 1)
    if name in WORKSPACE_TOOLS:
        roots = [project, *(folders or [])]
        if type(workspace) is not int or not 1 <= workspace <= len(roots) or not project:
            raise ValueError("プロジェクトを選択してください。作業フォルダ番号が無効です。")
        project = roots[workspace - 1]
    fields = _BUILTINS[name]["inputSchema"]["json"]
    types = {"string": str, "integer": int, "array": list}
    if not set(fields["required"]) <= args.keys() or any(
        k not in fields["properties"] or type(v) is not types[fields["properties"][k]["type"]]
        for k, v in args.items()
        if not (k == "workspace" and name in WORKSPACE_TOOLS)
    ):
        raise ValueError(f"{name} の引数または型が正しくありません。")
    if name == "web_search":
        return webtools.search(args["query"], approve, check)
    if name == "fetch_page":
        return webtools.fetch(args["url"], approve, check)
    if name == "save_report":
        raw = args["path"]
        if not report_dir or not project:
            raise ValueError("調査レポートの保存先が未指定です。")
        if "/" in raw or "\\" in raw or Path(raw).suffix.lower() not in {".md", ".txt"}:
            raise ValueError("保存先直下の .md または .txt ファイル名を指定してください。")
        root = _root(report_dir)
        path = _path(root, raw, create=True)
        existing = path.exists()
        if existing:
            require(approve, check, "read", f"既存レポートの差分を確認します。\n{root}\n{display(raw)}")
        result = _edit(root, path, args["content"], approve, check, new_only=not existing)
        event("file", "success", f"save_report  {display(str(path))}")
        return result
    root = _root(project)
    if name == "command":
        return _command(args["argv"], root, approve, check, event)
    result = _local(name, args, root, approve, check)
    detail = f"{name}  [{workspace}] {display(args.get('path', '.'))}"
    if name == "read_file":
        detail += f"  開始行 {args.get('start', 1)}、最大 {args.get('lines', 200)} 行"
    event("file", "success", detail)
    return result
