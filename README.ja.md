# Sumiito（すみいと）

[English](README.md) ・ [リリース一覧](https://github.com/akahane0x46/Sumiito/releases) ・ [要件定義](requirements.ja.md)

画面の右下に常駐する小さな相談窓です。会話、作業の記録、エージェント定義を同じPCのCLIと共有します。Web検索を使わずに、Amazon Bedrockだけで会話やコード調査を始められます。

![常駐アイコン](docs/images/widget.png)　![入力用の小窓](docs/images/chat.png)

## 実行ファイルで始める

[GitHub Releases](https://github.com/akahane0x46/Sumiito/releases/latest) から必要なファイルを1つダウンロードします。配布版にはPythonと必要なパッケージを同梱しています。DockerやNode.jsのインストールは不要です。現在の配布版は未署名です。公開した SHA256SUMS.txt と照合してから使用してください。

| 用途 | ファイル |
| --- | --- |
| Windows x64 常駐GUI | [sumiito-gui-windows-amd64.exe](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-gui-windows-amd64.exe) |
| Windows x64 CLI | [sumiito-cli-windows-amd64.exe](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-cli-windows-amd64.exe) |
| Linux x86-64 CLI | [sumiito-cli-linux-x86_64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-cli-linux-x86_64) |

WindowsではGUI版をダブルクリックし、右下のアイコンをクリックします。Microsoft Edge WebView2 Runtime が必要です。初回起動は展開に数秒かかることがあります。GUI版でも引数に `cli` を付けるとターミナルから使えます。ライセンス表示は引数 `licenses` で開けます。

- **入力**　Ctrl+Enter または右の矢印で送信します。入力だけのときは小さく、会話や設定を開くと上に広がります。
- **常駐**　アイコンをドラッグして移動します。小窓の「−」または Esc で折りたたみます。終了は「… → アプリを終了」です。
- **外観**　「… → 設定 → 表示」で背景の透明度、常駐アイコンの大きさ、小窓の幅、会話中の高さを設定し、「適用して保存」を押します。表示位置と設定は次回も使用します。透明度100%では背景が透けます。設定や操作確認は読みやすいように背景が残ります。
- **履歴**　左上のタイトルからスレッド一覧を、時計のアイコンから起動ログを開きます。「＋」で別の話題を開始します。

![表示設定](docs/images/appearance.png)

## 推論の設定

「モデル設定」または「… → 設定 → モデル」で AWS プロファイル名とリージョンを指定します。ロールを使う場合はプロファイル名を空にします。認証元を確認し、一覧を更新して自動選定を許可する候補を選びます。固定したい場合は小窓下部でモデルを指定します。モデル一覧は利用可否の目安です。推論には料金が発生する場合があります。

[VM の認証設定](docs/aws.md)では、EC2 のインスタンスロール、ECS のタスクロール、AWS 外の VM で認証ヘルパーを使う方法を説明しています。Sumiito のためにサーバーやデータベースを AWS 上へデプロイする必要はありません。

### Tera Term などから Linux VM で使う

Linux 版は Debian 12（glibc 2.36）でビルドしています。ダウンロードしたファイルを VM に置き、UTF-8 の端末で実行します。

```sh
chmod +x sumiito-cli-linux-x86_64
./sumiito-cli-linux-x86_64 auth
./sumiito-cli-linux-x86_64 cli --project .
```

標準の「日常調査」で始める場合は `--project .` を外します。プロジェクト指定時の初期選択は「コーディング」です。対話画面での設定例です。最後の行は一覧から選んだ実際の ID に置き換えます。

```text
/aws ap-northeast-1
/auth
/models refresh
/allow MODEL_ID
```

| 操作 | コマンド |
| --- | --- |
| 一覧と再開、直前の作業 | `/threads`、`/open ID`、`/logs last` |
| 固定と自動選定 | `/model ID`、`/model auto` |
| 標準エージェント | `/agent research`、`/agent coding` |
| 検索を切る、検索先の確認 | `/web off`、`/web test` |
| ツールと MCP | `/tools`、`/tool 名前 on`、`/mcp`、`/mcp discover サーバーID` |
| 停止と文脈の取消 | `/stop`、Ctrl+C、`/revoke` |
| その他の操作と終了 | `/help`、`/quit` |

Web 検索は任意です。利用する場合だけ [Brave Search API](https://brave.com/search/api/) のキーを環境変数 `BRAVE_SEARCH_API_KEY` に設定して起動します。検索時は検索語と送信先を確認します。公開ページの取得時は URL を確認し、転送先は自動追跡しません。

## エージェントを作る

「… → エージェント編集」で標準定義を複製します。ブロックを置き、端子をドラッグして接続します。入力には `{{input}}`、直前の結果には `{{result}}`、コマンドの終了コードには `{{exit_code}}` を使えます。検証と模擬実行の後に保存します。

![エージェント編集](docs/images/editor.png)

定義をJSONで書き出し、別環境で `/validate ファイル.json`、`/import ファイル.json` を実行します。会話、実行許可、接続設定は移りません。MCP は同じサーバーIDとツール名で割り当てます。`/dry ID 入力` は模擬実行、`/run ID 入力` は実行です。同梱の `local_research` はリンク抽出と資料比較、`local_coding` は Python コードの構造解析とテスト出力の整理を行います。

## 保存先と安全性

会話と詳細な実行記録はユーザー別の SQLite に保存します。Windows は `%LOCALAPPDATA%\Sumiito`、Linux は `$XDG_DATA_HOME/sumiito` または `~/.local/share/sumiito`、macOS は `~/Library/Application Support/Sumiito` です。`SUMIITO_HOME` で変更できます。同じPC・OSユーザー・保存領域で共有し、PC と VM の間は同期しません。

プロジェクト（未指定なら起動場所）の `.sumiito/` には時刻、ID、実行状態だけを記録します。変更は「設定 → データ」または `/logdir フォルダ` で行います。長い履歴は直近の会話と古い発言の抜粋を使用します。過去のツール出力を含む回答は通常の自動再送から除外し、前回の続きなどで必要な場合は再確認します。

ファイルの参照、Bedrockへの抜粋送信、変更差分、コマンド実行を個別に確認します。承認は今回限りで、CLI では `yes` のみ許可です。コマンドと MCP サーバーは OS ユーザーの権限で動きます。ファイル操作の対象は原則 512 KiB 以下の UTF-8、コマンドは最長 120 秒、1依頼は最長10分・ツール16回です。停止済みの処理でも、送信や変更が既に完了している場合があります。

[ソースからの起動](README.md#run-from-source) ・ [ビルドとOS依存関係](docs/build.md) ・ [安全上の注意](SECURITY.md) ・ [貢献方法](CONTRIBUTING.md) ・ [MITライセンス](LICENSE)
