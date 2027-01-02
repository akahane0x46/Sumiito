"""Commands used by both UIs. No browser, GUI or network initialization on import."""

from __future__ import annotations

import json
import os
import re
import sys
import threading
from pathlib import Path

from . import __version__, agents, aws_auth, bedrock, bundled, connections, tools
from .runtime import Run, endpoint
from .store import (
    HOST,
    Store,
    configure,
    current,
    dump,
    journal_dir,
    many,
    messages,
    now,
    one,
    settings,
)


def folder(value):
    if not value:
        return None
    path = Path(value).expanduser().resolve(strict=True)
    if not path.is_dir():
        raise ValueError("フォルダを選択してください。")
    return str(path)


def load_definition(path):
    with Path(path).open("rb") as stream:
        data = stream.read(512001)
    if len(data) > 512000:
        raise ValueError("定義ファイルが大きすぎます。")
    definition = json.loads(data.decode("utf-8-sig"))
    agents.validate(definition)
    return definition


def export_definition(definition, path):
    agents.validate(definition)
    if Path(path).suffix.lower() != ".json":
        raise ValueError("出力先には .json ファイルを指定してください。")
    with Path(path).open("x", encoding="utf-8") as stream:
        json.dump(definition, stream, indent=2, ensure_ascii=False)
        stream.write("\n")


def bundled_servers():
    args = [] if getattr(sys, "frozen", False) else ["-m", "sumiito"]
    return {
        f"local_{name}": dict(
            command=sys.executable,
            args=args + ["mcp-serve", name],
            enabled=True,
            tools=bundled.catalog(name),
        )
        for name in ("research", "coding")
    }


class App:
    def __init__(self, ui="CLI", store=None):
        self.store = store or Store()
        self.ui, self.launched = ui, now()
        self.tid = self.sid = self.run = None
        self.lock = threading.RLock()
        self.aws = connections.Connections(self)
        with self.store.connect() as db:
            if not one(db, "SELECT key FROM settings WHERE key='servers'"):
                configure(db, servers=bundled_servers())

    def definitions(self, db):
        return agents.builtins() | {
            key: json.loads(value) for key, value in db.execute("SELECT * FROM agents")
        }

    def start(self, tid=None, project=None):
        if self.run and not self.run.finished.is_set():
            raise ValueError("実行を停止してからスレッドを切り替えてください。")
        project = folder(project)
        definition = agents.builtins()["coding" if project else "research"]
        new = self.store.enter(self.ui, self.launched, tid, project, definition)
        if self.sid:
            self.store.leave(self.sid)
        self.tid, self.sid = new
        self.run = None

    def close(self):
        if self.run and not self.run.finished.is_set():
            self.run.stop()
            self.run.finished.wait(3)
        if self.sid:
            self.store.leave(self.sid)
        self.tid = self.sid = None

    def state(self):
        with self.store.connect(False) as db:
            threads = many(db, "SELECT * FROM threads ORDER BY updated DESC,rowid DESC")
            for t in threads:
                t.update(
                    web=bool(t["web"]), tools=json.loads(t["tools"]), folders=json.loads(t["folders"])
                )
            if self.tid and not any(t["id"] == self.tid for t in threads):
                self.tid = self.sid = None
            tid = self.tid
            thread = current(db, tid) if tid else None
            config = connections.effective(db, thread)
            logs = many(db, "SELECT * FROM sessions WHERE thread=? ORDER BY opened,rowid", tid)
            last = one(
                db,
                """SELECT s.* FROM sessions s JOIN runs r ON s.id=r.session
                          WHERE s.thread=? AND s.id<>? ORDER BY r.started DESC,r.rowid DESC LIMIT 1""",
                tid,
                self.sid,
            )
            active = one(db, "SELECT * FROM runs WHERE thread=? AND ended IS NULL", tid)
            approval = (
                self.run.approval if self.run and active and active["id"] == self.run.rid else None
            )
            status = "承認待ち" if approval else "実行中" if active else "待機中"
            return dict(
                host=HOST,
                version=__version__,
                threads=threads,
                connections=connections.names(db),
                held=one(
                    db,
                    "SELECT id,prompt FROM runs WHERE thread=? AND held=1 AND id=(SELECT id FROM runs WHERE thread=? ORDER BY rowid DESC LIMIT 1)",
                    tid,
                    tid,
                ),
                thread=thread,
                session=self.sid,
                logs=logs,
                last=last,
                messages=messages(db, tid),
                events=many(db, "SELECT * FROM events WHERE thread=? ORDER BY id", tid),
                agents=list(self.definitions(db).values()),
                settings=config,
                tools=tools.specs(
                    thread and thread["project"], config["servers"], thread and thread["folders"]
                ),
                approval=approval,
                busy=bool(active),
                status=status,
                searchReady=bool(os.getenv("BRAVE_SEARCH_API_KEY")),
                logDir=str(journal_dir(config, thread or {"project": None})),
            )

    def update(self, db, args):
        thread = current(db, self.tid)
        if one(db, "SELECT id FROM runs WHERE thread=? AND ended IS NULL", self.tid):
            raise ValueError("実行中は設定を切り替えられません。")
        config = connections.effective(db, thread)
        if args.get("project") and not thread["project"] and thread["agent"] == "research":
            args.setdefault("agent", "coding")
        if "agent" in args:
            definition = self.definitions(db).get(args["agent"])
            if not definition:
                raise ValueError("エージェントがありません。")
            thread.update(
                agent=args["agent"], tools=definition["tools"], web="web_search" in definition["tools"]
            )
        if "project" in args:
            value = folder(args["project"])
            if value != thread["project"]:
                thread.update(project=value, folders=[], report_dir=None)
        if "folders" in args:
            items = args["folders"]
            if not isinstance(items, list) or len(items) > 15:
                raise ValueError("追加フォルダは 15 件まで指定できます。")
            paths = [folder(item) for item in items]
            roots = [thread["project"], *paths]
            if items and (not all(roots) or len({Path(p) for p in roots}) != len(roots)):
                raise ValueError("プロジェクトと追加フォルダには重複しない場所を指定してください。")
            thread["folders"] = paths
        if "report_dir" in args:
            thread["report_dir"] = folder(args["report_dir"])
            if thread["report_dir"] and not thread["project"]:
                raise ValueError("先にプロジェクトを選択してください。")
        if "web" in args:
            thread["web"] = args["web"] is True
            if thread["web"] and "tools" not in args:
                thread["tools"] = list(dict.fromkeys(thread["tools"] + ["web_search", "fetch_page"]))
        if "tools" in args:
            enabled = args["tools"]
            if (
                not isinstance(enabled, list)
                or set(enabled) - tools.specs(thread["project"], config["servers"]).keys()
            ):
                raise ValueError("未登録または無効なツールがあります。")
            thread["tools"] = enabled
        if "model" in args:
            model = args["model"]
            if model != "auto" and model not in {m["id"] for m in config["models"]}:
                raise ValueError("先にモデル一覧を更新し、その中から選んでください。")
            if model != "auto":
                bedrock.select(config, model, "", False, 0)
                thread["first_model"] = thread["first_model"] or model
            thread.update(model=model, endpoint=None if model == "auto" else endpoint(config))
        if "title" in args:
            thread["title"] = tools.redact(args["title"].strip())[:100] or thread["title"]
        db.execute(
            """UPDATE threads SET title=:title,project=:project,agent=:agent,model=:model,web=:web,
                      tools=:tools,first_model=:first_model,folders=:folders,report_dir=:report_dir,endpoint=:endpoint,updated=:updated WHERE id=:id""",
            thread
            | {"tools": dump(thread["tools"]), "folders": dump(thread["folders"]), "updated": now()},
        )

    def change_settings(self, db, args):
        config = connections.effective(db, current(db, self.tid) if self.tid else None)
        ranges = {
            "transparency": (0, 100),
            "widget_size": (28, 84),
            "chat_width": (320, 760),
            "chat_height": (360, 900),
        }
        if set(args) - {"profile", "region", "log_dir", "topmost", "allowed", "cross", *ranges}:
            raise ValueError("未対応の設定です。")
        for name, (low, high) in ranges.items():
            if name in args and (type(args[name]) is not int or not low <= args[name] <= high):
                raise ValueError(f"{name} は {low}〜{high} の整数で指定してください。")
        if "region" in args and not re.fullmatch(r"[a-z0-9-]{2,48}", args["region"]):
            raise ValueError("リージョンを確認してください。")
        if "profile" in args and not re.fullmatch(r"[\w. @+=,-]{0,128}", args["profile"]):
            raise ValueError("AWS プロファイル名を確認してください。")
        if "log_dir" in args:
            args["log_dir"] = folder(args["log_dir"]) or ""
        if "allowed" in args and (
            not isinstance(args["allowed"], list)
            or set(args["allowed"]) - {m["id"] for m in config["models"]}
        ):
            raise ValueError("一覧にないモデルが含まれています。")
        for key in ("topmost", "cross"):
            if key in args and type(args[key]) is not bool:
                raise ValueError("オン・オフの値が不正です。")
        if endpoint(config) != endpoint(config | args):
            args.update(models=[], allowed=[], cross=False)
        connections.write_config(db, config, args)

    def dispatch(self, action, args=None):
        args = dict(args or {})
        if action == "legacy":
            with self.store.connect() as db:
                thread = connections.idle(db, self.tid)
                connections.bind(db, thread, aws_auth.DEFAULT)
                self.change_settings(db, {"region": args["region"], "profile": args.get("profile", "")})
            return
        if action.startswith("aws_"):
            return self.aws.handle(action, args)
        if action in {"auth", "models"}:
            tid = self.tid
            with self.store.connect(False) as db:
                thread = current(db, tid) if tid else None
                config = connections.effective(db, thread)
            if action == "auth":
                if config["connection"] != aws_auth.DEFAULT:
                    return self.aws.handle("aws_status", {})
                return bedrock.auth_status(config)
            if thread and thread["pending"]:
                raise ValueError("切替保留中です。接続先を再選択してください。")
            spec = connections.route(config)
            if config.get("spec"):
                verified = self.aws.auth.resolve(spec)
                if config["registered_identity"] != verified.signature():
                    raise ValueError("認証主体が変更されました。AWS 接続で再確認してください。")
                config["_signing"] = lambda: verified.session
            entries = bedrock.discover(config)
            with self.store.connect() as db:
                live = connections.effective(db, current(db, tid) if tid else None)
                if (
                    tid != self.tid
                    or endpoint(live) != endpoint(config)
                    or live.get("revision") != config.get("revision")
                ):
                    raise ValueError("接続設定が変わりました。再取得してください。")
                connections.write_config(
                    db,
                    live,
                    dict(
                        models=entries, allowed=[m["id"] for m in entries if m["id"] in live["allowed"]]
                    ),
                )
            return
        with self.lock:
            if action == "state":
                return self.state()
            if action == "new":
                return self.start(project=args.get("project"))
            if action == "open":
                return self.start(tid=args["id"])
            if action in {"send", "probe", "discover"}:
                prompt = {
                    "probe": "Brave Search の接続確認",
                    "discover": f"MCP 接続確認　{args.get('id', '')}",
                }
                self.run = Run(self, prompt.get(action, args.get("text", "")), action, args.get("id"))
                self.run.worker.start()
                return
            if action == "approve":
                if not self.run or self.run.tid != self.tid:
                    raise ValueError("有効な承認待ちはありません。")
                return self.run.answer(args["id"], args.get("allow"))
            if action in {"stop", "delete", "revoke"}:
                if action == "delete" and args.get("id") != self.tid:
                    raise ValueError("削除対象のスレッドを開いてください。")
                with self.store.connect() as db:
                    current(db, self.tid)
                    db.execute(
                        "UPDATE runs SET cancelled=1 WHERE thread=? AND ended IS NULL", (self.tid,)
                    )
                    if action == "revoke":
                        db.execute(
                            """UPDATE threads SET context_after=COALESCE(
                                       (SELECT MAX(id) FROM messages WHERE thread=?),0) WHERE id=?""",
                            (self.tid, self.tid),
                        )
                if self.run:
                    self.run.stop()
                if action == "delete":
                    self.store.delete(self.tid)
                    self.tid = self.sid = None
                return
            if action in {"validate", "dry", "save_agent", "import_agent"}:
                definition = args["definition"]
                agents.validate(definition)
                if action == "dry":
                    trace = []

                    def forbidden(*_):
                        raise RuntimeError("模擬実行で実処理は使えません。")

                    result = agents.run(
                        definition,
                        args.get("text", ""),
                        llm=forbidden,
                        invoke=forbidden,
                        approve=forbidden,
                        check=lambda: None,
                        dry=True,
                        event=lambda k, s, d: trace.append(d) if s == "success" else None,
                    )
                    return " → ".join(trace) + "\n" + result
                with self.store.connect() as db:
                    missing = (
                        set(definition["tools"]) - tools.specs(None, settings(db)["servers"]).keys()
                    )
                    if action == "validate":
                        return (
                            ("未割り当て　" + ", ".join(sorted(missing)))
                            if missing
                            else "定義は有効です。"
                        )
                    if missing and action == "save_agent":
                        raise ValueError("未登録のツール　" + ", ".join(sorted(missing)))
                    if definition["id"] in agents.builtins():
                        raise ValueError("標準の定義は複製してから編集してください。")
                    if action == "import_agent" and definition["id"] in self.definitions(db):
                        raise ValueError("同じ ID が既にあります。別の ID を使用してください。")
                    db.execute(
                        "INSERT OR REPLACE INTO agents VALUES(?,?)", (definition["id"], dump(definition))
                    )
                return
            with self.store.connect() as db:
                if action == "update":
                    return self.update(db, args)
                if action == "settings":
                    return self.change_settings(db, args)
                if action == "remove_agent":
                    key = args["id"]
                    if key in agents.builtins() or one(db, "SELECT id FROM threads WHERE agent=?", key):
                        raise ValueError("標準または使用中の定義は削除できません。")
                    db.execute("DELETE FROM agents WHERE id=?", (key,))
                    return
                if action in {"server", "remove_server"}:
                    servers = settings(db)["servers"]
                    key = args["id"]
                    if action == "remove_server":
                        servers.pop(key, None)
                    else:
                        server = {k: args[k] for k in ("command", "args", "enabled")}
                        previous = servers.get(key, {})
                        same = all(previous.get(k) == server[k] for k in ("command", "args"))
                        server["tools"] = previous["tools"] if same else []
                        tools.validate_server(key, server)
                        servers[key] = server
                    configure(db, servers=servers)
                    return
            raise ValueError("未対応の操作です。")
