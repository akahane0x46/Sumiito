# Contributing / 開発への参加

See the [build guide](docs/build.md). Open a pull request from a topic branch. Describe the behavior change, the affected platforms, and the checks you performed. Include focused regression tests. Please keep the offline suite independent of AWS accounts, search subscriptions, and live MCP servers.

```sh
python -m pip install -e ".[test]"
python -m pytest -q
python -m ruff check sumiito scripts tests
npm --prefix frontend ci
npm --prefix frontend test
```

The browser check uses a local Chrome installation. Set `CHROME_PATH` or `PYTHON` to override the browser or interpreter path. Run from an isolated development account with synthetic data.

[ビルド手順](docs/build.md)を参照し、変更点、対象 OS、試験内容を Pull Request に記載してください。会話、DB、認証情報、端末固有のパスを含めないでください。自動試験は外部サービスを模擬します。脆弱性は [SECURITY.md](SECURITY.md) の手順でご報告ください。
