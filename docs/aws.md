# Amazon Bedrock setup / Bedrock を使い始める

Sumiito runs locally. The only required AWS workload is Bedrock inference. There is no application deployment to ECS, Lambda, or a database service. Network access to AWS and a source of valid AWS credentials are required for inference. Browsing local history, editing definitions and dry runs work offline.

Sumiito は VM 内で実行します。推論に必要な AWS サービスは Amazon Bedrock です。アプリのために ECS や Lambda をデプロイする手順はありません。推論には AWS に接続できることと、有効な認証元が必要です。Web 検索の設定は省略できます。

## 最初にどこを設定するか

| 場所 | 何を設定するか |
| --- | --- |
| AWS コンソール → Amazon Bedrock → モデルカタログ | 利用するリージョンを選び、モデルの提供条件と推論方式を確認します。コード調査には Converse のツール使用に対応するモデルを選びます。 |
| AWS コンソール → IAM → ロール → 対象ロール → 許可を追加 | 下記のポリシー例を実際のリージョンとモデル ID に合わせて付与します。IAM Identity Center で管理する場合は対象アカウントの許可セットを管理者が変更します。 |
| AWS コンソール → EC2 → インスタンス → 対象 VM → アクション → セキュリティ → IAM ロールを変更 | EC2 の場合に設定します。既存のロールがある場合はその用途を確認し、必要な権限を管理者が追加します。[EC2 の公式手順](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/attach-iam-role.html) |
| 手元の PC または AWS 外の VM | その端末で動く認証元を下記から選びます。設定ファイルは Windows では `%USERPROFILE%\.aws\config`、Linux・macOS では `~/.aws/config` です。 |
| 隅糸の小窓 → … → 設定 → モデル | リージョンとプロファイル名を保存してから認証元を確認し、モデル一覧を更新します。最後に、候補にチェックを付けるか、小窓下部でモデルを固定します。 |

認証情報そのものを会話、MCP の引数、リポジトリに貼り付けないでください。自動起動を有効にする場合も、ログインした OS ユーザーの環境から認証元にアクセスできる必要があります。ロールの付与や変更は隅糸が行う操作に含まれません。

## 1. Choose a credential source / 認証元を選ぶ

| Environment | Setup |
| --- | --- |
| EC2 | Attach an appropriately scoped instance profile. Leave the Sumiito profile blank. The SDK obtains and renews temporary credentials through instance metadata. |
| Existing ECS task | Assign a task role with Bedrock access. The SDK reads the container credential provider. The task execution role is a different role. |
| Other VM | Use a trusted AWS profile backed by an existing identity provider. A `credential_process` returning an expiration allows the SDK to refresh credentials automatically. IAM Roles Anywhere is one option if your organization already uses X.509 certificates. |
| Developer login | Use a configured IAM Identity Center profile. Run `aws sso login --profile my-profile --use-device-code` where supported and complete the device login. A new login may be needed when the session expires. |

- **EC2 上の VM** では、Bedrock の利用権限を持つ IAM ロールをインスタンスプロファイルで割り当てます。Sumiito の AWS プロファイル欄は空にします。SDK がインスタンスメタデータから一時認証情報を取得し、更新します。既存の環境変数や共有ファイルの古いキーがロールより優先される場合があります。
- **既に ECS タスク内で動かす場合** はタスクロールを使います。VM から過去に ECS へデプロイしたことがあるだけでは、そのタスクロールを VM から使うことはできません。
- **AWS 外の VM** では、組織の認証ヘルパーや IAM Identity Center のプロファイルを選択します。証明書を運用している場合は IAM Roles Anywhere も利用できます。認証ヘルパーが有効期限を返す構成なら、同じプロセス内で SDK が必要に応じて更新します。期限付きの環境変数だけでは自動更新されません。
- VM の利用者や同じ OS ユーザーが起動したプログラムもロールを使用できる場合があります。共有 VM に強い権限を付与しないでください。Sumiito が IAM 設定を自動で変更することはありません。

The following optional entry belongs in the VM user's `~/.aws/config`. Replace the command with a trusted local helper that implements the [AWS credential process protocol](https://docs.aws.amazon.com/sdkref/latest/guide/feature-process-credentials.html). For automatic refresh the helper must return an `Expiration`. Never put keys or tokens in the command. Only use helpers and configuration files you trust.

```ini
[profile sumiito-vm]
region = ap-northeast-1
credential_process = /opt/company/bin/aws-credentials --role bedrock
```

上記は組織の認証ヘルパーを利用する場合のひな型です。コマンドは同梱されません。環境に合わせて置き換えてください。EC2 のインスタンスロールを使う場合はこの設定も不要です。

## 2. Check without sending a conversation / 認証元を確認する

```sh
./sumiito-cli-linux-x86_64 auth
./sumiito-cli-linux-x86_64 auth --profile sumiito-vm
```

Use the first command for the saved configuration, or the second for a one-off profile check. Both resolve credentials and can contact a metadata service or run the configured helper. Neither calls Bedrock inference or prints key material. Within a CLI session, `/auth` checks again. In the desktop app use **設定 → モデル → 認証元を確認**.

認証元と自動更新への対応を表示します。キーの値は表示しません。認証元が存在することと、対象モデルの推論権限があることは別です。認証手段が未設定の VM では、管理者から認証元を提供してもらう必要があります。

## 3. Bedrock access / Bedrock の権限

Allow catalog operations `bedrock:ListFoundationModels` and `bedrock:ListInferenceProfiles`. The optional `bedrock:GetFoundationModelAvailability` check makes some availability indicators more specific. Allow `bedrock:InvokeModel` only for the models and inference profiles you intend to use. Check the destination regions before enabling cross-region inference. No bulk inference or automated subscriptions are performed during discovery.

基盤モデルと推論プロファイルの一覧を取得後、利用するモデルを選びます。自動選定の候補は初期状態では空です。アクセス確認は時間・件数を制限しています。モデルの会話・ツール対応と文脈上限はモデル系列に基づく保守的な推定です。一覧取得だけでは推論の成功を保証しません。推論には AWS の利用料が発生する場合があります。

### Example IAM policy / IAM ポリシー例

The example covers direct on-demand invocation of one foundation model in Tokyo. Replace `MODEL_ID` with the supported **foundation model ID** shown in the Bedrock catalog, and adjust the region if needed. Attach it to the principal running Sumiito. The two list operations and the optional availability check operate on the catalog. Only the specified model is granted inference access here.

東京リージョンで単一の基盤モデルを直接呼び出す場合の例です。`MODEL_ID` をオンデマンドで直接呼び出せるモデルの ID に置き換えます。推論プロファイル専用のモデルには下の補足も必要です。アプリは非ストリーミングの Converse を利用します。

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ReadBedrockCatalog",
      "Effect": "Allow",
      "Action": [
        "bedrock:ListFoundationModels",
        "bedrock:ListInferenceProfiles",
        "bedrock:GetFoundationModelAvailability"
      ],
      "Resource": "*"
    },
    {
      "Sid": "InvokeSelectedModel",
      "Effect": "Allow",
      "Action": "bedrock:InvokeModel",
      "Resource": "arn:aws:bedrock:ap-northeast-1::foundation-model/MODEL_ID"
    }
  ]
}
```

- **推論プロファイルを選ぶ場合** は、そのプロファイルの実際の ARN と振り分け先の基盤モデル ARN に対する推論権限を設定します。プロファイル経由だけに制限する場合は `bedrock:InferenceProfileArn` 条件を使えます。AWS プロファイル名は認証設定の名前で、推論プロファイル ID は使用するモデルの選択肢です。送信先を確認し、許可できる場合のみ隅糸の「クロスリージョン推論」をオンにします。[AWS の推論プロファイル用ポリシー例](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-prereq.html)
- **初回利用** にはプロバイダーによって AWS Marketplace の契約、利用目的の提出、アカウント単位の利用条件確認などが必要です。管理者が対象を確認してください。アプリ用ロールに一律の管理者権限は不要です。[モデルへのアクセス](https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html)と[推論の前提条件](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-prereq.html)を参照してください。

## 4. Try a conversation / 確認の順序

GUI は「モデル設定」でリージョンを入力します。プロファイルを使う場合は `sumiito-vm` のような登録名だけを入れます。「設定のみ保存」→「認証元を確認」→「設定を保存してモデル一覧を更新」→「自動選定の候補」で、使うモデルを選択します。前のリージョンやプロファイルで固定したモデルは再選択します。

In a terminal, use the following inside Sumiito. Add a profile name after the region on the first line if needed. Substitute the real model or inference profile ID from the listing. The last line sends a small **billable** request.

```text
/aws ap-northeast-1
/auth
/models refresh
/allow MODEL_ID
/model auto
「接続できました」とだけ返してください。
```

| 症状 | 確認箇所 |
| --- | --- |
| 認証元がない、期限切れ | `/auth` で選ばれた認証元を確認します。SSO の場合は再ログイン、固定の一時キーの場合は再発行が必要です。 |
| 一覧が空、または一覧の取得を拒否された | 対象リージョン、2 つの List 権限、Bedrock のエンドポイントへの接続を確認します。 |
| 一覧にはあるが AccessDenied | 実際に使うロール、対象モデル ARN、プロファイルの振り分け先、組織の制限、モデルの利用条件を確認します。 |
| 自動選定候補なし、ツール非対応 | 候補に「会話」「ツール」が対応のモデルを追加します。複数リージョンへの送信は初期状態でオフです。 |
| Web 未検索 | そのまま会話とコード調査を利用できます。Brave Search を使う場合だけ起動元に `BRAVE_SEARCH_API_KEY` を設定します。 |

See [Boto3 credentials](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html), the [container provider](https://docs.aws.amazon.com/sdkref/latest/guide/feature-container-credentials.html), the [IAM Roles Anywhere helper](https://docs.aws.amazon.com/rolesanywhere/latest/userguide/credential-helper.html) and [Bedrock Converse](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html).
