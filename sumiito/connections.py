"""Shared enrollment, diagnosis and route selection for CLI and desktop."""

from __future__ import annotations

import json
import time

from . import aws_auth as aws
from . import bedrock
from .store import configure, current, dump, many, now, one, settings, uid

CATALOG = {"models", "allowed", "cross"}


def names(db):
    return [json.loads(r["spec"]) for r in many(db, "SELECT spec FROM connections ORDER BY name")]


def effective(db, thread):
    config = settings(db)
    name = thread["connection"] if thread else aws.DEFAULT
    config["connection"] = name
    if name == aws.DEFAULT:
        return config
    row = one(db, "SELECT * FROM connections WHERE name=?", name)
    if not row:
        return config | dict(profile="", region="", models=[], allowed=[], cross=False, unavailable=True)
    spec = json.loads(row["spec"])
    return (
        config
        | json.loads(row["catalog"])
        | dict(
            profile=spec["profile"],
            region=spec["region"],
            spec=spec,
            revision=row["revision"],
            registered_identity=row["identity"],
        )
    )


def route(config):
    if config.get("unavailable"):
        raise ValueError(
            "AWS 接続が未登録または解除済みです。/aws setup または /aws use で選択してください。"
        )
    return config.get("spec") or dict(mode="direct", region=config["region"], profile=config["profile"])


def write_config(db, config, values):
    values = dict(values)
    if config["connection"] != aws.DEFAULT:
        if {"region", "profile"} & values.keys():
            raise ValueError("接続先は AWS 接続で変更してください。")
        if CATALOG & values.keys():
            route(config)
            catalog = {key: values.pop(key, config[key]) for key in CATALOG}
            db.execute(
                "UPDATE connections SET catalog=? WHERE name=?", (dump(catalog), config["connection"])
            )
    configure(db, **values)


def idle(db, tid):
    thread = current(db, tid)
    if one(db, "SELECT id FROM runs WHERE thread=? AND ended IS NULL", tid):
        raise ValueError("実行中は AWS 接続を切り替えられません。")
    return thread


def bind(db, thread, name, identity=None):
    # Existing history requires its own destination check before it can leave this device.
    old = thread["destination"]
    if not old and not thread["messages_count"]:
        old = identity
    db.execute(
        "UPDATE threads SET connection=?,destination=?,pending=NULL,updated=? WHERE id=?",
        (name, old, now(), thread["id"]),
    )


def policy(spec, verified, models, warnings, simulate=False):
    """Generate text only. This function cannot apply policy or run inference."""
    account = verified.target["account"]
    principal = verified.target["principal"]
    region = spec["region"]
    wanted = []
    notes = []
    for label, permission in (
        ("基盤モデル一覧", "ListFoundationModels"),
        ("推論プロファイル一覧", "ListInferenceProfiles"),
    ):
        lines = [w for w in warnings if w.startswith(label)]
        if lines and any("AccessDenied" in line or "Unauthorized" in line for line in lines):
            wanted.append("bedrock:" + permission)
        elif lines:
            notes.append(label + "は取得できませんでした。権限不足かどうかは未確認です。")
    statements = []
    if wanted:
        statements.append(dict(Effect="Allow", Action=wanted, Resource="*"))
    resources = []
    direct = set()
    via = {}
    for model in models:
        notes.append(
            f"{model['id']}　送信先 {', '.join(model['regions']) or '未確認'}　{model['status']}"
        )
        if model["kind"] == "profile":
            if not model["arn"] or not model["targets"]:
                notes.append(
                    "推論プロファイルの配信先 ARN が未確認です。モデル一覧を再取得してください。"
                )
                continue
            profile = model["arn"]
            resources.append(profile)
            targets = model["targets"]
            if model["id"].startswith("global."):
                # AWS documents both the source-region and regionless ARN for global routing.
                targets = [
                    f"arn:{principal.split(':')[1]}:bedrock:{location}::{arn.split(':', 5)[5]}"
                    for arn in targets
                    for location in (region, "")
                ]
                notes.append("グローバル推論では配信先リージョンが変わる場合があります。")
            for target in targets:
                resources.append(target)
                via.setdefault(target, set()).add(profile)
        else:
            arn = (
                model["arn"]
                or f"arn:{principal.split(':')[1]}:bedrock:{region}::foundation-model/{model['id']}"
            )
            direct.add(arn)
            resources.append(arn)
    resources = list(dict.fromkeys(resources))
    if any("*" in r or "?" in r or not r.startswith("arn:") or ":bedrock:" not in r for r in resources):
        raise ValueError("対象モデル ARN を確認できません。")
    iam = spec.get("role_arn") or (principal if ":user/" in principal else "")
    unknown = resources.copy()
    denied = []
    if resources and simulate and iam:
        try:
            params = dict(
                PolicySourceArn=iam, ActionNames=["bedrock:InvokeModel"], ResourceArns=resources
            )
            decisions = {}
            while True:
                response = aws.client(verified.session, "iam").simulate_principal_policy(**params)
                for row in response["EvaluationResults"]:
                    decisions[row["EvalResourceName"]] = (
                        row["EvalDecision"] if not row.get("MissingContextValues") else "unknown"
                    )
                if not response.get("IsTruncated"):
                    break
                params["Marker"] = response["Marker"]
            denied = [r for r in resources if decisions.get(r) == "implicitDeny"]
            explicit = [r for r in resources if decisions.get(r) == "explicitDeny"]
            unknown = [
                r
                for r in resources
                if decisions.get(r) not in ("allowed", "implicitDeny", "explicitDeny")
            ]
            if explicit:
                notes.append(
                    "明示的な拒否があります。許可の追加だけでは解決しません。管理者に制限の確認を依頼してください。"
                )
            notes.append(
                "IAM シミュレーション結果です。実際の推論とプロバイダーの利用条件は未確認です。"
            )
        except aws.ERRORS:
            notes.append("IAM シミュレーションを実行できません。推論権限は未確認です。")

    def grant(arns):
        result = []
        regular = [arn for arn in arns if arn not in via or arn in direct]
        if regular:
            result.append(dict(Effect="Allow", Action="bedrock:InvokeModel", Resource=regular))
        for arn in arns:
            if arn in via and arn not in direct:
                result.append(
                    dict(
                        Effect="Allow",
                        Action="bedrock:InvokeModel",
                        Resource=[arn],
                        Condition={"StringEquals": {"bedrock:InferenceProfileArn": sorted(via[arn])}},
                    )
                )
        return result

    statements.extend(grant(denied))

    def render(items):
        return json.dumps(dict(Version="2012-10-17", Statement=items), ensure_ascii=False, indent=2)

    heading = f"AWS アカウント {account}　リージョン {region}\n利用主体 {iam or principal}\n"
    if statements:
        notes.append(
            "一覧取得または選択したモデルで不足している権限のみ、対象の IAM ロール・許可セットで確認をお願いします。"
        )
        notes.append(render(statements))
    else:
        notes.append("追加が必要と確認された権限はありません。")
    if unknown:
        notes.append(
            "推論権限は未確認です。次は不足する場合だけ使う例です。既に許可済みなら追加は不要です。"
        )
        notes.append(render(grant(unknown)))
    notes.append(
        "モデル提供元の初回手続きは Bedrock のモデルカタログで確認してください。変更後は隅糸で再診断します。"
    )
    return heading + "\n".join(notes)


ADMIN = """Bedrock の利用準備をお願いします。日常利用用の IAM ロールまたは権限セットと、ログイン方法を案内してください。
モデルを選ぶために bedrock:ListFoundationModels と bedrock:ListInferenceProfiles が必要です（Resource は *）。
モデル選択後に対象 ARN の bedrock:InvokeModel を確認します。パスワードやアクセスキーの共有は不要です。"""


class Connections:
    def __init__(self, app):
        self.app = app
        self.auth = aws.Auth(app.store.path.parent)
        self.previews = {}

    def saved(self, name):
        with self.app.store.connect(False) as db:
            row = one(db, "SELECT * FROM connections WHERE name=?", name)
            if not row:
                raise ValueError("未登録の接続です。/aws setup で登録してください。")
            return row

    def switch(self, name):
        app = self.app
        tid = app.tid
        with app.store.connect() as db:
            thread = idle(db, tid)
            if name == aws.OFF:
                bind(db, thread, aws.OFF)
                return "接続を解除しました。"
            name = aws.validate_name(name)
            db.execute("UPDATE threads SET pending=? WHERE id=?", (name, tid))
        row = self.saved(name)
        verified = self.auth.resolve(json.loads(row["spec"]), fresh=True)
        if verified.signature() != row["identity"]:
            raise ValueError(
                "登録時と認証主体が異なります。AWS 接続で対象を再確認して編集してください。"
            )
        with app.store.connect() as db:
            thread = idle(db, tid)
            live = one(db, "SELECT revision FROM connections WHERE name=?", name)
            if (
                app.tid != tid
                or thread["pending"] != name
                or not live
                or live["revision"] != row["revision"]
            ):
                raise ValueError("切替中に設定が変わりました。もう一度選択してください。")
            bind(db, thread, name, row["identity"])
        return aws.summary(verified.public())

    def quick(self, args):
        """Preview a direct regional invocation. STS is the only required API before sending."""
        mode = args.get("mode")
        if mode not in {"direct", "assume"}:
            raise ValueError("現在の権限または切替先のロールを指定してください。")
        profile = args.get("profile", "").strip()
        region = args.get("region", "").strip() or aws.default_region(profile)
        entry = bedrock.regional_model(
            dict(region=region, profile=profile), args.get("model") or bedrock.STARTER_MODEL
        )
        with self.app.store.connect(False) as db:
            existing = {row["name"] for row in names(db)}
        name = args.get("name", "").strip() or "bedrock"
        if not args.get("name", "").strip():
            i = 1
            while name in existing:
                i += 1
                name = f"bedrock-{i}"
        result = self.preview(
            dict(
                name=name,
                mode=mode,
                profile=profile,
                region=region,
                role=args.get("role", ""),
                account_id=args.get("account_id", ""),
            )
        )
        stage = self.previews[result["token"]]
        stage.update(models=[entry], diagnosed=True)
        return result | dict(
            model=entry, allowed=[entry["id"]], can_default=self.env_default() == aws.DEFAULT
        )

    def env_default(self):
        return aws.default_name(self.app.store.path.parent)

    def preview(self, args):
        app = self.app
        with app.store.connect(False) as db:
            thread = idle(db, app.tid)
            spec = aws.normalize(args, names(db))
            previous = one(
                db, "SELECT revision,catalog,spec FROM connections WHERE name=?", spec["name"]
            )
        if previous and not args.get("edit"):
            raise ValueError("同名の接続が存在します。別名にするか、既存の接続を編集してください。")
        if spec["mode"] == "sso":
            account = next(
                (x for x in self.auth.login.list(spec) if x["account_id"] == spec["account_id"]), None
            )
            if not account or spec["role"] not in self.auth.login.list(spec, spec["account_id"]):
                raise ValueError("SSO のアカウントまたは割当ロールが見つかりません。")
            spec["account_name"] = account["account_name"]
        verified = self.auth.resolve(spec, fresh=True)
        spec["account_id"] = verified.target["account"]
        spec["account_name"] = spec["account_name"] or spec["account_id"]
        token = uid()
        before = (
            json.loads(previous["catalog"]) if previous and json.loads(previous["spec"]) == spec else {}
        )
        self.previews = {
            token: dict(
                thread=thread["id"],
                spec=spec,
                identity=verified.signature(),
                until=time.monotonic() + 600,
                previous=previous,
                models=[],
                warnings=[],
                before=before,
            )
        }
        return dict(
            token=token,
            status=aws.summary(verified.public()),
            source=verified.source["principal"],
            principal=verified.target["principal"],
            spec=spec,
            edit=bool(previous),
            allowed=before.get("allowed", []),
            cross=before.get("cross", False),
        )

    def staged(self, action, args):
        token = args.get("token")
        stage = self.previews.get(token)
        if not stage or stage["until"] < time.monotonic() or stage["thread"] != self.app.tid:
            raise ValueError("確認が失効しました。接続先を再確認してください。")
        if args.get("confirmed") is not True:
            raise ValueError("認証主体と送信先を確認してください。")
        spec = stage["spec"]
        verified = self.auth.resolve(spec, fresh=action == "aws_save")
        if verified.signature() != stage["identity"]:
            raise ValueError("確認中に認証主体が変更されました。再確認してください。")
        if action == "aws_diagnose":
            warnings = []
            config = dict(
                spec,
                allowed=stage["before"].get("allowed", []),
                models=stage["before"].get("models", []),
                _warnings=warnings,
                _signing=lambda: verified.session,
            )
            try:
                models = bedrock.discover(config)
            except RuntimeError as error:
                if not warnings:
                    warnings.append(str(error))
                models = []
            stage.update(models=models, warnings=warnings, diagnosed=True)
            return dict(models=models, warnings=warnings, request=policy(spec, verified, [], warnings))
        if action == "aws_regional":
            entry = bedrock.regional_model(spec, args.get("model") or bedrock.STARTER_MODEL)
            matched = next((m for m in stage["models"] if m["id"] == entry["id"]), None)
            if matched and matched["available"] is False:
                raise ValueError(matched["status"])
            if not matched:
                stage["models"].append(entry)
            stage["diagnosed"] = True
            return dict(models=stage["models"], warnings=stage["warnings"], request="")
        if not stage.get("diagnosed"):
            raise ValueError("先にモデル一覧を確認してください。")
        selected = args.get("allowed", [])
        cross = args.get("cross") is True
        models = [m for m in stage["models"] if m["id"] in selected]
        if (
            not isinstance(selected, list)
            or len(models) != len(selected)
            or any(m["cross"] and not cross for m in models)
        ):
            raise ValueError("対象モデルと送信リージョンを確認してください。")
        if action == "aws_policy":
            return policy(spec, verified, models, stage["warnings"], args.get("simulate") is True)
        if (
            not stage["models"]
            or not selected
            or any(not m["chat"] or m["available"] is False for m in models)
        ):
            raise ValueError("利用候補の会話モデルを選択してください。")
        catalog = dict(models=stage["models"], allowed=selected, cross=cross)
        with self.app.store.connect() as db:
            thread = idle(db, stage["thread"])
            live = one(db, "SELECT revision,catalog,spec FROM connections WHERE name=?", spec["name"])
            if (
                self.app.tid != thread["id"]
                or live != stage["previous"]
                or self.previews.pop(token, None) is not stage
            ):
                raise ValueError("確認後に設定が変更されました。もう一度確認してください。")
            db.execute(
                """INSERT INTO connections VALUES (?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET
                spec=excluded.spec,identity=excluded.identity,catalog=excluded.catalog,revision=excluded.revision""",
                (spec["name"], dump(spec), stage["identity"], dump(catalog), uid()),
            )
            bind(db, thread, spec["name"], stage["identity"])
            if args.get("make_default") is True:
                if self.env_default() != aws.DEFAULT:
                    raise ValueError("新規スレッドの既定接続は .env で指定されています。")
                configure(db, default_connection=spec["name"])
        return spec["name"]

    def handle(self, action, args):
        login = self.auth.login
        try:
            if action == "aws_sources":
                return dict(
                    profiles=aws.source_options(),
                    region=aws.default_region(),
                    starter=bedrock.STARTER_MODEL,
                    env_default=self.env_default(),
                    path=str(self.app.store.path.parent / ".env"),
                )
            if action == "aws_login":
                return login.begin(args)
            if action == "aws_poll":
                return login.poll(args["ticket"])
            if action == "aws_cancel":
                login.pending.pop(args.get("ticket"), None)
                self.previews.pop(args.get("token"), None)
                return
            if action == "aws_accounts":
                return login.list(args)
            if action == "aws_roles":
                return login.list(args, args["account_id"])
            if action == "aws_preview":
                return self.preview(args)
            if action == "aws_quick":
                return self.quick(args)
            if action in {"aws_diagnose", "aws_policy", "aws_save", "aws_regional"}:
                return self.staged(action, args)
            if action == "aws_use":
                return self.switch(args["name"])
            if action == "aws_disconnect":
                return self.switch(aws.OFF)
            if action == "aws_status":
                with self.app.store.connect(False) as db:
                    thread = current(db, self.app.tid)
                    config = effective(db, thread)
                if thread["pending"]:
                    return f"切替保留中 {thread['pending']}。送信停止中です。/aws use で接続先を再選択してください。"
                if thread["connection"] == aws.OFF:
                    return "AWS 接続は解除済みです。"
                spec = route(config)
                v = self.auth.resolve(spec)
                expected = config.get("registered_identity")
                result = aws.summary(v.public())
                if expected and v.signature() != expected:
                    result += "\n登録時と異なる認証主体です。送信前に確認が必要です。"
                return result
            raise ValueError("AWS 操作を確認してください。")
        except aws.ERRORS as exc:
            raise ValueError(aws.failure(exc)) from None
