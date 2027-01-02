# Sumiito

[Japanese guide](README.ja.md) · [Build guide](docs/build.md) · [MIT](LICENSE)

Start a conversation in the corner of your desktop and continue it in a terminal. Sumiito shares local threads, execution history and reusable agent workflows between a React desktop interface and a plain UTF-8 Python CLI. Inference uses Amazon Bedrock.

![Sumiito corner icon](docs/images/widget.png)

## Download

Get the standalone binaries and SHA-256 checksums on [GitHub Releases](https://github.com/akahane0x46/Sumiito/releases/latest). These early builds are unsigned. The interface is in Japanese.

| Platform | File | Start |
| --- | --- | --- |
| Windows x64 desktop | [sumiito-gui-windows-amd64.exe](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-gui-windows-amd64.exe) | Double-click and look for the straight-line icon at the bottom right. Requires Microsoft Edge WebView2 Runtime. |
| Windows x64 terminal | [sumiito-cli-windows-amd64.exe](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-cli-windows-amd64.exe) | Run in PowerShell or Command Prompt. |
| macOS Apple Silicon desktop | [sumiito-gui-darwin-arm64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-gui-darwin-arm64) | Make executable and run `./sumiito-gui-darwin-arm64` or `./sumiito-gui-darwin-arm64 cli`. CLI and MCP startup checks passed in CI. Native window interaction is unverified. |
| macOS Apple Silicon terminal | [sumiito-cli-darwin-arm64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-cli-darwin-arm64) | Run `chmod +x sumiito-cli-darwin-arm64`, then `./sumiito-cli-darwin-arm64`. |
| macOS Intel desktop | [sumiito-gui-darwin-x86_64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-gui-darwin-x86_64) | Run `chmod +x sumiito-gui-darwin-x86_64`, then `./sumiito-gui-darwin-x86_64`. Unsigned and unnotarized. CI checks cover startup in CLI and MCP modes. Native window behavior is unverified. |
| macOS Intel terminal | [sumiito-cli-darwin-x86_64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-cli-darwin-x86_64) | Make executable, then launch from Terminal. |
| Linux x86-64 desktop | [sumiito-gui-linux-x86_64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-gui-linux-x86_64) | Make executable and launch in a UTF-8 GTK 3 desktop with WebKitGTK 4.1. Tested under Debian 12 with Xvfb. Placement and transparency depend on the compositor. |
| Linux x86-64 terminal | [sumiito-cli-linux-x86_64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-cli-linux-x86_64) | Run `chmod +x sumiito-cli-linux-x86_64`, then `./sumiito-cli-linux-x86_64`. Built on Debian 12 with glibc 2.36. |

The binaries include Python and the required packages. The desktop binary also includes the web interface. Use the `licenses` argument to print bundled notices. For other platforms use the source instructions below.

## Set up Amazon Bedrock

If the AWS CLI already works or your VM has an EC2 instance role, **no text entry is required in the desktop app**. Open the corner icon, choose the AWS connection button, check the destination, then confirm the identity and model. The interface is in Japanese. The connection applies to this thread and, by default, new threads on this device.

In the terminal, start Sumiito and enter `/aws setup`. Review the account, region and model and type `yes`. To switch roles, enable the role switch and paste the target IAM role ARN, or enter the following command with your role ARN.

```text
/aws setup --role arn:aws:iam::012345678901:role/team/BedrockRole
```

Quick setup checks the identity through STS and skips catalog discovery. It uses the SDK region (Tokyo if unset) and [Amazon Nova Lite](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-lite.html). Override them with `/aws setup --profile dev --region ap-northeast-1 --model amazon.nova-lite-v1:0`. The selected principal needs `bedrock:InvokeModel` for that regional model. Verify regional availability if you change the region. Setup does not test inference or modify IAM. Your first message can incur charges.

Existing credentials from `aws configure` work without another login. Use a separate profile for [AWS CLI browser sign-in](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html). For built-in IAM Identity Center device login, model discovery or cross-region profiles, open advanced settings or use `/aws advanced`. See the [illustrated AWS guide in Japanese](docs/aws.md). Web search is optional.

## Resume a conversation

Click the thread title at the top left or open the history list in the overflow menu. Each entry shows the original and current model information. Opening a thread restores its messages, current model selection, AWS connection, agent and work folders. The clock shows recent activity. In the terminal, use `/threads`, `/open ID`, `/history` and `/logs last`. The desktop and CLI share storage on the same host, OS account and data directory. VMs have separate storage. Approvals are single-use.

Escape or the minus button folds the input back to the corner. In the display tab of Settings, adjust size and transparency or enable startup at sign-in. Startup is off by default. Turn it off before moving the executable, then enable it from its new location. Use the overflow menu to quit.

## Investigate an existing checkout

Open the folder button in the compact input. Select a local checkout, optionally add related repositories, and select an existing folder for reports. Each thread remembers its own folders. For example, ask “Trace the settings reset through repositories 1 and 2. Save the findings and file and line references in report.md. Leave source files unchanged.” Review the proposed diff before saving. The report tool writes only a single Markdown or text file in the chosen destination.

```sh
./sumiito-cli-linux-x86_64 cli --project ./app --add-folder ./library --report-dir ./reports
```

Use `/folders`, `/add PATH`, `/remove 2` or `/report PATH` inside a session. The primary folder is number 1. Changing the primary clears the additional folders and report destination.

## Working from a terminal

```text
/aws list
/aws use bedrock
/aws status
/agent research
/web off
```

Replace `bedrock` with a saved connection name. To override the default for new threads, set `SUMIITO_AWS_CONNECTION=bedrock` in the private application data directory’s `.env` file. A failed switch pauses sending. After reauthentication, select the connection again and use `/retry` for a held, unsent request. Use `/model MODEL_ID` to pin a thread, or `/model auto` to choose locally for each request. `/help` lists available commands.

- **Research** can compare supplied information and work with approved sources. Optional Brave Search reads `BRAVE_SEARCH_API_KEY` from the environment. Use `/web test` for an approved connectivity check. Page retrieval accepts public HTTP(S) text and skips redirects.
- **Coding** is selected when starting with `cli --project .`. File reading, sending excerpts, applying diffs and running commands require separate approval. Inspect the destination and arguments before typing `yes`. Commands and MCP processes run with your user privileges. Use a dedicated VM for isolation.
- **Workflows** combine input, instructions, LLM, tools, search, file reads, conditions, confirmation, edits, commands and output. Duplicate a standard graph in the agent editor. Use `/validate file.json`, `/import file.json`, `/dry ID text` and `/run ID text`. The bundled local MCP servers compare notes, extract links, inspect Python symbols and summarize test failures from supplied text.

Both built-ins can inspect tool results and request further evidence. A conditional branch checks for a request for further research at the start of a reply and carries findings into up to two additional passes. Custom workflows can route a condition to a repeat block. Connect the return port to the first step to repeat and the exit port to the fallback. Use `{{iteration}}` in MCP arguments for the pass number, starting at 1. Each repeat block permits 1–10 returns. A request is limited to 16 tool calls, 200 blocks and 10 minutes. Approvals are single-use. More model calls can increase charges.

Try the [offline MCP example](examples/find-links.json) with a project containing `note-1.md` and `note-2.md`. Put a link only in the second file. Use `/import examples/find-links.json` followed by `/run find-links note-`. After approval, the bundled MCP server extracts links locally and stops at the first match. It never visits the URL.

## Storage and limits

Close earlier versions before starting v0.3.1. The first launch upgrades the local database. Back up the data directory first if you need to roll back to an earlier version.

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
