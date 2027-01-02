"""Use the real dispatcher, isolated SQLite and a local-only workflow in browser tests."""

import json
import os
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

import sumiito.app
from sumiito import bedrock
from sumiito.app import App
from sumiito.aws_auth import Verified
from sumiito.desktop import Bridge, Desktop
from sumiito.store import Store


def verify(spec, **kw):
    source = dict(
        principal="arn:aws:iam::001234567890:user/example", account="001234567890", uid="demo", role=""
    )
    return Verified(object(), source, source, spec["region"], dict(refreshable=True, provider="sso"))


def catalog(config):
    return [
        dict(
            id="example.model-a",
            name="Model A",
            provider="Sample",
            status="推論未確認",
            regions=[config["region"]],
            region=config["region"],
            profile=config["profile"],
            tools=True,
            chat=True,
            context=100000,
            available=None,
            cross=False,
            kind="foundation",
            arn="arn:aws:bedrock:ap-northeast-1::foundation-model/example.model-a",
        )
    ]


with TemporaryDirectory() as temp:
    sumiito.app.HOST = "workstation"
    os.environ.pop("BRAVE_SEARCH_API_KEY", None)
    app = App("GUI", Store(temp))
    app.aws.auth.resolve = verify
    bedrock.discover = catalog
    patch("sumiito.aws_auth.source_options", return_value=["demo"]).start()
    patch("sumiito.aws_auth.default_region", return_value="ap-northeast-1").start()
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
