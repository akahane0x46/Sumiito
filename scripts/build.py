"""Build a native, self-contained directory and smoke-test it outside the checkout."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from botocore.utils import JSONFileCache, LoginTokenLoader
from notices import notices

ROOT = Path(__file__).resolve().parents[1]


def smoke_test(executable: Path) -> None:
    with tempfile.TemporaryDirectory() as work:
        env = {k: v for k, v in os.environ.items() if not k.startswith("AWS_")}
        env.update(
            SUMIITO_HOME=work,
            AWS_CONFIG_FILE=str(Path(work) / "config"),
            AWS_SHARED_CREDENTIALS_FILE=str(Path(work) / "empty"),
            AWS_LOGIN_CACHE_DIRECTORY=str(Path(work) / "login"),
            AWS_EC2_METADATA_DISABLED="true",
            PYTHONPATH="",
        )

        def run(args, text):
            result = subprocess.run(
                [str(executable), *args],
                cwd=work,
                env=env,
                encoding="utf-8",
                input=text,
                capture_output=True,
                timeout=40,
            )
            if result.returncode:
                raise RuntimeError(f"Frozen smoke test failed.\n{result.stderr}\n{result.stdout}")
            return result.stdout

        transcript = run(["cli"], "/agents\n/exit\n")
        if "日常調査" not in transcript or "コーディング" not in transcript:
            raise RuntimeError(f"Bundled agent definitions are missing.\n{transcript}")
        request = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        reply = json.loads(run(["mcp-serve", "coding"], request + "\n"))
        if "python_symbols" not in {tool["name"] for tool in reply["result"]["tools"]}:
            raise RuntimeError("Bundled MCP server failed.")
        # Exercise the packaged SDK and its native CRT dependency without a live login or AWS call.
        session = "arn:aws:iam::000000000000:user/test"
        Path(env["AWS_CONFIG_FILE"]).write_text(
            f"[profile fixture]\nregion = ap-northeast-1\nlogin_session = {session}\n", encoding="utf-8"
        )
        LoginTokenLoader(JSONFileCache(env["AWS_LOGIN_CACHE_DIRECTORY"])).save_token(
            session,
            dict(
                accessToken=dict(
                    accessKeyId="fixture-only",
                    secretAccessKey="fixture-only",
                    sessionToken="fixture-only",
                    accountId="000000000000",
                    expiresAt="2099-01-01T00:00:00Z",
                ),
                refreshToken="unused",
                clientId="unused",
                dpopKey="unused",
            ),
        )
        status = run(["auth", "--profile", "fixture"], "")
        if "login" not in status or "自動更新に対応" not in status or "fixture-only" in status:
            raise RuntimeError("Bundled AWS browser login provider failed.")


def build(variant: str, single: bool = False) -> Path:
    desktop = variant == "gui"
    if desktop and not (ROOT / "sumiito/static/index.html").is_file():
        raise SystemExit("Build the frontend first. Run npm ci and npm run build in frontend/.")
    name = f"sumiito-{variant}"
    label = f"{name}-{platform.system().lower()}-{platform.machine().lower()}"
    dist = ROOT / "dist"
    folder = dist / name
    suffix = ".exe" if os.name == "nt" else ""
    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onefile" if single else "--onedir",
        "--console",
        "--noconfirm",
        "--noupx",
        "--log-level",
        "WARN",
        "--name",
        label if single else name,
        "--specpath",
        str(ROOT / "build"),
        "--distpath",
        str(dist),
        "--paths",
        str(ROOT),
        "--add-data",
        f"{ROOT / 'sumiito/definitions'}:sumiito/definitions",
        "--collect-data",
        "jsonschema_specifications",
        "--copy-metadata",
        "keyring",
        "--hidden-import",
        "awscrt.crypto",
        "--exclude-module",
        "pytest",
        "--exclude-module",
        "tkinter",
    ]
    if single:
        licenses = ROOT / "build" / f"notices-{variant}"
        licenses.mkdir(parents=True, exist_ok=True)
        (licenses / "THIRD-PARTY-NOTICES.txt").write_text(notices(ROOT, desktop), encoding="utf-8")
        args += ["--add-data", f"{licenses}:notices", "--add-data", f"{ROOT / 'LICENSE'}:notices"]
    if desktop:
        __import__("webview")
        if os.name == "nt":
            args += ["--hide-console", "hide-early", "--icon", str(ROOT / "frontend/sumiito.ico")]
        args += ["--add-data", f"{ROOT / 'sumiito/static'}:sumiito/static"]
        if sys.platform == "linux":
            __import__("gi")
            args += ["--hidden-import", "gi.repository.WebKit2"]
    else:
        args += ["--exclude-module", "sumiito.desktop", "--exclude-module", "webview"]
    env = os.environ.copy()
    # A venv layered over Conda does not activate the base interpreter's DLL path.
    libraries = Path(sys.base_prefix) / "Library/bin"
    if os.name == "nt" and libraries.is_dir():
        env["PATH"] = str(libraries) + os.pathsep + env["PATH"]
        args.append("--clean")
    subprocess.run([*args, str(ROOT / "scripts/frozen.py")], check=True, cwd=ROOT, env=env)
    if single:
        executable = dist / (label + suffix)
        smoke_test(executable)
        return executable
    smoke_test(folder / (name + suffix))
    shutil.copy2(ROOT / "LICENSE", folder)
    for file in ("README.md", "README.ja.md", "docs/build.md"):
        if (ROOT / file).is_file():
            shutil.copy2(ROOT / file, folder)
    (folder / "THIRD-PARTY-NOTICES.txt").write_text(notices(ROOT, desktop), encoding="utf-8")
    archive = shutil.make_archive(str(dist / label), "zip" if os.name == "nt" else "gztar", dist, name)
    return Path(archive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("variant", choices=["cli", "gui"])
    parser.add_argument("--single", action="store_true", help="Build one standalone executable")
    options = parser.parse_args()
    print(build(options.variant, options.single))
