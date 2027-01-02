# Sumiito で Amazon Bedrock を使い始める

[日本語 README](../README.ja.md) ・ [実行ファイル](https://github.com/akahane0x46/Sumiito/releases/latest) ・ [English quick start](../README.md#set-up-amazon-bedrock)

**実行ファイルは PC や VM で動きます。** AWS に Sumiito 用のサーバー、データベース、ECS タスクを作る必要はありません。会話には Bedrock を使い、接続確認で AWS STS、ログイン方式に応じて対応する認証サービスに接続します。Web 検索は未設定で構いません。

## 最小限の設定で始める

**すでに `aws configure` を実行した場合や、EC2 にロールがある場合はそのまま使えます。** 同じ端末・OS ユーザーで隅糸を起動してください。AWS CLI の初期設定で案内される AI 用スキル、MCP サーバーや更新フックは、隅糸の接続に不要です。

| 使う権限 | GUI の「AWS 接続 → 簡単設定」 | 起動後の CLI |
| --- | --- | --- |
| 今の権限をそのまま使う | 入力せず「接続先を確認」 | `/aws setup` |
| 既存の IAM ロールに切り替える | 「別のロールを使う」をオンにしてロール ARN だけを貼り付ける | `/aws setup --role arn:aws:iam::012345678901:role/team/BedrockRole` |
| 設定済みの別プロファイル | 「プロファイル・リージョン・モデルを変更」で名前だけ入力 | `/aws setup --profile dev` |
| 内蔵 SSO を初めて使う | 「詳細設定・SSO・モデル一覧」→「SSO の割当ロールを使用」 | `/aws advanced` で 3 を選択 |

**接続先を確認したら** GUI では「この設定で使う」、CLI では `yes` で保存します。確認時には STS で認証主体を検証します。Bedrock の推論や課金テストは行いません。「新しいスレッドでも使う」は初期状態でオンです。簡単設定の CLI も同じ動作です。既存のスレッドはそれぞれの接続を保持します。アプリ用の .env で既定接続を明示した場合はその指定が優先されます。

![簡単設定](images/aws-home.png)　![接続先の確認](images/aws-quick.png)

簡単設定は SDK のリージョン（未設定なら東京）で [Amazon Nova Lite](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-lite.html) を直接呼び出します。東京以外の場合はリージョンの対応を確認してください。別の基盤モデルを使うときだけ、許可されているモデル ID を指定します。CLI の例は `/aws setup --region ap-northeast-1 --model amazon.nova-lite-v1:0` です。推論プロファイルや複数モデルは詳細設定を使います。

### AWS 側で必要なもの

- すでに使うモデルの推論が許可されていれば、AWS 側の追加設定は不要です。簡単設定で一覧取得、利用状況の確認、IAM シミュレーションの権限は必要ありません。
- ロールを切り替える場合だけ、元の認証と[切替先を引き受けられる信頼関係](#ロールを切り替える場合)が必要です。ARN はロールを指定するための値です。ロールに切り替えた後は、そのロールに推論の許可が必要です。
- **AWS 認証の成功と推論の許可は別です。** 初回のメッセージ送信で料金が発生する場合があります。権限が足りない場合、東京で Nova Lite に対して必要な [Converse の許可](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html) の例は次のとおりです。すでに許可されている場合は追加しないでください。

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": "bedrock:InvokeModel",
    "Resource": "arn:aws:bedrock:ap-northeast-1::foundation-model/amazon.nova-lite-v1:0"
  }]
}
```

### aws login で「already configured with Access Key credentials」と表示された場合

`aws configure` で作った [default プロファイル](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-files.html)にアクセスキーがある場合、同じ名前でのブラウザログインはできません。キーを削除する必要はありません。既存の認証が使えるなら簡単設定を開きます。ブラウザ認証を別途用意したい場合だけ[別のプロファイル名を使います](#個人の-aws-アカウントを使う)。パスワード、アクセスキー、一時トークン、MFA コードは隅糸に入力しません。

## 既存の権限を使う

- **プロファイルがある場合**は簡単設定の「プロファイル・リージョン・モデルを変更」を開き、たとえば `existing-dev` と名前だけを入力します。AWS の設定ファイルは Windows なら `%USERPROFILE%\.aws\config`、Linux と macOS なら `~/.aws/config` です。CLI や組織のツールで事前のログインが必要な場合は、その認証元で行います。
- **EC2 の場合**は実行用の IAM ロールを [EC2 インスタンスに関連付け](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/attach-iam-role.html)、簡単設定でプロファイル名を空欄にします。既存のロールを置き換える前に管理者に確認してください。空欄では [AWS SDK の認証順序](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html) に従うので、環境変数や既定プロファイルがあれば先に選ばれる場合があります。確認画面で ARN を照合します。
- **既存の権限から専用ロールへ切り替える場合**は、簡単設定でロール ARN を入力します。詳細設定では「指定した IAM ロールへ切替」を選び、認証元のプロファイル、切替先の 12 桁の ID とロール名、またはロール ARN を入力します。パスと大文字・小文字を含めて入力します。権限が必要な場所は[ロール切替の例](#ロールを切り替える場合)を参照してください。

手入力するアカウント名はローカルの別名です。新しい別名を付けるときは 12 桁の ID も入力します。同名の場合は ID で区別します。名前が分からなければ別名は空欄のままで構いません。直接使用では ID も省略できます。AWS Organizations の一覧参照は不要です。

## 内蔵 SSO でログイン

管理者から **AWS アクセスポータルの開始 URL** と **IAM Identity Center のリージョン** を確認します。AWS CLI は不要です。

1. 「SSO の割当ロールを使用」を選択し、開始 URL（例 `https://d-example.awsapps.com/start`）と SSO リージョンを入力します。Bedrock を使うリージョンとは別に指定できます。
2. 「SSO ログイン」を押し、表示された URL を手元の PC のブラウザで開きます。自分で開始したコードと一致することを確認して AWS 側で承認します。VM にブラウザは不要です。
3. AWS から取得したアカウント名と ID の組を選び、割当ロールを選びます。ログイン済みなら「アカウントを取得」から進めます。

Tera Term 等の CLI で一覧を先に調べる場合は次の順で入力します。例の ID とロールは実際に表示されたものに置き換えます。対話式の `/aws advanced` からも同じ操作ができます。

```text
/aws login
/aws accounts
/aws roles 012345678901
/aws setup dev --sso --account-id 012345678901 --role Developer --region ap-northeast-1
```

## 個人の AWS アカウントを使う

1. ルートユーザーしかない場合は [AWS のルートユーザー保護手順](https://docs.aws.amazon.com/IAM/latest/UserGuide/root-user-best-practices.html) に沿って MFA を設定し、日常用の認証元を用意します。組織ですでに SSO を使っていれば上の方法を使えます。個人で IAM ユーザーを用意する場合は AWS コンソールの「IAM → ユーザー → ユーザーの作成」でコンソールへのアクセスを許可し、MFA を設定します。長期アクセスキーの発行は不要です。日常用の接続にルートユーザーは登録できません。
2. ブラウザ認証に使う IAM ユーザー、グループまたはロールに `SignInLocalDevelopmentAccess` 相当の許可を用意します。これとは別に、実行用の権限には[モデル一覧・推論の許可](#bedrock-の権限を用意する)が必要です。
3. この方式では [AWS CLI v2.32.0 以上](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html) をインストールします。Sumiito を動かす端末の PowerShell かシェルで次のコマンドを実行します。

```sh
aws --version
aws login --profile sumiito
```

ブラウザのない VM では 2 行目を `aws login --profile sumiito --remote` に変更します。手元のブラウザで認証し、AWS CLI の案内に沿って承認コードを **AWS CLI にだけ**戻します。日常用の認証主体を選んでください。

4. 隅糸の「簡単設定 → プロファイル・リージョン・モデルを変更」で **AWS プロファイル名**に `sumiito` を入力します。CLI であれば `/aws setup --profile sumiito` でも進めます。

## 詳細設定でモデル一覧から選ぶ場合

簡単設定で保存した場合、この手順は省略できます。「詳細設定・SSO・モデル一覧」または `/aws advanced` を使う場合の手順です。

1. 「認証元と接続先を確認」を押し、認証元・送信先の ARN、アカウント ID とリージョンを照合します。意図した権限であれば「確認してモデル一覧を取得」を押します。CLI は `yes` で進みます。
2. 会話モデルを選び、配信先を確認します。コード調査には「ツール 対応」を選びます。クロスリージョン推論は初期状態でオフです。対象モデルに必要な場合だけ有効にします。
3. 「保存してこのスレッドで使用」を押して設定を閉じます。CLI では候補の番号を空白区切りで指定してから `yes` と入力します。保存前に戻るか CLI で `/cancel` と入力すると、既存の接続先は変わりません。
4. 動作を試す場合は「こんにちは、とだけ返してください」などの短文を送信します。**ここから推論料が発生する場合があります。** 接続確認・モデル一覧取得・再診断では推論は行いません。

![認証主体の確認例。数字と名前は架空です](images/aws-confirm.png)

一覧に出ても推論の許可や提供元の条件がすべて揃ったとは限りません。接続情報の確認だけなら「AWS 接続 → 接続情報」または `/aws status` を使ってください。

## Bedrock の権限を用意する

モデル一覧を取得できた場合は「権限案と依頼文を表示」、CLI ならモデル選択後に `p` で、選んだモデルの ARN と依頼文を取得できます。一覧取得が拒否されたときは「一覧を使わず、基盤モデル ID で指定」または簡単設定で進めます。接続確認前の一般的な依頼文は `/aws admin` でも表示できます。

### 管理者が確認する場所

1. AWS コンソールで対象アカウントとリージョンを確認します。実行ロールなら「IAM → ロール → 対象ロール → 許可」、IAM ユーザーならユーザーまたは所属グループの許可、SSO なら IAM Identity Center の対象の許可セットを開きます。
2. 既存の許可を調べ、不足する操作と対象に絞って追加します。以下は一覧取得と、東京の単一モデルに対する非ストリーミング推論の例です。`MODEL_ID` は実際の候補の ID に置き換えます。アプリの依頼文に実際の ARN がある場合はそちらを優先してください。

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["bedrock:ListFoundationModels", "bedrock:ListInferenceProfiles"],
      "Resource": "*"
    },
    {
      "Effect": "Allow",
      "Action": "bedrock:InvokeModel",
      "Resource": "arn:aws:bedrock:ap-northeast-1::foundation-model/MODEL_ID"
    }
  ]
}
```

3. [推論プロファイル経由](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-prereq.html)の場合はプロファイルと配信先モデルにも許可が必要です。自動生成する例では、配信先だけに使うモデルに `bedrock:InferenceProfileArn` の条件を付けます。グローバル推論の配信先は将来変わる場合があります。送信可能な地域に制限がある場合は選択を見直してください。
4. モデル提供元の手続きは「Amazon Bedrock → モデルカタログ」で確認します。[AWS のモデル利用条件](https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html)に従い、必要な場合のみ権限を持つ担当者が利用目的の提出や契約を行います。隅糸が契約や申請を代行することはありません。
5. 許可の反映後、隅糸で「再診断」または CLI の `r` を選びます。確認が失効した場合は入力画面に戻って認証主体を確認し直します。登録後なら「編集・再診断」または `/aws edit dev` で同じ接続を再確認できます。保存するまで登録内容は変わりません。

`bedrock:GetFoundationModelAvailability` は提供条件を詳しく確認するための追加権限です。時間と件数に上限があり、すべての候補を確認できるとは限りません。「IAM で権限をシミュレーション」または CLI の `s` は、対象の IAM ユーザーや切替先のロール ARN を特定できて `iam:SimulatePrincipalPolicy` を使える場合のみ有効です。[IAM のシミュレーション](https://docs.aws.amazon.com/IAM/latest/APIReference/API_SimulatePrincipalPolicy.html)は実際の推論結果を保証しません。未確認の許可は参考例として区別します。明示的な拒否がある場合は許可を足す前に管理者が制限を確認してください。

## ロールを切り替える場合

次の架空の例では、認証元 `111122223333` の `Operator` から接続先 `000123456789` の `team/BedrockRole` に切り替えます。**Bedrock の許可は切替先のロール**に付けます。認証元の権限ポリシーには切替先を指定します。

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": "sts:AssumeRole",
    "Resource": "arn:aws:iam::000123456789:role/team/BedrockRole"
  }]
}
```

切替先の「IAM → ロール → BedrockRole → 信頼関係」では、認証元の IAM ロールを信頼する設定を確認します。既存の信頼や MFA 条件を消さず、管理者が必要な関係だけを追加します。

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"AWS": "arn:aws:iam::111122223333:role/Operator"},
    "Action": "sts:AssumeRole"
  }]
}
```

```text
/aws setup dev --profile existing-admin --account-name "開発環境" --account-id 000123456789 --role team/BedrockRole --region ap-northeast-1
/aws setup current --profile existing-dev --direct --region ap-northeast-1
```

いずれも確認とモデル選択が続きます。ロール切替は [AssumeRole](https://docs.aws.amazon.com/STS/latest/APIReference/API_AssumeRole.html)、内蔵 SSO は割当済みの権限の取得を使います。STS に表示されるセッション ARN は IAM ロールの ARN と表記が異なります。隅糸は通常のセッション名の変更を区別し、アカウントやロールそのものが変わった場合に確認します。

## 接続と履歴を使い分ける

| やりたいこと | GUI の「AWS 接続」 | CLI |
| --- | --- | --- |
| 接続名・アカウント名・ID で探す | 検索欄 | `/aws list 開発` |
| 今のスレッドに設定する | この接続を使う | `/aws use dev` |
| 認証元、実際の権限、更新可否と期限を見る | 接続情報 | `/aws status` |
| 登録済みの接続を見直す | 編集・再診断 | `/aws edit dev` |
| このスレッドから外す | 接続を解除 | `/aws disconnect` |
| 過去の会話に戻る | 小窓の左上のタイトル、または「… → 履歴一覧」 | `/threads` → `/open ID` → `/history` |
| 操作を調べる | 時計のアイコン | `/logs last` または `/logs` |

**「この接続を使う」は選択中のスレッドだけに反映されます。** 同じ名前の登録内容を編集すると、その名前を使う他のスレッドにも反映されます。異なる権限やリージョンを併用するときは別名で保存してください。モデル一覧と自動選定候補は接続ごとに保持します。固定モデルが接続先と合わない場合は小窓で一度「自動」を選んでから再選択します。CLI なら `/model auto` または `/model MODEL_ID` を使います。

従来の `/aws ap-northeast-1 existing-dev` と `/auth` も使えます。前者はそのスレッドを従来方式に戻し、従来方式で共有するリージョンとプロファイルを設定します。専用の接続名を使うには `/aws use dev` で戻します。新しいスレッドの既定接続を指定する場合は、次の場所の **.env** に 1 行だけ追加します。

```dotenv
SUMIITO_AWS_CONNECTION=dev
```

| OS | ファイル |
| --- | --- |
| Windows | `%LOCALAPPDATA%\Sumiito\.env` |
| Linux | `~/.local/share/sumiito/.env` または `$XDG_DATA_HOME/sumiito/.env` |
| macOS | `~/Library/Application Support/Sumiito/.env` |

`SUMIITO_HOME` を指定した場合はその直下です。既定接続が .env で指定されていれば「AWS 接続」の下部にも場所を表示します。プロジェクトや実行ファイルの隣の .env は探索しません。未登録名の場合は送信を止めます。既存のスレッドを開くと、保存済みの接続名とモデル設定を優先します。

## VM での更新と再認証

**ログインの期限と、ロールの一時認証情報の期限は別です。** [AWS のセッション管理](https://docs.aws.amazon.com/signin/latest/userguide/oauth-sign-in-session-management.html)や [IAM Identity Center の設定](https://docs.aws.amazon.com/singlesignon/latest/userguide/user-interactive-sessions.html)に従います。ログインが有効で再取得できる間は、ロールの連鎖で一時権限が 1 時間ごとに切れても更新できます。隅糸独自の 12 時間制限や、維持のための定期推論はありません。期限を取得できないときは「不明」と表示します。

- SDK のプロファイルは認証元の標準キャッシュを使います。EC2 以外で組織の認証ヘルパーがある場合は [credential_process](https://docs.aws.amazon.com/sdkref/latest/guide/feature-process-credentials.html) も使えます。下記は `~/.aws/config` の例です。実際の信頼できるコマンドに置き換えます。ヘルパーの応答に `Expiration` があるか確認してください。固定の一時キーしかない場合は、失効後に認証元で再発行が必要です。
- 内蔵 SSO は同じ端末・OS ユーザー・データ領域で OS の安全な資格情報ストアを利用できる場合に限り、再起動後や別プロセスでログインを再利用します。Windows 資格情報マネージャー、macOS キーチェーン、Linux Secret Service に対応しています。保存できない場合はメモリ内だけに保持し、再ログインが必要な旨を表示します。特に GUI のない VM では利用可能なストアを確認してください。
- 接続の解除はスレッドへの割当だけを外す操作です。AWS 側のログイン失効や権限の削除は行いません。入力を送る前に STS で認証主体を確認します。同名プロファイルでも送信先が変われば再確認または再設定を求めます。実行中に別の接続へは移りません。

```ini
[profile sumiito-vm]
region = ap-northeast-1
credential_process = /opt/company/bin/aws-credentials --role bedrock
```

## うまくいかないとき

| 状況 | 確認すること |
| --- | --- |
| 未ログイン、プロファイルが見つからない | 隅糸を起動した OS ユーザーと設定名を確認します。配布 CLI の `auth --profile sumiito` で SDK の認証元だけを確認できます。 |
| 期限切れ、追加 MFA | 内蔵 SSO は「編集・再診断 → SSO ログイン」または `/aws login dev`、AWS CLI の SSO プロファイルは `aws sso login --profile 名前`、個人ログインは `aws login --profile sumiito` を使います。MFA は認証元で完了します。 |
| ロール切替が拒否された、切替保留中 | 12 桁 ID、ロールのパス、認証元の許可と切替先の信頼を確認します。修正後に「この接続を使う」または `/aws use dev` を実行します。元の管理者権限で自動送信しません。 |
| モデル一覧に権限がない | 簡単設定または `/aws setup` で一覧を省略できます。モデルの自動検出が必要なときだけ、一覧の許可を確認して再診断します。 |
| モデルが利用不可、提供元の手続きが必要 | リージョン対応、利用目的の提出や契約、推論方式、プロファイルと配信先の ARN を確認します。未確認の項目は許可済みとは限りません。 |
| 未送信の入力が残っている | 認証と接続先を確認して「未送信の入力を戻す」から内容を読み直し、送信します。CLI は `/retry` で確認します。 |
| 送信結果が不明、ツールを実行済み | 起動ログと実際のファイルや実行先を確認します。自動で再送・再実行はしません。 |
| Web 未検索 | 会話やコード調査はそのまま利用できます。検索が必要な場合だけ `BRAVE_SEARCH_API_KEY` を設定します。 |
