# Sumiito（すみいと）

[English](README.md) ・ [リリース一覧](https://github.com/akahane0x46/Sumiito/releases) ・ [要件定義](requirements.ja.md)

画面の右下に常駐する小さな相談窓です。会話、作業の記録、エージェント定義を同じPCのCLIと共有します。Web検索を使わずに、Amazon Bedrockだけで会話やコード調査を始められます。

![常駐アイコン](docs/images/widget.png)　![入力用の小窓](docs/images/chat.png)

[実行ファイル](#実行ファイルで始める) ・ [最初の AWS 設定](docs/aws.md) ・ [履歴の開き方](#過去の会話を続ける) ・ [コード調査](#クローン済みのプロジェクトを調査する)

## 実行ファイルで始める

[GitHub Releases](https://github.com/akahane0x46/Sumiito/releases/latest) から必要なファイルを1つダウンロードします。配布版にはPythonと必要なパッケージを同梱しています。DockerやNode.jsのインストールは不要です。現在の配布版は未署名です。公開した SHA256SUMS.txt と照合してから使用してください。

| 用途 | ファイル |
| --- | --- |
| Windows x64 常駐GUI | [sumiito-gui-windows-amd64.exe](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-gui-windows-amd64.exe) |
| Windows x64 CLI | [sumiito-cli-windows-amd64.exe](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-cli-windows-amd64.exe) |
| macOS Apple Silicon 常駐GUI | [sumiito-gui-darwin-arm64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-gui-darwin-arm64) |
| macOS Apple Silicon CLI | [sumiito-cli-darwin-arm64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-cli-darwin-arm64) |
| macOS Intel 常駐GUI | [sumiito-gui-darwin-x86_64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-gui-darwin-x86_64) |
| macOS Intel CLI | [sumiito-cli-darwin-x86_64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-cli-darwin-x86_64) |
| Linux x86-64 常駐GUI | [sumiito-gui-linux-x86_64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-gui-linux-x86_64) |
| Linux x86-64 CLI | [sumiito-cli-linux-x86_64](https://github.com/akahane0x46/Sumiito/releases/latest/download/sumiito-cli-linux-x86_64) |

WindowsではGUI版をダブルクリックし、右下のアイコンをクリックします。Microsoft Edge WebView2 Runtime が必要です。初回起動は展開に数秒かかることがあります。GUI版でも引数に `cli` を付けるとターミナルから使えます。ライセンス表示は引数 `licenses` で開けます。

- **入力**　Ctrl+Enter または右の矢印で送信します。入力だけのときは小さく、会話や設定を開くと上に広がります。
- **常駐**　アイコンをドラッグして移動します。小窓の「−」または Esc で折りたたみます。終了は「… → アプリを終了」です。
- **外観**　「… → 設定 → 表示」で背景の透明度、常駐アイコンの大きさ、小窓の幅、会話中の高さを設定し、「適用して保存」を押します。表示位置と設定は次回も使用します。透明度100%では背景が透けます。設定や操作確認は読みやすいように背景が残ります。
- **履歴**　左上のタイトルからスレッド一覧を、時計のアイコンから起動ログを開きます。「＋」で別の話題を開始します。

![表示設定](docs/images/appearance.png)

**ログイン時に常駐する**　GUI の実行ファイルを使い続ける場所に置き、「… → 設定 → 表示 → ログイン時に自動起動」をオンにします。初期状態はオフです。このスイッチはすぐに反映されます。次のログイン時は小さなアイコンだけで始まり、前の操作を自動実行しません。実行ファイルの場所を変更する場合は、移動前に一度オフにし、移動後にオンに戻してください。

macOS は Apple Silicon 用（arm64）と Intel 用（x86_64）から選びます。Apple Silicon ではターミナルで `chmod +x sumiito-gui-darwin-arm64` を実行後、`./sumiito-gui-darwin-arm64` で常駐表示、`./sumiito-gui-darwin-arm64 cli` で CLI を開きます。Intel では `chmod +x sumiito-gui-darwin-x86_64` を実行後、`./sumiito-gui-darwin-x86_64` で起動します。署名・公証は行っておらず、OS のセキュリティ設定によっては実行が制限されます。CI でビルドと同梱 CLI・MCP の起動を確認しました。実機での小窓の動作は未確認です。

Linux の GUI は UTF-8 環境で `chmod +x sumiito-gui-linux-x86_64` を実行後、`./sumiito-gui-linux-x86_64` で起動します。Debian 12 の X11 仮想画面で小窓の開閉を確認しました。デスクトップ環境、GTK 3 と WebKitGTK 4.1 が必要です。Wayland やウィンドウマネージャーによっては最前面・位置・透過に制限があります。自動起動には XDG Autostart 対応のデスクトップを使います。

## 過去の会話を続ける

小窓の**左上のタイトル**か「**… → 履歴一覧**」を押します。スレッド名で検索し、続けたい項目を選んでください。会話に加え、最後に使っていたモデル設定、AWS 接続、エージェント、作業フォルダを復元します。時計のアイコンで、そのスレッドの起動ごとの記録を確認できます。

![履歴一覧で接続名、初回モデル、現在の設定を確認する例](docs/images/history.png)

- **初回**は最初に固定したモデル、または自動選定で最初に選ばれたモデルです。**現在**は再開時の設定です。自動の場合は依頼ごとに候補から選び、使用モデルが起動ログに残ります。
- 旧版の履歴は、残っている最初の実行記録、次に保存済みの固定設定を使って初回欄を補います。手掛かりがなければ「未選択」と表示します。
- 同じ端末・OS ユーザー・保存先の CLI からは `/threads` → `/open ID` → `/history` で開きます。`/logs last` は直前の作業、`/logs` は起動ログの一覧です。別の PC や VM とは自動同期しません。操作ごとの承認は引き継ぎません。

## Amazon Bedrock の設定

**AWS CLI の設定が済んでいる場合、簡単設定の入力は不要です。** `aws configure` で登録した `default` が使えるなら、追加の `aws login` は不要です。AWS MCP サーバーや追加スキルも必要ありません。

1. 小窓の **AWS 接続** を開きます。接続済みなら「… → 設定 → AWS 接続」から開けます。
2. 現在の AWS 権限を使う場合はそのまま **接続先を確認** を押します。別の IAM ロールで使うときだけ「別のロールを使う」をオンにし、ロール ARN を貼り付けます。
3. アカウント、権限、リージョン、モデルを確認し、**この設定で使う** を押して閉じます。「新しいスレッドでも使う」をオンにすると、同じ端末の GUI と CLI で次回から選択を省けます。

![認証元とロールの簡単設定](docs/images/aws-home.png)　![送信先を確認して保存する例](docs/images/aws-quick.png)

簡単設定は AWS のリージョン（未設定なら東京）と Amazon Nova Lite を使います。モデル一覧の参照権限は不要です。**実行用の権限には対象モデルの `bedrock:InvokeModel` が必要です。** 認証の確認だけでは推論の可否は分かりません。最初の送信から推論料が発生する場合があります。

別のプロファイル、リージョン、基盤モデル ID は「プロファイル・リージョン・モデルを変更」で指定できます。内蔵 SSO、モデル一覧、複数リージョンを使う場合は「詳細設定・SSO・モデル一覧」へ進みます。[最小限の権限とエラー別の手順](docs/aws.md)も参照してください。

### Tera Term などから Linux VM で使う

Linux 版は Debian 12（glibc 2.36）でビルドしています。ダウンロードしたファイルを VM に置き、UTF-8 の端末で実行します。

```sh
chmod +x sumiito-cli-linux-x86_64
./sumiito-cli-linux-x86_64 cli --project .
```

標準の「日常調査」で始める場合は `--project .` を外します。プロジェクト指定時の初期選択は「コーディング」です。初回は **`/aws setup` → 内容を確認して `yes`** で設定します。次の 2 行はどちらか 1 つを使います。2 行目は切替先のロール ARN に置き換えてください。

```text
/aws setup
/aws setup --role arn:aws:iam::012345678901:role/team/BedrockRole
```

既存の接続は `/aws list` で調べ、`/aws use bedrock` などで選択します。`/aws status` で権限と接続先を表示します。内蔵 SSO は `/aws advanced` から開始し、VM に出た URL と確認コードを手元のブラウザで承認してアカウントとロールを選びます。AWS CLI は不要です。

認証が切れたら認証元でログインし直し、接続を再選択します。保留された未送信の入力だけを `/retry` で確認して再開できます。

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

## クローン済みのプロジェクトを調査する

1. 小窓の右下にあるフォルダのボタンを開き、「プロジェクトを選択」で、手元にクローンしたリポジトリのルートを選びます。日常調査で初めてフォルダを指定すると「コーディング」に切り替わります。
2. 関連するライブラリや別のリポジトリがあれば「作業フォルダを追加」で選びます。主プロジェクトが 1、追加分が選択順に 2〜16 です。フォルダの指定はスレッドごとに保存されます。
3. ファイルで受け取りたい場合は「調査レポートの保存先」に既存のフォルダを選び、「保存」を押します。プロジェクト外のフォルダも指定できます。この指定だけでレポート用のフォルダ全体が調査対象に加わることはありません。
4. 依頼を入力し、必要な参照と Bedrock への送信を確認します。保存を依頼すると、`save_report` で保存先直下の Markdown またはテキストファイルの差分が表示されます。確認後に許可すると書き込まれます。コード編集とコマンド実行も個別に承認します。

**不具合調査の依頼例**

> 設定を保存しても再起動すると元に戻ります。フォルダ 1 の画面からフォルダ 2 の保存処理まで追い、原因候補と根拠のファイル名・行番号、再現手順を保存先の「調査.md」にまとめてください。コード変更は不要です。

**機能追加の依頼例**

> CSV 出力に日付範囲の指定を追加したいです。影響する画面と API を調べ、実装案と必要なテストを整理してください。変更する前に差分を見せてください。

同じ設定を CLI の起動時に渡せます。以下はフォルダが既に存在する場合の例です。

```sh
./sumiito-cli-linux-x86_64 cli --project ./app --add-folder ./library --report-dir ./reports
```

対話中は `/project ./app`、`/add ./library`、`/report ./reports` で指定し、`/folders` で番号を確認します。`/remove 2` は追加フォルダの指定を外し、`/report -` はレポート保存先を解除します。主プロジェクトを変更すると、追加フォルダと保存先の指定も解除されます。ディスク上のファイルは残ります。

## エージェントを作る

「… → エージェント編集」で標準定義を複製します。ブロックを置き、端子をドラッグして接続します。入力には `{{input}}`、直前の結果には `{{result}}`、コマンドの終了コードには `{{exit_code}}` を使えます。検証と模擬実行の後に保存します。

### 繰り返しと条件分岐

標準の「コーディング」「日常調査」では、Bedrock がツールの結果を見て次の操作を選びます。例えば、一覧から候補を探し、関連箇所を検索して実装を読み、さらに呼び出し元を調べられます。モデルが回答の先頭に `[[再調査]]` を返す場合は、標準の条件分岐が途中経過と元の依頼を引き継ぎ、最大 2 回追加調査します。根拠が揃うとその時点で終了します。

自作の手順では、例えば「MCP ツール → 条件分岐（結果が完了と一致）→ はいなら出力、いいえなら繰り返し」と接続します。「戻る」を MCP ツールへ、「終了」を上限時の出力へつなぎます。引数の `{{iteration}}` は初回 1、次回 2 と進みます。回数の上限はブロックごとに 1〜10 回です。終了コード 0 の判定はコマンドの直後に使えます。承認の拒否や中断後は自動でやり直しません。

1 件の依頼は合計 16 回のツール実行、200 ブロック、10 分までです。モデルを繰り返し呼び出すと、その分の推論料が発生します。実行経路は起動ログで確認できます。

![エージェント編集](docs/images/editor.png)

定義をJSONで書き出し、別環境で `/validate ファイル.json`、`/import ファイル.json` を実行します。会話、実行許可、接続設定は移りません。MCP は同じサーバーIDとツール名で割り当てます。`/dry ID 入力` は模擬実行、`/run ID 入力` は実行です。同梱の `local_research` はリンク抽出と資料比較、`local_coding` は Python コードの構造解析とテスト出力の整理を行います。

### AWS なしで MCP の繰り返しを試す

[サンプル定義 find-links.json](examples/find-links.json) をダウンロードします。主プロジェクトの直下に `note-1.md` と `note-2.md` を用意し、1 件目はリンクのない文章、2 件目は `https://example.org/test` を含む文章にします。サンプルの JSON ファイルを置いた場所に合わせて、次のパスを調整してください。

```text
/validate examples/find-links.json
/import examples/find-links.json
/run find-links note-
```

ファイルの参照、同梱 MCP サーバーの起動、`extract_links` の実行を確認します。1 件目にリンクがなければ 2 件目へ進み、見つかったファイル名とリンクを返します。URL にはアクセスしません。最大 3 件を読み、途中でファイルが存在しない場合はそこで止まります。GUI でも「エージェント編集 → 取込」で同じ定義を開けます。

## 保存先と安全性

v0.3.0 で既存の履歴を初めて開くと、AWS 接続と初回モデル用の項目を追加します。更新前に旧版を終了してください。更新後の履歴は旧版では開けないため、旧版に戻す可能性がある場合は事前にデータフォルダをバックアップしてください。

会話と詳細な実行記録はユーザー別の SQLite に保存します。Windows は `%LOCALAPPDATA%\Sumiito`、Linux は `$XDG_DATA_HOME/sumiito` または `~/.local/share/sumiito`、macOS は `~/Library/Application Support/Sumiito` です。`SUMIITO_HOME` で変更できます。同じPC・OSユーザー・保存領域で共有し、PC と VM の間は同期しません。

プロジェクト（未指定なら起動場所）の `.sumiito/` には時刻、ID、実行状態だけを記録します。変更は「設定 → データ」または `/logdir フォルダ` で行います。長い履歴は直近の会話と古い発言の抜粋を使用します。過去のツール出力を含む回答は通常の自動再送から除外し、前回の続きなどで必要な場合は再確認します。

ファイルの参照、Bedrockへの抜粋送信、変更差分、コマンド実行を個別に確認します。承認は今回限りで、CLI では `yes` のみ許可です。コマンドと MCP サーバーは OS ユーザーの権限で動きます。ファイル操作の対象は原則 512 KiB 以下の UTF-8、コマンドは最長 120 秒、1依頼は最長10分・ツール16回です。停止済みの処理でも、送信や変更が既に完了している場合があります。

[ソースからの起動](README.md#run-from-source) ・ [ビルドとOS依存関係](docs/build.md) ・ [安全上の注意](SECURITY.md) ・ [貢献方法](CONTRIBUTING.md) ・ [MITライセンス](LICENSE)
