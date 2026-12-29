# Security / セキュリティ

Please report vulnerabilities privately via [GitHub Security Advisories](https://github.com/akahane0x46/Sumiito/security/advisories/new). Include the version, operating system, a minimal reproduction using synthetic data and the observed effect. Do not post credentials, personal conversations, proprietary files or live exploit details in a public issue.

脆弱性は上記の非公開フォームからご報告ください。製品の版、OS、ダミーデータでの最小再現手順、影響を添えてください。公開 Issue に認証情報、会話履歴、非公開コードを貼らないでください。

## Trust boundaries / 利用上の注意

- Keep the SQLite database and its directory private. It is not encrypted by the application. Filtering known credential patterns cannot catch every secret.
- Use trusted projects and MCP servers. Review program arguments, diffs, search queries and excerpts before approving. Commands and MCP servers run with your OS account's privileges and may access files or network services outside the project. Use a restricted VM when isolation matters.
- AWS SDK credentials stay outside the conversation store. Anyone with access to a VM's instance profile may be able to use that role. Use an appropriately restricted role. Only configure trusted credential helpers.
- Deleting a thread removes managed local records. Previously sent content, terminal scrollback, backups and completed side effects are outside that deletion.

履歴 DB はアプリ内で追加暗号化されません。認証情報の自動除去には限界があります。コマンドや MCP サーバーは OS ユーザーの権限で動作します。隔離が必要な場合は専用 VM などを利用し、実行内容と送信先を承認前に確認してください。スレッド削除では、外部送信済みの情報や実ファイルの変更を取り消せません。
