# Build and test Sumiito

## Development

Run these commands from the repository root. Docker builds the TypeScript and React interface, installs the Python package, and runs the same offline tests used by the CLI. Building downloads dependencies. Tests use simulated service responses and need no credentials.

```sh
docker build -t sumiito-dev .
docker run --rm --network none sumiito-dev
docker run --rm -it --network none sumiito-dev sumiito cli
```

The last command uses temporary container storage. Mount a private directory at `/home/developer/.local/share/sumiito` to retain state between runs. The desktop uses the host's native WebView and runs outside this headless container.

For a local checkout, create and activate a fresh Python 3.12 virtual environment. Run the following commands to install the CLI, test and packaging dependencies.

```sh
python -m pip install -e ".[test,build]"
python -m pytest -q
python scripts/build.py cli
```

## Desktop builds

Use Node.js 22 and the WebView dependencies for your platform. The [pywebview installation guide](https://pywebview.flowrl.com/guide/installation) covers the system requirements.

| Platform | Build and runtime notes |
| --- | --- |
| Windows | Use .NET Framework and the Microsoft Edge WebView2 Runtime. The console stays available for CLI and stdio MCP operations. |
| macOS | Use the system WebKit framework. The GUI extra installs PyObjC. Launch the extracted executable from Terminal. |
| Linux | The maintained recipe targets Ubuntu 24.04 with GTK 3, WebKitGTK 4.1 and a desktop session. Window managers, including Wayland compositors, may restrict placement and always-on-top behavior. |

On Ubuntu 24.04 install these additional packages first.

```sh
sudo apt-get update
sudo apt-get install -y libgirepository1.0-dev gobject-introspection libcairo2-dev pkg-config gir1.2-gtk-3.0 gir1.2-webkit2-4.1
python -m pip install "pywebview>=6,<7" "PyGObject==3.50.0" pycairo
```

Build the desktop bundle on the target OS.

```sh
python -m pip install -e ".[gui,build]"
npm --prefix frontend ci
npm --prefix frontend run build
python scripts/build.py gui
```

## Artifacts and release checks

To build a standalone file with its license notices embedded, append `--single` to either build command. For example, run `python scripts/build.py gui --single`. The release files use this mode. Print the notices with `licenses`. The default build below is also available for testing and debugging.

[PyInstaller](https://pyinstaller.org/en/stable/usage.html) packages the current OS and CPU architecture. Each build creates a directory and an archive under `dist/`. Extract the entire archive and keep the `_internal` directory next to the executable. Start `sumiito-cli` for the terminal or `sumiito-gui` for the desktop. On Windows both filenames end in `.exe`. The GUI bundle also supports `sumiito-gui cli`. External MCP servers require their own dependencies.

The build script tests each executable in a temporary data directory, checks both standard definitions, and calls the bundled stdio MCP server. These automated checks do not exercise native windows. Before distributing an archive, test desktop focus, Japanese text input, window placement, session sharing, shutdown and offline recovery on a clean machine. The scripts produce unsigned, unnotarized development artifacts.

The GitHub Actions workflow runs tests on push and pull requests. Its manual run adds separate CLI and GUI builds on three operating systems. Select `macos-15-intel` for x86-64 or `macos-15` for Apple Silicon when dispatching it. It stores short-lived test artifacts without publishing a release. Regenerate the Windows icon from the built widget with `node frontend/test/icon.mjs` using Chrome. The command uses the same browser configuration as the UI tests.

Each archive contains the project license and `THIRD-PARTY-NOTICES.txt`. The latter collects installed Python package notices and, for the desktop, the web dependencies recorded in the npm lockfile. Review native redistributables and missing license files before release. In particular, [proxy_tools 0.1.0](https://pypi.org/project/proxy_tools/0.1.0/) declares MIT in its package metadata and carries a BSD attribution in its source header. The build preserves both pieces of information for review.

## 日本語での補足

Docker では画面を必要としないテストとフロントエンドのビルドを確認できます。初回の依存パッケージ取得には通信が必要です。テストでは AWS への接続や認証情報を必要としません。

配布用の単一ファイルは対象 OS で `python scripts/build.py gui --single` または `python scripts/build.py cli --single` で作成します。`--single` を付けない場合は `dist/` にできたアーカイブをすべて展開し、`_internal` を実行ファイルの隣に置いたまま起動してください。GUI 版でも `cli` を指定するとターミナルで利用できます。Windows では WebView2、Linux の GUI ではデスクトップ環境と GTK・WebKitGTK が必要です。

作成されるファイルは署名・公証を行っていない検証用です。公開前に、各 OS の実機で日本語入力、常駐小窓、最前面表示、GUI と CLI の引き継ぎを確認してください。依存物の表示は `THIRD-PARTY-NOTICES.txt` にまとめられます。再配布時はネイティブライブラリの配布条件と、ライセンスファイルが取得できなかった依存物の表示を別途確認してください。
