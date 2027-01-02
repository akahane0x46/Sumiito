"""Private SQLite history shared by independent GUI and CLI processes."""

from __future__ import annotations

import json
import os
import platform
import socket
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import psutil

from . import __version__

HOST = socket.gethostname()
DEFAULTS = dict(
    profile="",
    region="ap-northeast-1",
    allowed=[],
    cross=False,
    models=[],
    servers={},
    log_dir="",
    topmost=True,
    position=None,
    widget_size=42,
    chat_width=360,
    chat_height=460,
    transparency=12,
)
SCHEMA = """
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE agents (id TEXT PRIMARY KEY, definition TEXT NOT NULL);
CREATE TABLE threads (
 id TEXT PRIMARY KEY, title TEXT NOT NULL, project TEXT, agent TEXT NOT NULL,
 model TEXT NOT NULL, web INTEGER NOT NULL, tools TEXT NOT NULL,
 updated TEXT NOT NULL, context_after INTEGER NOT NULL DEFAULT 0, endpoint TEXT
);
CREATE TABLE sessions (
 id TEXT PRIMARY KEY, thread TEXT NOT NULL REFERENCES threads ON DELETE CASCADE,
 ui TEXT NOT NULL, host TEXT NOT NULL, version TEXT NOT NULL, launched TEXT NOT NULL,
 opened TEXT NOT NULL, closed TEXT, project TEXT, agent TEXT, model TEXT,
 status TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '', pid INTEGER, birth REAL
);
CREATE INDEX session_thread ON sessions(thread,opened);
CREATE TABLE runs (
 id TEXT PRIMARY KEY, thread TEXT NOT NULL REFERENCES threads ON DELETE CASCADE,
 session TEXT NOT NULL REFERENCES sessions ON DELETE CASCADE, prompt TEXT NOT NULL,
 agent TEXT, version TEXT, model TEXT, status TEXT NOT NULL, started TEXT, ended TEXT,
 cancelled INTEGER NOT NULL DEFAULT 0, sensitive INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX one_active ON runs(thread) WHERE ended IS NULL;
CREATE TABLE messages (
 id INTEGER PRIMARY KEY AUTOINCREMENT, thread TEXT NOT NULL REFERENCES threads ON DELETE CASCADE,
 run TEXT NOT NULL REFERENCES runs ON DELETE CASCADE, role TEXT, text TEXT, at TEXT, meta TEXT
);
CREATE INDEX message_thread ON messages(thread,id);
CREATE TABLE events (
 id INTEGER PRIMARY KEY AUTOINCREMENT, thread TEXT NOT NULL REFERENCES threads ON DELETE CASCADE,
 session TEXT NOT NULL REFERENCES sessions ON DELETE CASCADE,
 run TEXT NOT NULL REFERENCES runs ON DELETE CASCADE, kind TEXT, status TEXT, detail TEXT, at TEXT
);
CREATE INDEX event_thread ON events(thread,id);
CREATE TABLE journals (
 thread TEXT NOT NULL REFERENCES threads ON DELETE CASCADE, folder TEXT, PRIMARY KEY(thread,folder)
);
PRAGMA user_version=1;
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def uid():
    return uuid.uuid4().hex


def dump(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def data_dir():
    if os.getenv("SUMIITO_HOME"):
        return Path(os.environ["SUMIITO_HOME"]).expanduser().resolve()
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "Sumiito"
    if platform.system() == "Darwin":
        return Path.home() / "Library/Application Support/Sumiito"
    return Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local/share")) / "sumiito"


def one(db, sql, *args):
    row = db.execute(sql, args).fetchone()
    return dict(row) if row else None


def many(db, sql, *args):
    return [dict(row) for row in db.execute(sql, args)]


def current(db, tid):
    row = one(
        db,
        """SELECT *, (SELECT COUNT(*) FROM messages WHERE thread=t.id) messages_count,
                     (SELECT COUNT(*) FROM sessions WHERE thread=t.id) logs_count
                     FROM threads t WHERE id=?""",
        tid,
    )
    if not row:
        raise ValueError("スレッドがありません。削除された可能性があります。")
    row["web"] = bool(row["web"])
    row["tools"] = json.loads(row["tools"])
    row["folders"] = json.loads(row["folders"])
    return row


def settings(db):
    return DEFAULTS | {k: json.loads(v) for k, v in db.execute("SELECT key,value FROM settings")}


def configure(db, **values):
    db.executemany(
        "INSERT OR REPLACE INTO settings VALUES (?,?)", [(k, dump(v)) for k, v in values.items()]
    )


def messages(db, tid):
    rows = many(
        db,
        """SELECT m.*,r.sensitive,r.held FROM messages m JOIN runs r ON m.run=r.id
                       WHERE m.thread=? ORDER BY m.id""",
        tid,
    )
    for row in rows:
        row.update(json.loads(row.pop("meta")))
    return rows


def message(db, tid, rid, role, text, **meta):
    db.execute(
        "INSERT INTO messages(thread,run,role,text,at,meta) VALUES(?,?,?,?,?,?)",
        (tid, rid, role, text, now(), dump(meta)),
    )


def journal_dir(config, thread):
    if config["log_dir"]:
        return Path(config["log_dir"]) / ".sumiito"
    return Path(thread["project"] or Path.cwd()) / ".sumiito"


def journal(db, tid, sid, rid, kind, status, at):
    # Project logs deliberately carry no prompts, paths, arguments or tool output.
    folder = journal_dir(settings(db), current(db, tid))
    if folder.resolve() != folder.absolute():
        raise ValueError("ログの保存先にリンクは使用できません。")
    folder.mkdir(mode=0o700, exist_ok=True)
    ignore = folder / ".gitignore"
    if not ignore.exists():
        try:
            with ignore.open("x", encoding="utf-8") as file:
                file.write("*\n")
        except FileExistsError:
            pass
    path = folder / f"{tid}.jsonl"
    if path.is_symlink() or (path.exists() and (path.stat().st_nlink != 1 or not path.is_file())):
        raise ValueError("実行ログの保存先が安全ではありません。")
    db.execute("INSERT OR IGNORE INTO journals VALUES(?,?)", (tid, str(folder)))
    record = dict(at=at, session=sid, run=rid, kind=kind, status=status)
    with path.open("a", encoding="utf-8") as file:
        file.write(dump(record) + "\n")


def log(db, tid, sid, rid, kind, status, detail):
    at = now()
    db.execute(
        "INSERT INTO events(thread,session,run,kind,status,detail,at) VALUES(?,?,?,?,?,?,?)",
        (tid, sid, rid, kind, status, detail, at),
    )
    if kind == "run":
        try:
            journal(db, tid, sid, rid, kind, status, at)
        except (OSError, ValueError) as exc:
            log(db, tid, sid, rid, "journal", "failed", f"実行記録の保存先を確認してください。{exc}")


def finish(db, tid, sid, rid, status, summary):
    db.execute("UPDATE runs SET status=?,ended=? WHERE id=? AND thread=?", (status, now(), rid, tid))
    db.execute("UPDATE sessions SET summary=? WHERE id=? AND thread=?", (summary, sid, tid))
    db.execute("UPDATE threads SET updated=? WHERE id=?", (now(), tid))
    log(db, tid, sid, rid, "run", status, summary)


def mark_unknown(db, sid):
    db.execute("UPDATE sessions SET closed=?,status='unknown' WHERE id=?", (now(), sid))
    for run in many(db, "SELECT * FROM runs WHERE session=? AND ended IS NULL", sid):
        note = "前回の処理は結果不明です。実行先を確認してください。自動再実行はしません。"
        message(db, run["thread"], run["id"], "system", note)
        finish(db, run["thread"], sid, run["id"], "unknown", run["prompt"][:180] + "\n" + note)


def recover(db, tid):
    """A PID by itself can be reused. Compare process creation time as well."""
    for session in many(db, "SELECT * FROM sessions WHERE thread=? AND closed IS NULL", tid):
        try:
            if abs(psutil.Process(session["pid"]).create_time() - session["birth"]) < 0.01:
                continue
        except psutil.AccessDenied:
            continue
        except psutil.NoSuchProcess:
            pass
        mark_unknown(db, session["id"])


class Store:
    def __init__(self, directory=None):
        root = Path(directory) if directory else data_dir()
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = root / "history.sqlite3"
        if self.path.is_symlink():
            raise ValueError("DB の保存先にリンクは使用できません。")
        with self.connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                # Keep first launch atomic even if two UIs start simultaneously.
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        db.execute(statement)
            if version in (0, 1):
                db.execute("ALTER TABLE threads ADD COLUMN folders TEXT NOT NULL DEFAULT '[]'")
                db.execute("ALTER TABLE threads ADD COLUMN report_dir TEXT")
                if version == 1:
                    for tid, raw in db.execute("SELECT id,tools FROM threads WHERE agent='coding'"):
                        enabled = json.loads(raw)
                        if "save_report" not in enabled:
                            db.execute(
                                "UPDATE threads SET tools=? WHERE id=?",
                                (dump(enabled + ["save_report"]), tid),
                            )
                db.execute("PRAGMA user_version=2")
            if version in (0, 1, 2):
                db.execute(
                    "CREATE TABLE connections(name TEXT PRIMARY KEY, spec TEXT NOT NULL, identity TEXT NOT NULL, catalog TEXT NOT NULL, revision TEXT NOT NULL)"
                )
                db.execute(
                    "ALTER TABLE threads ADD COLUMN connection TEXT NOT NULL DEFAULT '__legacy__'"
                )
                db.execute("ALTER TABLE threads ADD COLUMN destination TEXT")
                db.execute("ALTER TABLE threads ADD COLUMN pending TEXT")
                db.execute("ALTER TABLE threads ADD COLUMN first_model TEXT")
                db.execute(
                    "ALTER TABLE sessions ADD COLUMN connection TEXT NOT NULL DEFAULT '__legacy__'"
                )
                db.execute("ALTER TABLE runs ADD COLUMN held INTEGER NOT NULL DEFAULT 0")
                db.execute("""UPDATE threads SET first_model=COALESCE(
                    (SELECT model FROM runs WHERE thread=threads.id AND model IS NOT NULL ORDER BY started,rowid LIMIT 1),
                    NULLIF(model,'auto'))""")
                db.execute("PRAGMA user_version=3")
            elif version != 3:
                raise RuntimeError("このバージョンでは保存データを開けません。")
        if os.name != "nt":
            self.path.chmod(0o600)

    @contextmanager
    def connect(self, write=True):
        db = sqlite3.connect(self.path, timeout=6, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        finally:
            db.close()

    def enter(self, ui, launched, tid=None, project=None, definition=None):
        with self.connect() as db:
            if tid is None:
                from .aws_auth import DEFAULT, default_name

                tid = uid()
                default = default_name(self.path.parent)
                if default == DEFAULT:
                    default = settings(db).get("default_connection", DEFAULT)
                db.execute(
                    """INSERT INTO threads(id,title,project,agent,model,web,tools,updated,connection)
                              VALUES(?,?,?,?,?,?,?,?,?)""",
                    (
                        tid,
                        "新しいスレッド",
                        project,
                        definition["id"],
                        "auto",
                        "web_search" in definition["tools"],
                        dump(definition["tools"]),
                        now(),
                        default,
                    ),
                )
            thread = current(db, tid)
            recover(db, tid)
            sid = uid()
            db.execute(
                """INSERT INTO sessions(id,thread,ui,host,version,launched,opened,
                       project,agent,model,status,pid,birth,connection) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    sid,
                    tid,
                    ui,
                    HOST,
                    __version__,
                    launched,
                    now(),
                    thread["project"],
                    thread["agent"],
                    thread["model"],
                    "open",
                    os.getpid(),
                    psutil.Process().create_time(),
                    thread["connection"],
                ),
            )
            return tid, sid

    def leave(self, sid):
        with self.connect() as db:
            if one(db, "SELECT id FROM runs WHERE session=? AND ended IS NULL", sid):
                mark_unknown(db, sid)
                return
            db.execute(
                "UPDATE sessions SET status='closed',closed=? WHERE id=? AND closed IS NULL",
                (now(), sid),
            )

    def delete(self, tid):
        with self.connect() as db:
            current(db, tid)
            for (folder,) in db.execute("SELECT folder FROM journals WHERE thread=?", (tid,)):
                root = Path(folder)
                if root.resolve() != root.absolute():
                    raise ValueError("ログ保存先が変更されています。リンクを確認してください。")
                (root / f"{tid}.jsonl").unlink(missing_ok=True)
            db.execute("DELETE FROM threads WHERE id=?", (tid,))
