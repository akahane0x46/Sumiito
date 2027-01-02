"""Plain UTF-8 line interface, also suitable for an SSH session."""

from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import threading

from . import __version__

HELP = """
/threads   /new [フォルダ]   /open ID   /delete ID   /history   /logs [last|起動ID]
/project フォルダ|-   /folders   /add フォルダ   /remove 番号   /report 保存先|-
/agents   /agent ID   /run ID [入力]   /stop   /revoke
/aws setup　/aws advanced　/aws help　/aws list　/aws status　/aws use 接続名　/aws login　/retry
/aws リージョン [プロファイル]   /auth   /models [refresh]   /allow ID ...   /model ID|auto
/cross on|off   /web on|off|test   /tools   /tool 名前 on|off   /logdir フォルダ|-
/mcp   /mcp set ID ["プログラム","引数"]   /mcp on|off|discover|delete ID
/validate JSONファイル   /import JSONファイル   /export ID 新規ファイル.json   /dry ID [入力]
/help   /quit        実行中は Ctrl+C でも停止できます。
操作や送信の許可はその都度 yes と入力します。空の入力は拒否です。
"""


def resolve(rows, prefix):
    matches = [row for row in rows if prefix and row["id"].startswith(prefix)]
    if len(matches) != 1:
        raise ValueError("一致する ID がないか、複数あります。")
    return matches[0]


def lines(state):
    for m in state["messages"]:
        print(f"{m['at']}  {m['role']}\n{m['text']}")
        if m.get("model"):
            print(f"  {m['model']}　{m.get('reason', '')}　使用量 {m.get('usage') or '未取得'}")
        for source in m.get("sources", []):
            print(f"  {source['title']}　{source['url']}　{source['at']}")


def show_logs(state, target):
    if not target:
        for row in state["logs"]:
            print(row["id"], row["opened"], row["ui"], row["status"], row["summary"][:80])
        return
    session = state["last"] if target == "last" else resolve(state["logs"], target)
    if not session:
        print("前回の作業はありません。")
        return
    print(
        session["id"],
        session["opened"],
        session["ui"],
        session["host"],
        session["project"] or "フォルダ未指定",
        session["agent"],
        session["model"],
        session.get("connection", ""),
    )
    print(session["summary"] or "閲覧のみ")
    for ev in state["events"]:
        if ev["session"] == session["id"] and ev["kind"] != "run":
            print(ev["at"], ev["kind"], ev["status"], ev["detail"])


def banner(state):
    t = state["thread"]
    if not t:
        print("スレッド未選択。/new または /open ID を使ってください。")
        return
    print(f"\n{t['title']}  {t['id']}\n実行先 {state['host']}　作業場所 {t['project'] or '未指定'}")
    for number, path in enumerate(t["folders"], 2):
        print(f"追加フォルダ {number}　{path}")
    if t["report_dir"]:
        print("調査レポートの保存先", t["report_dir"])
    print("AWS 接続", t["connection"], "初回モデル", t["first_model"] or "未選択")
    if t["pending"]:
        print("切替保留中。/aws use で接続を再選択してください。")
    print(f"エージェント {t['agent']}　モデル {t['model']}　過去の操作許可なし")
    if state["busy"]:
        print("ほかの画面で実行中です。閲覧または /stop が可能です。")
    if not state["settings"]["models"]:
        print("初回は /aws setup → 接続先を確認して yes。ロール切替は /aws setup --role ロールARN。SSO は /aws advanced")
    if t["web"] and not state["searchReady"]:
        print("Web 未検索。Brave Search は BRAVE_SEARCH_API_KEY を設定してから /web test で確認。")
    print(f"実行記録 {state['logDir']}")
    lines(state)
    show_logs(state, "last")


def toggle(value):
    if value not in ("on", "off"):
        raise ValueError("on または off を指定してください。")
    return value == "on"


class Terminal:
    def __init__(self, app):
        self.app = app
        self.inbox = queue.Queue()
        self.tty = sys.stdin.isatty()
        if self.tty:
            threading.Thread(target=self.reader, daemon=True).start()

    def reader(self):
        while True:
            try:
                line = input()
            except (OSError, EOFError):
                line = None
            proposal = self.app.run and self.app.run.approval
            self.inbox.put((line, proposal and proposal["id"]))
            if line is None:
                return

    def read(self, label):
        if not self.tty:
            return input(label)
        print(label, end="", flush=True)
        while True:
            try:
                line, _ = self.inbox.get(timeout=0.25)
                if line is None:
                    raise EOFError
                return line
            except queue.Empty:
                pass

    def wait(self):
        run = self.app.run
        shown = ""
        try:
            while not run.finished.wait(0.08):
                proposal = run.approval
                if proposal and shown != proposal["id"]:
                    shown = proposal["id"]
                    print(
                        f"\n【{proposal['kind']}】\n{proposal['detail']}\n今回のみ許可しますか？ [yes/拒否] ",
                        end="",
                        flush=True,
                    )
                    if not self.tty:
                        run.answer(shown, input().strip() == "yes")
                if not self.tty:
                    continue
                try:
                    line, token = self.inbox.get_nowait()
                except queue.Empty:
                    continue
                if line is None:
                    raise EOFError
                if line.strip() == "/stop":
                    run.stop()
                elif proposal and token == shown and run.approval:
                    run.answer(token, line.strip() == "yes")
                else:
                    print("処理中です。停止する場合は /stop を入力してください。")
        except KeyboardInterrupt:
            run.stop()
            print("停止を要求しました。")
            run.finished.wait(3)
        except EOFError:
            run.stop()
            raise
        state = self.app.dispatch("state")
        if state["thread"]:
            lines({"messages": [m for m in state["messages"] if m["run"] == run.rid]})
        else:
            banner(state)

    def command(self, raw):
        from .app import export_definition, load_definition
        from .store import dump

        app = self.app
        action, _, arg = raw.partition(" ")
        arg = arg.strip()
        key, _, rest = arg.partition(" ")
        state = app.dispatch("state")
        t, conf = state["thread"], state["settings"]
        dispatch = app.dispatch
        if action == "/help":
            print(HELP)
        elif action == "/threads":
            for row in state["threads"]:
                print(
                    row["id"],
                    row["title"],
                    row["updated"],
                    row["agent"],
                    row["connection"],
                    "初回",
                    row["first_model"] or "未選択",
                    "現在",
                    row["model"],
                )
        elif action in {"/new", "/open"}:
            if action == "/new":
                dispatch("new", {"project": arg or None})
            else:
                dispatch("open", {"id": resolve(state["threads"], arg)["id"]})
            banner(app.state())
        elif action == "/delete":
            target = resolve(state["threads"], arg)
            if not t or target["id"] != t["id"]:
                print("削除するスレッドを /open ID で開いてください。")
                return
            if (
                self.read(
                    f"「{t['title']}」発言 {len(state['messages'])} 件、起動 {len(state['logs'])} 回を削除 [yes/拒否] "
                ).strip()
                == "yes"
            ):
                dispatch("delete", {"id": t["id"]})
                print("削除しました。/new または /open ID を使ってください。")
        elif action == "/history":
            lines(state)
        elif action == "/logs":
            show_logs(state, arg)
        elif action in {"/stop", "/revoke"}:
            dispatch(action[1:])
            print(
                "停止を要求しました。"
                if action == "/stop"
                else "これまでの文脈を次の送信から除外しました。"
            )
        elif action == "/auth":
            print(dispatch("auth"))
        elif action == "/aws":
            from . import aws_cli

            aws_cli.dispatch(self, arg, state)
        elif action == "/retry":
            if not state["held"]:
                raise ValueError("自動再試行は行いません。再開できる未送信の入力がありません。")
            print(state["held"]["prompt"])
            if self.read("未送信の依頼を再開しますか [yes/拒否] ").strip() == "yes":
                dispatch("send", {"text": state["held"]["prompt"]})
                self.wait()
        elif action == "/models":
            if arg == "refresh":
                dispatch("models")
                conf = app.state()["settings"]
            print("AWS", conf["region"], conf["profile"] or "標準認証", "自動選定候補", conf["allowed"])
            for model in conf["models"]:
                print(
                    model["id"],
                    model["name"],
                    model["provider"],
                    model["status"],
                    "会話",
                    model["chat"],
                    "ツール",
                    model["tools"],
                    model["regions"],
                )
        elif action == "/allow":
            dispatch("settings", {"allowed": arg.split()})
        elif action == "/logdir":
            dispatch("settings", {"log_dir": arg if arg != "-" else ""})
        elif action == "/cross":
            dispatch("settings", {"cross": toggle(arg)})
        elif action == "/web" and arg == "test":
            print(
                "Brave Search API にテスト検索語を送信します。サービスの利用条件・料金をご確認ください。"
            )
            dispatch("probe")
            self.wait()
        elif action in {"/folders", "/add", "/remove", "/report"}:
            if not t or not t["project"]:
                raise ValueError("/project フォルダ で主プロジェクトを指定してください。")
            folders = t["folders"]
            if action == "/add":
                dispatch("update", {"folders": [*folders, arg]})
            elif action == "/remove":
                if not arg.isdecimal() or not 2 <= int(arg) <= len(folders) + 1:
                    raise ValueError("/folders の追加フォルダ番号を指定してください。")
                folders.pop(int(arg) - 2)
                dispatch("update", {"folders": folders})
            elif action == "/report" and arg:
                dispatch("update", {"report_dir": None if arg == "-" else arg})
            current = app.state()["thread"]
            for number, path in enumerate([current["project"], *current["folders"]], 1):
                print(number, path)
            print("調査レポートの保存先", current["report_dir"] or "未指定")
        elif action in {"/model", "/agent", "/project", "/web"}:
            value = toggle(arg) if action == "/web" else None if arg == "-" else arg
            dispatch("update", {action[1:]: value})
            print(action, value)
        elif action == "/agents":
            for a in state["agents"]:
                print(a["id"], a["name"], a["version"], ", ".join(a["tools"]))
        elif action == "/tools":
            for name, spec in state["tools"].items():
                print(
                    "on " if t and name in t["tools"] else "off",
                    name,
                    spec["description"],
                    dump(spec["inputSchema"]["json"]),
                )
        elif action == "/tool":
            if not t:
                raise ValueError("スレッドを選択してください。")
            enabled = set(t["tools"])
            (enabled.add if toggle(rest) else enabled.discard)(key)
            dispatch("update", {"tools": sorted(enabled)})
        elif action == "/mcp":
            sid, _, value = rest.partition(" ")
            if not key:
                for name, server in conf["servers"].items():
                    print(name, dump(server))
            elif key == "set":
                argv = json.loads(value)
                if not isinstance(argv, list) or not argv:
                    raise ValueError("実行プログラムと引数を JSON 配列で指定してください。")
                dispatch("server", dict(id=sid, command=argv[0], args=argv[1:], enabled=True))
            elif key in {"on", "off"} and sid in conf["servers"]:
                dispatch("server", conf["servers"][sid] | {"id": sid, "enabled": toggle(key)})
            elif key == "delete":
                dispatch("remove_server", {"id": sid})
            elif key == "discover":
                dispatch("discover", {"id": sid})
                self.wait()
            else:
                print(HELP)
        elif action in {"/validate", "/import"}:
            definition = load_definition(arg)
            print(dispatch("validate", {"definition": definition}))
            if action == "/import":
                dispatch("import_agent", {"definition": definition})
                print("取り込みました。自動実行は行いません。", definition["id"])
        elif action in {"/export", "/dry", "/run"}:
            definition = resolve(state["agents"], key)
            if action == "/export":
                export_definition(definition, rest.strip())
            elif action == "/dry":
                print(dispatch("dry", {"definition": definition, "text": rest}))
            else:
                if not t or t["agent"] != definition["id"]:
                    dispatch("update", {"agent": definition["id"]})
                banner(app.state())
                dispatch("send", {"text": rest or self.read("入力 > ")})
                self.wait()
        elif action.startswith("/"):
            print("不明なコマンドです。/help で一覧を表示します。")
        else:
            dispatch("send", {"text": raw})
            self.wait()

    def loop(self):
        from .tools import redact

        print("Sumiito", __version__, "　/help で使い方を表示")
        banner(self.app.state())
        while True:
            try:
                raw = self.read("\n> ").strip()
                if raw in ("/exit", "/quit"):
                    return
                if raw:
                    self.command(raw)
            except (EOFError, KeyboardInterrupt):
                return
            except Exception as exc:
                print("エラー　" + redact(str(exc)))


def main(argv=None):
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(prog="sumiito", description="Sumiito（すみいと）")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="mode")
    for name in ("gui", "cli"):
        mode = sub.add_parser(name)
        mode.add_argument(
            "--add-folder", action="append", metavar="PATH", help="追加の作業フォルダ（複数指定可）"
        )
        mode.add_argument("--report-dir", metavar="PATH", help="調査レポートの保存先")
        group = mode.add_mutually_exclusive_group()
        group.add_argument("--project", metavar="PATH")
        group.add_argument("--resume", metavar="ID")
    auth = sub.add_parser("auth", help="AWS 認証元と自動更新対応を確認（推論なし）")
    auth.add_argument("--profile")
    auth.add_argument("--region")
    sub.add_parser("mcp-serve").add_argument("name", choices=["research", "coding"])
    args = parser.parse_args(argv)
    if args.mode == "mcp-serve":
        from .bundled import serve

        serve(args.name)
        return 0
    from .app import App
    from .tools import redact

    if not args.mode:
        display = (
            os.name == "nt"
            or sys.platform == "darwin"
            or os.getenv("DISPLAY")
            or os.getenv("WAYLAND_DISPLAY")
        )
        args.mode = "cli"
        if display and sys.stdin and sys.stdin.isatty():
            try:
                args.mode = (
                    "gui"
                    if input("Sumiito　1. GUI　2. CLI [2] > ").strip().lower() in ("1", "gui")
                    else "cli"
                )
            except (EOFError, KeyboardInterrupt):
                return 0
    app = None
    try:
        app = App(args.mode.upper())
        if args.mode == "auth":
            from .bedrock import auth_status

            config = app.state()["settings"]
            for key in ("profile", "region"):
                if getattr(args, key) is not None:
                    config[key] = getattr(args, key)
            print(auth_status(config))
            return 0
        tid = getattr(args, "resume", None)
        project = getattr(args, "project", None)
        if tid:
            tid = resolve(app.state()["threads"], tid)["id"]
        elif args.mode == "gui" and not project:
            threads = app.state()["threads"]
            tid = threads[0]["id"] if threads else None
        extras, report = getattr(args, "add_folder", None), getattr(args, "report_dir", None)
        if (extras or report) and not project:
            raise ValueError("--add-folder と --report-dir は --project と一緒に指定してください。")
        app.start(tid, project)
        if extras or report:
            app.dispatch("update", {"folders": extras or [], "report_dir": report})
        if args.mode == "gui":
            from .desktop import launch

            launch(app)
        else:
            Terminal(app).loop()
    except Exception as error:
        print("Sumiito　" + redact(str(error)), file=sys.stderr)
        return 1
    finally:
        if app:
            app.close()
    return 0
