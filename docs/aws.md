# AWS on a VM / VM での AWS 認証

Sumiito runs locally. The only required AWS workload is Bedrock inference. There is no application deployment to ECS, Lambda, or a database service. Network access to AWS and a source of valid AWS credentials are required for inference. Browsing local history, editing definitions and dry runs work offline.

Sumiito は VM 内で実行します。推論に必要な AWS サービスは Amazon Bedrock です。アプリのために ECS や Lambda をデプロイする手順はありません。推論には AWS に接続できることと、有効な認証元が必要です。Web 検索の設定は省略できます。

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

See [Boto3 credentials](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html), the [container provider](https://docs.aws.amazon.com/sdkref/latest/guide/feature-container-credentials.html), the [IAM Roles Anywhere helper](https://docs.aws.amazon.com/rolesanywhere/latest/userguide/credential-helper.html) and [Bedrock Converse](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html).
