# Sumiito（すみいと）

[日本語](README.ja.md) · [Build guide](docs/build.md) · [MIT](LICENSE)

Start a conversation in the corner of your desktop and continue it in a terminal. Sumiito shares local threads, execution history and reusable agent workflows between a React desktop interface and a plain UTF-8 Python CLI. Inference uses Amazon Bedrock.

画面右下の小さなアイコンから相談を始め、同じPCのターミナルで続きを進められます。Web検索は任意です。[日本語の使い方](README.ja.md)

![Sumiito corner icon](docs/images/widget.png)　![Compact desktop input](docs/images/chat.png)

## Download

Get the standalone binaries and SHA-256 checksums on [GitHub Releases](https://github.com/akahane0x46/Sumiito/releases/latest). These early builds are unsigned. The interface is in Japanese.

| Platform | File | Start |
| --- | --- | --- |
| Windows x64 desktop | [sumiito-gui-windows-amd64.exe](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-gui-windows-amd64.exe) | Double-click and look for the straight-line icon at the bottom right. Requires Microsoft Edge WebView2 Runtime. |
| Windows x64 terminal | [sumiito-cli-windows-amd64.exe](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-cli-windows-amd64.exe) | Run in PowerShell or Command Prompt. |
| macOS Apple Silicon desktop and terminal | [sumiito-gui-darwin-arm64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-gui-darwin-arm64) | Make executable and run `./sumiito-gui-darwin-arm64` or `./sumiito-gui-darwin-arm64 cli`. CLI and MCP startup checks passed in CI. Native window interaction is unverified. |
| macOS Intel desktop | [sumiito-gui-darwin-x86_64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-gui-darwin-x86_64) | Run `chmod +x sumiito-gui-darwin-x86_64`, then `./sumiito-gui-darwin-x86_64`. Unsigned and unnotarized. CI checks cover startup in CLI and MCP modes. Native window behavior is unverified. |
| macOS Intel terminal | [sumiito-cli-darwin-x86_64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-cli-darwin-x86_64) | Make executable, then launch from Terminal. |
| Linux x86-64 desktop | [sumiito-gui-linux-x86_64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-gui-linux-x86_64) | Make executable and launch in a UTF-8 GTK 3 desktop with WebKitGTK 4.1. Tested under Debian 12 with Xvfb. Placement and transparency depend on the compositor. |
| Linux x86-64 terminal | [sumiito-cli-linux-x86_64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-cli-linux-x86_64) | Run `chmod +x sumiito-cli-linux-x86_64`, then `./sumiito-cli-linux-x86_64`. Built on Debian 12 with glibc 2.36. |

The binaries include Python and the required packages. The desktop binary also includes the web interface. Use the `licenses` argument to print bundled notices. For other platforms use the source instructions below.

## First conversation

1. On Windows, open the corner icon, then **モデル設定**. With an EC2 instance role or ECS task role, leave the AWS profile empty. On a different VM, see [credential setup](docs/aws.md). You do not need to deploy an application to AWS.
2. Set the region, refresh the model catalog, and opt in to automatic candidates or pin a model. Bedrock inference can incur charges. An unconfigured search provider does not block chat.
3. Enter a message and press Ctrl+Enter or click the arrow. The input expands upward for replies. Escape or the minus button folds it back to the corner. **… → 設定 → 表示** controls size and transparency. **… → アプリを終了** exits.
4. In the terminal use `/threads`, `/open ID`, then `/logs last`. On the same host, OS account and data directory, the CLI sees the messages and runs from the desktop. Approvals are never restored. VMs have independent storage.

To start the widget at sign-in, enable **… → 設定 → 表示 → ログイン時に自動起動**. This per-user switch is off by default. Keep the executable at a stable path. Turn the switch off before moving the executable, then enable it from the new location.

## Investigate an existing checkout

Open the folder button in the compact input. Select a local checkout, optionally add related repositories with **作業フォルダを追加**, and choose an existing folder under **調査レポートの保存先**. Each thread remembers its own folders. For example, ask “Trace the settings reset through repositories 1 and 2. Save the findings and file and line references in report.md. Leave source files unchanged.” Review the proposed diff before saving. The report tool writes only a single Markdown or text file in the chosen destination.

```sh
./sumiito-cli-linux-x86_64 cli --project ./app --add-folder ./library --report-dir ./reports
```

Use `/folders`, `/add PATH`, `/remove 2` or `/report PATH` inside a session. The primary folder is number 1. Changing the primary clears the additional folders and report destination.

## Working from a terminal

```text
/auth
/aws ap-northeast-1
/models refresh
/allow MODEL_ID
/agent research
/web off
```

Replace `MODEL_ID` with an ID in the catalog. To use a named credential profile, append its name to the `/aws` command before refreshing. Use `/model MODEL_ID` to pin a thread, or `/model auto` to choose locally for each request. `/help` lists available commands.

- **Research** can compare supplied information and work with approved sources. Optional Brave Search reads `BRAVE_SEARCH_API_KEY` from the environment. Use `/web test` for an approved connectivity check. Page retrieval accepts public HTTP(S) text and skips redirects.
- **Coding** is selected when starting with `cli --project .`. File reading, sending excerpts, applying diffs and running commands require separate approval. Inspect the destination and arguments before typing `yes`. Commands and MCP processes run with your user privileges. Use a dedicated VM for isolation.
- **Workflows** combine input, instructions, LLM, tools, search, file reads, conditions, confirmation, edits, commands and output. Duplicate a standard graph in **… → エージェント編集**. Use `/validate file.json`, `/import file.json`, `/dry ID text` and `/run ID text`. The bundled local MCP servers compare notes, extract links, inspect Python symbols and summarize test failures from supplied text.

Both built-ins can inspect tool results and request further evidence. A conditional branch recognizes `[[再調査]]` at the start of a reply and carries findings into up to two additional passes. Custom workflows can route a condition to a repeat block. Connect **戻る** to the first step to repeat and **終了** to the fallback. Use `{{iteration}}` in MCP arguments for the pass number, starting at 1. Each repeat block permits 1–10 returns. A request is limited to 16 tool calls, 200 blocks and 10 minutes. Approvals are single-use. More model calls can increase charges.

Try the [offline MCP example](examples/find-links.json) with a project containing `note-1.md` and `note-2.md`. Put a link only in the second file. Use `/import examples/find-links.json` followed by `/run find-links note-`. After approval, the bundled MCP server extracts links locally and stops at the first match. It never visits the URL.

![Block editor](docs/images/editor.png)

## Storage and limits

Close earlier versions before starting v0.2.0. The first launch upgrades the local database. Back up the data directory first if you need to roll back to v0.1.0.

The per-user SQLite store lives in the OS application data directory. Set `SUMIITO_HOME` to choose a different private local directory. Project `.sumiito/` files only contain IDs, timestamps and run states. Change the journal location with `/logdir PATH`. `/revoke` excludes previous context from subsequent sends. Local history and workflow editing work offline. Inference requires Bedrock. Review the [security notes](SECURITY.md) before using a sensitive project.

## Run from source

Use Python 3.11 or later. See the [platform dependencies](docs/build.md) and [contributing guide](CONTRIBUTING.md). The CLI runs without Node.js or a desktop.

```sh
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS or Linux
# source .venv/bin/activate
python -m pip install -e .
sumiito cli
```

Build the desktop assets with Node.js 22 and install the GUI dependencies.

```sh
npm --prefix frontend ci
npm --prefix frontend run build
python -m pip install -e ".[gui]"
sumiito gui
```
