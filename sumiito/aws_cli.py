"""Line-oriented AWS connection wizard, including device login on headless hosts."""

from __future__ import annotations

import shlex
import time

from .aws_auth import DEFAULT, OFF, portal
from .connections import ADMIN

HELP = """/aws setup　この端末の AWS 設定で開始（一覧取得なし。表示を確認して yes）
/aws setup --role arn:aws:iam::012345678901:role/team/BedrockRole
/aws setup --profile dev --region ap-northeast-1 --model amazon.nova-lite-v1:0
/aws advanced　SSO・モデル一覧・複数モデル等の詳細設定
/aws setup dev --profile existing-admin --account-name "開発環境" --account-id 012345678901 --role team/BedrockRole --region ap-northeast-1
/aws setup current --direct --region ap-northeast-1
/aws setup team --sso --account-id 012345678901 --role Developer --region ap-northeast-1
/aws edit 接続名　　/aws list [アカウント名・ID]　　/aws use 接続名　　/aws status　　/aws disconnect
/aws login [接続名]　　/aws accounts [検索語]　　/aws roles アカウントID　　/aws admin
/aws リージョン [プロファイル] で従来方式へ。/auth は認証元を確認。/retry は未送信の直前の依頼だけを再開。
ロール切替には元の sts:AssumeRole と相手の信頼が必要です。失敗後は再認証して /aws use で再選択します。
SSO は内蔵です。個人ログインは AWS CLI 2.32.0 以上で aws login --profile sumiito（VM では --remote）。
個人ログインには日常用ユーザー・ロールに SignInLocalDevelopmentAccess 相当の権限が必要です。
パスワード、アクセスキー、MFA コードを入力しないでください。"""


def parse(line):
    args = shlex.split(line)
    if not args or args[0].startswith("-"):
        raise ValueError(HELP)
    spec = {"name": args.pop(0)}
    flags = {
        "--role",
        "--region",
        "--profile",
        "--account-id",
        "--account-name",
        "--start-url",
        "--sso-region",
    }
    while args:
        key = args.pop(0)
        if key in {"--direct", "--sso"} and "mode" not in spec:
            spec["mode"] = key[2:]
        elif key in flags and args and not args[0].startswith("--"):
            flags.remove(key)
            spec[key[2:].replace("-", "_")] = args.pop(0)
        else:
            raise ValueError(HELP)
    if "role" in spec:
        spec.setdefault("mode", "assume")
    if "mode" not in spec:
        raise ValueError("権限を --direct、--role、--sso で明示してください。")
    return spec


def dispatch(term, line, state):
    call = term.app.dispatch
    read = term.read
    cmd, _, arg = line.strip().partition(" ")
    arg = arg.strip()
    entries = state["connections"]
    current = state["thread"]
    name = current and current["connection"]
    saved = next((s for s in entries if s["name"] == name), {})

    def ask(label, default=""):
        v = read(label + (f" [{default}]" if default else "") + " > ").strip()
        if v == "/cancel":
            raise ValueError("設定をキャンセルしました。")
        return v or default

    def choose(label, options):
        if not options:
            raise ValueError("割り当てがありません。管理者に確認してください。")
        for i, item in enumerate(options, 1):
            print(i, item)
        value = ask(label)
        if value.isdecimal() and 1 <= int(value) <= len(options):
            return int(value) - 1
        raise ValueError("表示された番号を指定してください。")

    def select_portal(spec):
        if spec.get("start_url"):
            return portal(
                spec["start_url"], spec.get("sso_region") or ask("SSO リージョン", "ap-northeast-1")
            )
        if getattr(term, "sso", None):
            return term.sso
        return portal(ask("AWS アクセスポータル開始 URL"), ask("SSO リージョン", "ap-northeast-1"))

    def login(ref):
        auth = call("aws_login", ref)
        print(
            "手元のブラウザで開き、このコードを照合してください。", auth["url"], auth["code"], flush=True
        )
        try:
            poll = auth
            while not poll.get("done"):
                time.sleep(poll["interval"])
                poll = call("aws_poll", {"ticket": auth["ticket"]})
            term.sso = ref
            print(
                "ログインしました。",
                "OS の資格情報ストアを使用します。"
                if poll["saved"]
                else "安全な保存先なし。メモリ内のみです。別プロセス・再起動後は再ログインしてください。",
            )
        finally:
            call("aws_cancel", {"ticket": auth["ticket"]})

    if cmd in {"", "help"}:
        print(HELP)
        return
    if cmd == "admin":
        print(ADMIN)
        return
    if cmd == "list":
        for e in entries:
            if arg.lower() in " ".join([e["account_name"], e["name"], e["account_id"]]).lower():
                print(
                    "*" if e["name"] == name else " ",
                    e["name"],
                    e["account_name"],
                    e["origin"],
                    e["account_id"],
                    e["role"] or "直接",
                    e["region"],
                )
        return
    if cmd == "login":
        entry = next((e for e in entries if e["name"] == arg), None) if arg else saved
        if arg and not entry:
            raise ValueError("接続名が見つかりません。")
        if entry and entry.get("mode") != "sso" and arg:
            print(
                "認証元で再認証してください。SSO プロファイルなら aws sso login --profile、個人ログインなら aws login --profile の後に",
                entry.get("profile") or "default",
                "を指定します。VM の個人ログインには --remote を付けます。",
            )
            return
        login(select_portal(entry or {}))
        return
    if cmd in {"accounts", "roles"}:
        ref = select_portal(getattr(term, "sso", None) or saved)
        term.sso = ref
        if cmd == "accounts":
            for row in call("aws_accounts", ref):
                if arg.lower() in (row["account_name"] + " " + row["account_id"]).lower():
                    print(row["account_id"], row["account_name"], "(AWS)")
        else:
            for role in call("aws_roles", ref | {"account_id": arg}):
                print(role)
        return
    if cmd in {"status", "use", "disconnect"}:
        if cmd == "status":
            print("接続", {DEFAULT: "従来の設定", OFF: "解除済み"}.get(name, name))
        print(call("aws_" + cmd, {"name": arg}))
        return
    if cmd == "setup" and (not arg or arg.startswith("--")):
        parts = shlex.split(arg)
        flags = {"--role", "--region", "--profile", "--model", "--account-id", "--name"}
        args = {}
        while parts:
            key = parts.pop(0)
            if key not in flags or not parts or not parts[0].strip() or parts[0].startswith("--"):
                raise ValueError(HELP)
            flags.remove(key)
            args[key[2:].replace("-", "_")] = parts.pop(0)
        if "account_id" in args and "role" not in args:
            raise ValueError("ロールも指定してください。")
        args["mode"] = "assume" if "role" in args else "direct"
        preview = call("aws_quick", args)
        try:
            print(preview["status"])
            print("接続名", preview["spec"]["name"], "モデル", preview["model"]["id"])
            print(
                "一覧取得は不要です。モデルの推論権限は未確認です。最初の送信から課金される場合があります。"
            )
            print(
                "新しいスレッドでも使います。"
                if preview["can_default"]
                else "新規スレッドは .env の設定を使います。"
            )
            label = "現在の権限を直接使用" if args["mode"] == "direct" else "指定ロールを使用"
            if ask(label + "して保存しますか [yes/拒否]") == "yes":
                name = call(
                    "aws_save",
                    dict(
                        token=preview["token"],
                        confirmed=True,
                        allowed=preview["allowed"],
                        make_default=preview["can_default"],
                    ),
                )
                print("設定を保存しました。", name, "　メッセージを入力できます。")
        finally:
            call("aws_cancel", dict(token=preview["token"]))
        return
    if cmd not in {"setup", "edit", "advanced"}:
        call("legacy", dict(region=cmd, profile=arg))
        print("AWS 設定を保存しました。/models refresh で一覧を取得できます。")
        return
    if cmd == "setup" and arg:
        spec = parse(arg)
        if spec["mode"] == "sso":
            spec.update(select_portal(spec if spec.get("start_url") else saved))
    else:
        old = next((e for e in entries if e["name"] == arg), {}) if cmd == "edit" else {}
        if cmd == "edit" and not old:
            raise ValueError("編集対象の接続名を指定してください。")
        print(
            "途中で /cancel を入力すると設定を破棄します。ルートユーザーしかない場合は AWS 側で日常用の認証元を用意してください。"
        )
        sources = call("aws_sources")
        print(
            "登録済み AWS プロファイル",
            ", ".join(sources["profiles"]) or "なし",
            "　既定接続の設定ファイル",
            sources["path"],
        )
        print(
            "未ログインの場合は内蔵 SSO または AWS CLI 2.32.0 以上の aws login --profile sumiito（VM では --remote）を利用できます。"
        )
        print("個人のブラウザ認証には SignInLocalDevelopmentAccess 相当の権限が必要です。")
        option = choose(
            "権限",
            [
                "現在の権限を直接使用",
                "指定した IAM ロールへ切替",
                "SSO の割当ロールを使用（AWS CLI 不要）",
            ],
        )
        spec = dict(
            name=old.get("name") or ask("接続名", "dev"),
            region=ask("Bedrock リージョン", old.get("region", "ap-northeast-1")),
            mode=["direct", "assume", "sso"][option],
            edit=bool(old),
        )
        if option == 2:
            ref = select_portal(old or getattr(term, "sso", None) or {})
            try:
                accounts = call("aws_accounts", ref)
            except ValueError:
                login(ref)
                accounts = call("aws_accounts", ref)
            i = choose("AWS アカウント", [f"{a['account_name']}  {a['account_id']}" for a in accounts])
            spec.update(ref, account_id=accounts[i]["account_id"])
            roles = call("aws_roles", spec)
            spec["role"] = roles[choose("割当ロール", roles)]
        else:
            profile = ask("AWS プロファイル名（標準認証は空欄、- で解除）", old.get("profile", ""))
            spec.update(profile="" if profile == "-" else profile)
            if option == 1:
                spec.update(
                    account_id=ask("切替先の 12 桁 ID（ARN 指定なら省略可）", old.get("account_id", "")),
                    role=ask("ロール名または ARN", old.get("role", "")),
                )
            spec["account_name"] = ask(
                "ローカル別名（任意）", old.get("account_name", "") if option == 1 else ""
            )
            if option == 0 and spec["account_name"]:
                spec["account_id"] = ask("別名に対応する 12 桁の ID（登録済みの別名は省略可）")
    preview = call("aws_preview", spec)
    permit = dict(token=preview["token"], confirmed=True)
    try:
        print(preview["status"])
        if ask("この認証主体でモデル一覧を取得しますか（推論なし）[yes/拒否]") != "yes":
            return
        while True:
            result = call("aws_diagnose", permit)
            for warning in result["warnings"]:
                print(warning)
            models = [m for m in result["models"] if m["chat"]]
            for i, m in enumerate(models, 1):
                print(
                    i,
                    m["id"],
                    m["status"],
                    "ツール",
                    m["tools"],
                    "送信先",
                    ", ".join(m["regions"]) or "未確認",
                )
            if not models:
                print("一覧が取得できません。基盤モデルの ID だけでも設定できます。")
                if ask("一覧を使わずに設定しますか [yes/拒否]") == "yes":
                    model = ask("基盤モデル ID", call("aws_sources")["starter"])
                    call("aws_regional", permit | dict(model=model))
                    if ask("推論権限は未確認です。保存して使用しますか [yes/拒否]") == "yes":
                        print("接続を保存しました。", call("aws_save", permit | dict(allowed=[model])))
                    return
                print(result["request"])
                if ask("権限付与後に再診断しますか [yes/拒否]") == "yes":
                    continue
                return
            raw = ask("使うモデル番号を空白区切りで選択（r で再診断）")
            if raw == "r":
                continue
            numbers = raw.split()
            if not numbers or any(not n.isdecimal() or not 1 <= int(n) <= len(models) for n in numbers):
                raise ValueError("表示されたモデル番号を指定してください。")
            chosen = [models[int(n) - 1] for n in numbers]
            cross = any(m["cross"] for m in chosen)
            if cross and ask("複数リージョンへの送信を許可しますか [yes/拒否]") != "yes":
                continue
            selection = dict(permit, allowed=[m["id"] for m in chosen], cross=cross)
            decision = ask(
                "保存して使用 yes / 権限案 p / IAM シミュレーション s / 再診断 r / 中止 Enter"
            )
            if decision in {"p", "s"}:
                print(call("aws_policy", selection | {"simulate": decision == "s"}))
                decision = ask("保存して使用 yes / 再診断 r / 中止 Enter")
            if decision == "r":
                continue
            if decision == "yes":
                print("接続を保存しました。", call("aws_save", selection))
            return
    finally:
        call("aws_cancel", permit)
