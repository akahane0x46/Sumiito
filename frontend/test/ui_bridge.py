"""Use the real dispatcher, isolated SQLite and a local-only workflow in browser tests."""

import json
import os
import sys
from tempfile import TemporaryDirectory

import sumiito.app
from sumiito.app import App
from sumiito.desktop import Bridge, Desktop
from sumiito.store import Store

with TemporaryDirectory() as temp:
    sumiito.app.HOST = "workstation"
    os.environ.pop("BRAVE_SEARCH_API_KEY", None)
    app = App("GUI", Store(temp))
    app.dispatch("settings", {"log_dir": temp})
    app.start()
    app.dispatch(
        "save_agent",
        {
            "definition": {
                "schema": 1,
                "id": "sample",
                "name": "確認テスト",
                "version": "1",
                "role": "ローカルで依頼を確認する",
                "tools": [],
                "nodes": [
                    {"id": "in", "type": "input", "x": 0, "y": 0, "config": {}},
                    {
                        "id": "ask",
                        "type": "confirm",
                        "x": 250,
                        "y": 0,
                        "config": {"text": "テストの確認"},
                    },
                    {"id": "out", "type": "output", "x": 500, "y": 0, "config": {}},
                ],
                "edges": [{"source": "in", "target": "ask"}, {"source": "ask", "target": "out"}],
            }
        },
    )
    desktop = Desktop(app, None)
    startup = False
    try:
        for line in sys.stdin:
            mode, action, args = json.loads(line)
            if action == "startup":
                startup = args.get("enabled", startup)
                response = {"ok": True, "data": startup}
            elif action == "folder":
                response = {"ok": True, "data": temp}
            elif action in {"chat", "editor", "collapse", "drag", "quit", "layout"}:
                response = {"ok": True, "data": None}
            else:
                response = Bridge(desktop, mode).call(action, args)
            print(json.dumps(response), flush=True)
    finally:
        app.close()
