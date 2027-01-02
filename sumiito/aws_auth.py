"""Resolve a named AWS connection into a verified, immutable signing session."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.credentials import RefreshableCredentials
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError

from .aws_login import Login, checked_region, portal, utc
from .tool_safety import redact

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
ACCOUNT = re.compile("[0-9]{12}")
ROLE = re.compile(r"(?:[A-Za-z0-9_+=,.@-]+/)*[A-Za-z0-9_+=,.@-]{1,64}")
ROLE_ARN = re.compile(r"arn:(aws|aws-us-gov|aws-cn):iam::([0-9]{12}):role/(.+)")
ERRORS = (BotoCoreError, ClientError, OSError, KeyError, RuntimeError)
DEFAULT = "__legacy__"
OFF = "__offline__"


def failure(error):
    code = (
        error.response.get("Error", {}).get("Code", "")
        if isinstance(error, ClientError)
        else type(error).__name__
    )
    if not re.fullmatch("[A-Za-z0-9_]+", code):
        code = "AWS"
    if (
        re.search("MFA|MultiFactor", code)
        or "mfa" in str(error).lower()
        or "multi-factor" in str(error).lower()
    ):
        return "追加の MFA が必要です。認証元で認証し直し、接続を再確認してください。"
    if code in {"AccessDenied", "AccessDeniedException"}:
        return "アクセス拒否。AssumeRole の許可、信頼ポリシー、割当権限を確認してください。元の権限では送信しません。"
    if code in {"ProfileNotFound", "InvalidConfigError", "ConfigParseError"}:
        return "プロファイルが未登録または設定不備です。AWS の設定ファイルとプロファイル名を確認してください。"
    if code in {"NoCredentialsError", "SSOTokenLoadError", "LoginTokenLoadError"}:
        return "未ログインです。認証元の AWS プロファイルでログインするか、内蔵 SSO で /aws login を実行してください。"
    if re.search("Expired|InvalidGrant|UnauthorizedSSOToken|RefreshRequired", code):
        return f"認証期限切れまたは失効です。認証元または /aws login で再認証してください（{code}）。"
    if re.search(
        "Expired|InvalidGrant|Unauthorized|Token|Credential|Login|Profile|Forbidden|UnrecognizedClient",
        code,
    ):
        return f"未ログイン、認証期限切れまたは更新不可です。認証元または /aws login で再認証してください（{code}）。"
    return f"AWS 接続を確認できませんでした（{code}）。入力を保持し、送信を保留します。"


def validate_name(name):
    if not isinstance(name, str) or not NAME.fullmatch(name) or redact(name) != name:
        raise ValueError("接続名は英数字で始まる 64 文字以内の英数字、.、-、_ です。")
    return name


def normalize(data, known=()):
    """Only whitelisted non-secret fields are ever persisted."""
    name = validate_name(data.get("name", ""))
    region = checked_region(data.get("region") or "ap-northeast-1")
    mode = data.get("mode")
    if mode not in {"direct", "assume", "sso"}:
        raise ValueError("直接使用、ロール切替、SSO 割当のいずれかを明示してください。")
    profile = data.get("profile", "").strip()
    alias = data.get("account_name", "").strip()
    account = data.get("account_id", "").strip()
    role = data.get("role", "").strip()
    if not re.fullmatch(r"[\w. @+=,-]{0,128}", profile) or any(
        redact(x) != x for x in [profile, alias, role]
    ):
        raise ValueError("認証情報の値は入力できません。AWS プロファイル名を確認してください。")
    if len(alias) > 128 or not alias.isprintable() and alias:
        raise ValueError("アカウント名を確認してください。")
    if account and not ACCOUNT.fullmatch(account):
        raise ValueError("アカウント ID は先頭のゼロを含め 12 桁で指定してください。")
    if alias and not account:
        ids = {v["account_id"] for v in known if v.get("account_name") == alias}
        if len(ids) != 1:
            raise ValueError("未登録または同名のアカウントです。12 桁の ID を指定してください。")
        account = ids.pop()
    spec = dict(
        name=name,
        profile=profile,
        region=region,
        mode=mode,
        account_name=alias,
        account_id=account,
        role=role,
        origin="ローカル",
    )
    if mode == "direct":
        if role:
            raise ValueError("直接使用時はロールを指定できません。")
        return spec
    if not role:
        raise ValueError("使用するロールを指定してください。直接利用には切り替えません。")
    if mode == "sso":
        if profile or not account or "/" in role or not ROLE.fullmatch(role):
            raise ValueError("SSO アカウントと割当ロールを指定してください。")
        spec.update(portal(data.get("start_url", ""), data.get("sso_region", "")))
        spec["origin"] = "AWS"
        return spec
    partition = (
        "aws-cn" if region.startswith("cn-") else "aws-us-gov" if region.startswith("us-gov-") else "aws"
    )
    if match := ROLE_ARN.fullmatch(role):
        if match[1] != partition or (account and account != match[2]):
            raise ValueError("ロール ARN とアカウント ID または AWS パーティションが一致しません。")
        account, role = match[2], match[3]
    if not account or not ROLE.fullmatch(role) or len(role) > 576:
        raise ValueError("アカウント ID とロール名、または正しい IAM ロール ARN が必要です。")
    spec.update(account_id=account, role=role, role_arn=f"arn:{partition}:iam::{account}:role/{role}")
    return spec


def default_name(root):
    path = Path(root) / ".env"
    if not path.is_file() or path.is_symlink():
        return DEFAULT
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, _, value = line.partition("=")
        if key.strip() == "SUMIITO_AWS_CONNECTION":
            name = value.strip().strip("'\"")
            return name if NAME.fullmatch(name) and redact(name) == name else "__invalid__"
    return DEFAULT


def client(session, service):
    return session.client(
        service,
        config=Config(
            ignore_configured_endpoint_urls=True,
            connect_timeout=5,
            read_timeout=120 if service == "bedrock-runtime" else 12,
            retries={"total_max_attempts": 1},
        ),
    )


def _signer(region, key, secret, token):
    if not (key and secret):
        raise NoCredentialsError()
    return boto3.Session(
        aws_access_key_id=key, aws_secret_access_key=secret, aws_session_token=token, region_name=region
    )


def _identity(session):
    raw = client(session, "sts").get_caller_identity()
    arn, account = raw["Arn"], raw["Account"]
    if not ACCOUNT.fullmatch(account) or arn.split(":")[4:5] != [account]:
        raise ValueError("STS のアカウント情報が不正です。")
    if arn.endswith(":root"):
        raise ValueError(
            "ルートユーザーは登録できません。AWS で日常利用用のユーザーまたはロールを準備してください。"
        )
    # Session names change on refresh. The immutable role/user ID protects against role recreation.
    assumed = re.fullmatch(r"arn:([^:]+):sts::[0-9]{12}:assumed-role/([^/]+)/[^/]+", arn)
    canonical = arn.rsplit("/", 1)[0] if assumed else arn
    return dict(
        account=account,
        principal=canonical,
        uid=raw["UserId"].split(":")[0] if assumed else raw["UserId"],
        role=assumed[2] if assumed else "",
    )


@dataclass
class Verified:
    session: object = field(repr=False)
    source: dict
    target: dict
    region: str
    info: dict

    def signature(self):
        return json.dumps([self.source, self.target, self.region], sort_keys=True)

    def public(self):
        return dict(
            source=self.source["principal"],
            principal=self.target["principal"],
            account_id=self.target["account"],
            region=self.region,
            login_expiry=None,
            **self.info,
        )


def _profile(spec):
    # Resolve anew on each admission so SDK login/cache replacements are visible after sleep.
    session = boto3.Session(profile_name=spec["profile"] or None, region_name=spec["region"])
    config = session._session.full_config.get("profiles", {})
    current = session.profile_name
    seen = set()
    while current and current not in seen:
        seen.add(current)
        cfg = config.get(current, {})
        if cfg.get("mfa_serial") and cfg.get("role_arn"):
            raise ValueError(
                "追加 MFA は認証元で行ってください。ログイン済みプロファイルを指定してください。"
            )
        current = cfg.get("source_profile")
    cred = session.get_credentials()
    if not cred:
        raise NoCredentialsError()
    keys = cred.get_frozen_credentials()
    expiry = getattr(cred, "_expiry_time", None)
    if expiry and expiry.timestamp() <= time.time():
        raise ValueError("一時認証情報が期限切れです。認証元で再ログインしてください。")
    return _signer(spec["region"], keys.access_key, keys.secret_key, keys.token), dict(
        provider=cred.method,
        refreshable=isinstance(cred, RefreshableCredentials),
        credential_expiry=expiry.isoformat() if expiry else None,
    )


class Auth:
    def __init__(self, root):
        self.login = Login(root)
        self.roles = {}

    def resolve(self, spec, *, fresh=False):
        try:
            with self.login.synchronized():
                return self._resolve(spec, fresh)
        except ERRORS as exc:
            raise ValueError(failure(exc)) from None

    def _resolve(self, spec, fresh):
        region = checked_region(spec["region"])
        mode = spec["mode"]
        if mode == "sso":
            data, info = self.login.credentials(spec)
            expires = data["expiration"] / 1000
            if expires <= time.time():
                raise ValueError(
                    "SSO の一時認証情報が失効しました。/aws login で再ログインしてください。"
                )
            signing = _signer(region, data["accessKeyId"], data["secretAccessKey"], data["sessionToken"])
            target = source = _identity(signing)
            info["credential_expiry"] = utc(expires)
            if not re.fullmatch(
                "AWSReservedSSO_" + re.escape(spec["role"]) + r"_[0-9a-fA-F]+", target["role"]
            ):
                raise ValueError("実際の SSO ロールが割り当てと一致しません。送信を保留しました。")
        else:
            signing, info = _profile(spec)
            target = source = _identity(signing)
            if mode == "assume":
                key = (spec["role_arn"], region, source["principal"], source["uid"])
                cached = self.roles.get(key)
                if not fresh and cached and cached[1] > time.time() + 90:
                    signing, expires = cached
                else:
                    data = client(signing, "sts").assume_role(
                        RoleArn=spec["role_arn"], RoleSessionName="Sumiito"
                    )["Credentials"]
                    expires = data["Expiration"].timestamp()
                    if expires <= time.time():
                        raise ValueError("切替先の認証が期限切れです。再認証してください。")
                    signing = _signer(
                        region, data["AccessKeyId"], data["SecretAccessKey"], data["SessionToken"]
                    )
                target = _identity(signing)
                if (
                    target["role"] != spec["role"].split("/")[-1]
                    or target["account"] != spec["account_id"]
                ):
                    raise ValueError("切替先の実際のアカウントまたはロールが一致しません。")
                self.roles[key] = (signing, expires)
                info.update(
                    source_expiry=info.get("credential_expiry"),
                    credential_expiry=utc(expires),
                    refreshable=True,
                )
            elif mode != "direct":
                raise ValueError("権限の選択が必要です。")
        if spec.get("account_id") and target["account"] != spec["account_id"]:
            raise ValueError("実際のアカウントが登録先と異なります。接続設定を再確認してください。")
        return Verified(signing, source, target, region, info)


def source_options():
    try:
        return sorted(boto3.Session().available_profiles)
    except ERRORS:
        return []


def default_region(profile=""):
    """Read local SDK settings only. No credential resolution or network calls here."""
    try:
        region = boto3.Session(profile_name=profile or None).region_name
        if region:
            return checked_region(region)
    except (*ERRORS, ValueError):
        pass
    return "ap-northeast-1"


def summary(status):
    parts = [
        f"認証元 {status['source']}",
        f"送信先 {status['principal']}  {status['region']}",
        "認証方式 " + status["provider"],
        "自動更新 " + ("対応（認証元が有効な間）" if status["refreshable"] else "未対応・不明"),
        "再ログイン 現在不要",
        "ログイン期限 " + (status.get("login_expiry") or "不明"),
        "一時認証情報期限 " + (status.get("credential_expiry") or "不明"),
    ]
    if status.get("access_expiry"):
        parts.append("SSO アクセストークン期限 " + status["access_expiry"])
    if status.get("saved") is False:
        parts.append("安全な保存先なし。メモリ内のみのため別プロセス・再起動後は再ログインが必要です。")
    return "\n".join(parts)
