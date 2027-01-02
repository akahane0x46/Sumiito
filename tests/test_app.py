"""Cross-UI acceptance paths. No real credentials or inference."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import threading
import time

import pytest

from sumiito import agents, bedrock
from sumiito.app import App, Store, export_definition, load_definition
from sumiito.cli import Terminal, show_logs
from sumiito.runtime import Run
from sumiito.store import configure

MODEL = {
    "id": "test.nova-lite",
    "name": "Nova Lite",
    "chat": True,
    "tools": True,
    "available": True,
    "regions": ["ap-northeast-1"],
    "context": 100000,
    "cross": False,
}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv("BRAVE_SEARCH_API_KEY", raising=False)
    monkeypatch.setattr(bedrock, "_client", lambda *_: pytest.fail("unexpected AWS access"))
    monkeypatch.chdir(tmp_path)
    app = App("GUI", Store(tmp_path / "private"))
    app.start()
    with app.store.connect() as db:
        configure(db, models=[MODEL], allowed=[MODEL["id"]])
    yield app
    app.close()


def turn(app, text, answers=()):
    app.dispatch("send", {"text": text})
    seen = []
    run = app.run
    # Shared Windows runners can stall during a SQLite commit. The event
    # returns immediately once the worker finishes.
    deadline = time.monotonic() + 30
    while not run.finished.wait(0.01):
        if time.monotonic() > deadline:
            run.stop()
            pytest.fail("run did not finish")
        proposal = run.approval
        if not proposal or any(x["id"] == proposal["id"] for x in seen):
            continue
        seen.append(proposal)
        assert len(seen) <= len(answers), proposal
        app.dispatch("approve", {"id": proposal["id"], "allow": answers[len(seen) - 1]})
    assert len(seen) == len(answers), run.output
    return run, seen


def model(monkeypatch, result="リクエスト完了"):
    calls = []

    def converse(settings, model, system, messages, specs, invoke, check, usage):
        calls.append((messages, specs))
        usage({"inputTokens": 5, "outputTokens": 6})
        if callable(result):
            return result(invoke)
        return result

    monkeypatch.setattr(bedrock, "converse", converse)
    return calls


def test_defaults_and_gui_cli_resume(app, monkeypatch):
    calls = model(monkeypatch)
    assert {a["id"] for a in app.state()["agents"]} == {"coding", "research"}
    assert set(app.state()["settings"]["servers"]) == {"local_coding", "local_research"}
    app.dispatch("update", {"model": MODEL["id"]})
    run, _ = turn(app, "旅行の相談")
    assert run.status == "success"
    assert "Web 未検索" in run.output
    assert app.state()["messages"][-1]["usage"]["inputTokens"] == 5
    cli = App("CLI", app.store)
    cli.start(app.tid)
    state = cli.state()
    assert state["thread"]["model"] == MODEL["id"]
    assert state["last"]["id"] == app.sid
    assert state["logs"][0]["ui"] == "GUI"
    assert state["logs"][1]["ui"] == "CLI"
    assert state["messages"] == app.state()["messages"]
    assert state["last"]["summary"].startswith("目的")
    cli.close()
    cli.start(app.tid)
    assert cli.state()["last"]["id"] == app.sid
    cli.dispatch("update", {"agent": "coding"})
    assert cli.state()["thread"]["model"] == MODEL["id"]
    assert not cli.state()["thread"]["web"]
    assert len(calls) == 1
    turn(cli, "日程を短く")
    assert "旅行の相談" in str(calls[-1])
    assert "web_search" not in calls[-1][1]
    assert cli.state()["events"] == app.state()["events"]
    cli.close()


def test_no_cross_thread_search_history_or_session(app, tmp_path, monkeypatch):
    calls = model(monkeypatch)
    app.start(project=tmp_path)
    a, sid = app.tid, app.sid
    turn(app, "A-only-SENTINEL")
    app.start(project=tmp_path)
    assert app.state()["thread"]["agent"] == "coding"
    assert not app.state()["last"]
    with pytest.raises(ValueError):
        show_logs(app.state(), sid)
    turn(app, "前回の作業を説明して")
    assert "SENTINEL" not in str(calls[-1])
    assert "SENTINEL" not in str(app.state()["events"])
    app.dispatch("delete", {"id": app.tid})
    app.start(a)
    assert "SENTINEL" in str(app.state()["messages"])


def test_lock_stop_and_delete_during_remote_request(app, monkeypatch, tmp_path):
    entered = threading.Event()
    release = threading.Event()

    def slow(_):
        entered.set()
        assert release.wait(5)
        return "late"

    model(monkeypatch, slow)
    tid = app.tid
    cli = App("CLI", app.store)
    cli.start(tid)
    app.dispatch("send", {"text": "private user input"})
    assert entered.wait(2)
    assert cli.state()["busy"]
    assert cli.state()["approval"] is None
    with pytest.raises(ValueError, match="進行中"):
        cli.dispatch("send", {"text": "competing"})
    with pytest.raises(ValueError):
        cli.dispatch("update", {"agent": "coding"})
    assert len(cli.state()["events"]) > 0
    file = tmp_path / ".sumiito" / f"{tid}.jsonl"
    assert "private user input" not in file.read_text(encoding="utf8")
    cli.dispatch("delete", {"id": tid})
    release.set()
    assert app.run.finished.wait(2)
    state = app.state()
    assert not state["thread"] and not state["messages"] and not state["events"] and not file.exists()
    with app.store.connect(False) as db:
        for table in ("threads", "sessions", "events", "runs", "messages", "journals"):
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    assert len(state["agents"]) == 2
    cli.close()


def test_stale_run_marked_unknown_and_not_retried(app):
    original = Run(app, "never approved")
    viewer = App("CLI", app.store)
    viewer.start(app.tid)
    assert viewer.state()["busy"]
    viewer.close()
    with app.store.connect() as db:
        db.execute("UPDATE sessions SET birth=0 WHERE id=?", (app.sid,))
    viewer.start(app.tid)
    assert not viewer.state()["busy"]
    assert "結果不明" in viewer.state()["last"]["summary"]
    assert viewer.state()["events"][-1]["status"] == "unknown"
    assert viewer.state()["events"][-1]["run"] == original.rid
    viewer.close()
    viewer.start(app.tid)
    assert len(viewer.state()["messages"]) == 2
    viewer.close()


def test_file_send_requires_approval_revoke_and_replay(app, monkeypatch, tmp_path):
    app.start(project=tmp_path)
    (tmp_path / "sample.txt").write_text("EXCERPT_ONE\n", encoding="utf8")
    sent = []

    def ask(invoke):
        result = invoke("read_file", {"path": "sample.txt"})
        sent.append(result)
        return "EXCERPT_ONE を読みました"

    model(monkeypatch, ask)
    run, requests = turn(app, "ファイルを参照", [True, False])
    assert run.status == "denied"
    assert [q["kind"] for q in requests] == ["read", "bedrock"]
    assert "EXCERPT_ONE" in requests[-1]["detail"]
    assert not sent
    assert "EXCERPT_ONE" not in str(app.state()["events"])
    with pytest.raises(ValueError):
        app.dispatch("approve", {"id": requests[0]["id"], "allow": True})
    run, _ = turn(app, "もう一度参照", [True, True])
    assert run.status == "success"
    assert sent[0]["text"].endswith("1: EXCERPT_ONE")
    calls = model(monkeypatch)
    turn(app, "他の話題")
    assert "EXCERPT_ONE" not in str(calls)
    app.dispatch("revoke")
    turn(app, "続きについて話したい")
    assert "EXCERPT_ONE" not in str(calls[-1])
    assert "他の話題" not in str(calls[-1])


def test_tool_approval_owned_by_one_screen(app, monkeypatch, tmp_path):
    app.start(project=tmp_path)
    model(monkeypatch, lambda invoke: invoke("list_files", {})["text"])
    cli = App("CLI", app.store)
    cli.start(app.tid)
    app.dispatch("send", {"text": "ファイル一覧"})
    for _ in range(200):
        if app.run.approval:
            break
        time.sleep(0.01)
    assert app.run.approval
    assert cli.state()["approval"] is None
    with pytest.raises(ValueError):
        cli.dispatch("approve", {"id": app.run.approval["id"], "allow": True})
    cli.dispatch("stop")
    assert app.run.finished.wait(2)
    assert app.run.status == "stopped"
    assert not app.run.approval
    cli.close()


def test_command_error_carry_over_without_rerun(app, monkeypatch, tmp_path):
    app.start(project=tmp_path)

    def ask(invoke):
        result = invoke(
            "command",
            {
                "argv": [
                    sys.executable,
                    "-c",
                    "import sys; print('error-xyz',file=sys.stderr);sys.exit(3)",
                ]
            },
        )
        assert result["exit_code"] == 3
        return "検証失敗"

    model(monkeypatch, ask)
    run, proposals = turn(app, "テストを実行して", [True, True, True])
    assert [p["kind"] for p in proposals] == ["command", "save_output", "bedrock"]
    assert run.status == "success"
    cli = App("CLI", app.store)
    cli.start(app.tid)
    assert "終了コード 3" in cli.state()["last"]["summary"]
    assert any("error-xyz" in e["detail"] and e["kind"] == "output" for e in cli.state()["events"])
    calls = model(monkeypatch)
    _, requests = turn(cli, "前回のエラーを説明して", [True])
    assert "error-xyz" in requests[0]["detail"]
    assert "error-xyz" in str(calls) and not calls[0][1]
    cli.close()


def test_long_history_and_fixed_region(app, monkeypatch):
    calls = model(monkeypatch)
    for i in range(10):
        turn(app, f"短文 {i}")
    assert "抜粋要約" in str(calls[-1])
    assert "抜粋要約" in app.state()["messages"][-1]["reason"]
    assert len(app.state()["messages"]) == 20
    app.dispatch("update", {"model": MODEL["id"]})
    app.dispatch("settings", {"region": "us-east-1"})
    assert not app.state()["settings"]["models"]
    run, _ = turn(app, "retry")
    assert run.status == "failed" and "固定時" in run.output
    assert len(calls) == 10


def test_definition_json_dry_and_run_without_aws(app, tmp_path):
    definition = agents.builtins()["research"]
    definition.update(id="offline", tools=[])
    definition["nodes"][1].update(type="instruction", config={"text": "OK"})
    target = tmp_path / "copy.json"
    export_definition(definition, target)
    app.dispatch("import_agent", {"definition": load_definition(target)})
    assert not app.state()["messages"]
    assert "OK" in app.dispatch("dry", {"definition": definition, "text": "check"})
    app.dispatch("update", {"agent": "offline"})
    run, _ = turn(app, "local")
    assert run.output == "local\nOK"
    with pytest.raises(ValueError):
        app.dispatch("save_agent", {"definition": agents.builtins()["research"]})
    assert "local" not in target.read_text(encoding="utf8")
    app.dispatch("delete", {"id": app.tid})
    assert any(d["id"] == "offline" for d in app.state()["agents"])


def test_settings_and_log_location(app, tmp_path, monkeypatch):
    model(monkeypatch)
    directory = tmp_path / "records"
    directory.mkdir()
    app.dispatch("settings", {"log_dir": str(directory)})
    turn(app, "record")
    assert (directory / ".sumiito" / f"{app.tid}.jsonl").exists()
    app.dispatch("settings", {"log_dir": ""})
    turn(app, "another")
    app.dispatch("delete", {"id": app.tid})
    assert not list(tmp_path.rglob("*.jsonl"))
    with pytest.raises(ValueError):
        app.dispatch("settings", {"secret_access_key": "don't store"})
    server = {"id": "test", "command": "example", "args": [], "enabled": True}
    app.dispatch("server", server)
    assert "test" in app.state()["settings"]["servers"]
    app.dispatch("remove_server", {"id": "test"})
    assert "test" not in app.state()["settings"]["servers"]


def test_cli_empty_input_denies_and_does_not_execute(app, monkeypatch, tmp_path):
    app.start(project=tmp_path)
    model(
        monkeypatch,
        lambda invoke: invoke("command", {"argv": [sys.executable, "-c", "print(2)"]})["text"],
    )
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n"))
    terminal = Terminal(app)
    terminal.command("テストして")
    assert app.run.status == "denied" and "テスト未実行" in app.run.output
    assert not any(e["kind"] == "command" for e in app.state()["events"])


def test_cli_headless_import_subprocess(tmp_path):
    env = {**os.environ, "SUMIITO_HOME": str(tmp_path), "PYTHONUTF8": "1"}
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    script = (
        "from sumiito.cli import main;import sys;assert main([])==0;assert 'webview' not in sys.modules"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        input="/agents\n/dry research test\n/quit\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr
    assert "日常調査" in result.stdout and "模擬応答" in result.stdout and "\x1b" not in result.stdout


def test_appearance_survives_app_restart_and_bounds_checked(app):
    prefs = {"transparency": 63, "widget_size": 40, "chat_width": 390, "chat_height": 540}
    app.dispatch("settings", prefs)
    another = App("GUI", Store(app.store.path.parent))
    assert all(another.state()["settings"][key] == value for key, value in prefs.items())
    for field, value in (
        ("transparency", 101),
        ("widget_size", 1),
        ("chat_width", -1),
        ("chat_height", True),
    ):
        with pytest.raises(ValueError):
            app.dispatch("settings", {field: value})
    another.close()


def test_bedrock_only_research_has_no_search_dependency(app, monkeypatch):
    calls = model(monkeypatch, "入力された二つの資料を比較しました。")
    run, _ = turn(app, "資料の共通点を調べて")
    assert run.status == "success" and "Web 未検索" in run.output
    assert not calls[0][1]


def test_no_command_output_persisted_if_storage_refused(app, monkeypatch, tmp_path):
    app.start(project=tmp_path)

    def command(invoke):
        return invoke("command", {"argv": [sys.executable, "-c", "print('PRIVATE'+'RESULT')"]})["text"]

    model(monkeypatch, command)
    run, approvals = turn(app, "テストして", [True, False, True])
    assert run.status == "success"
    assert "PRIVATERESULT" in approvals[1]["detail"]
    assert "PRIVATERESULT" not in approvals[2]["detail"]
    assert "PRIVATERESULT" not in str(app.state())


def test_code_investigation_and_report(app, tmp_path, monkeypatch):
    main, extra, output = [tmp_path / name for name in ("main", "library", "reports")]
    for folder in (main, extra, output):
        folder.mkdir()
    (extra / "core.py").write_text("answer = 42", encoding="utf-8")
    app.dispatch("update", {"project": str(main), "folders": [str(extra)], "report_dir": str(output)})
    assert app.state()["thread"]["agent"] == "coding"
    terminal = Terminal(app)
    terminal.command("/folders")
    tid = app.tid
    app.start()
    assert app.state()["thread"]["folders"] == [] and not app.state()["thread"]["report_dir"]
    app.start(tid)
    assert app.state()["thread"]["folders"] == [str(extra)]

    def investigate(invoke):
        result = invoke("read_file", {"workspace": 2, "path": "core.py"})
        assert "answer = 42" in result["text"]
        return invoke("save_report", {"path": "結果.md", "content": "# 根拠\ncore.py:1"})["text"]

    calls = model(monkeypatch, investigate)
    run, seen = turn(app, "バグを調査し保存", [True, True, False])
    assert run.status == "denied" and not (output / "結果.md").exists()
    assert [a["kind"] for a in seen] == ["read", "bedrock", "edit"]
    assert str(extra) in seen[0]["detail"] and str(output) in seen[2]["detail"]
    assert calls[0][1]["read_file"]["inputSchema"]["json"]["properties"]["workspace"]["enum"] == [1, 2]
    run, seen = turn(app, "調査結果を保存", [True] * 4)
    assert run.status == "success" and (output / "結果.md").read_text(encoding="utf-8").endswith(
        "core.py:1"
    )
    assert not (main / "結果.md").exists()
    terminal.command("/remove 2")
    terminal.command("/report -")
    assert not app.state()["thread"]["folders"] and not app.state()["thread"]["report_dir"]
    terminal.command(f"/add {extra}")
    terminal.command(f"/report {output}")
    with pytest.raises(ValueError):
        terminal.command(f"/add {main}")
    app.dispatch("update", {"project": None})
    assert not app.state()["thread"]["folders"] and not app.state()["thread"]["report_dir"]


@pytest.mark.parametrize("name", ["../bad.md", "/bad.md", "C:\\bad.md", "x.py", ".env.md", "a/b.txt"])
def test_no_escape_from_report_folder(tmp_path, name):
    from sumiito import tools

    with pytest.raises(ValueError):
        tools.execute(
            "save_report",
            {"path": name, "content": "test"},
            project=str(tmp_path),
            report_dir=str(tmp_path),
            servers={},
            approve=lambda *_: pytest.fail("unsafe path"),
            check=lambda: None,
            event=lambda *_: None,
        )


def test_migrate_existing_user_data(tmp_path):
    import sqlite3

    from sumiito.store import SCHEMA, current

    with sqlite3.connect(tmp_path / "history.sqlite3") as db:
        db.executescript(SCHEMA)
        db.execute(
            "INSERT INTO threads VALUES ('old','Title',NULL,'research','auto',1,'[]','time',0,NULL)"
        )
    store = Store(tmp_path)
    with store.connect() as db:
        row = current(db, "old")
        assert row["title"] == "Title" and not row["folders"] and row["report_dir"] is None
        assert db.execute("PRAGMA user_version").fetchone()[0] == 3
