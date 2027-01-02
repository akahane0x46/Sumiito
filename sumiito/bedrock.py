"""AWS catalog discovery, local model routing, and a bounded Converse tool loop."""

from __future__ import annotations

import re
from collections.abc import Callable
from concurrent.futures import Future, wait
from functools import lru_cache
from threading import Lock, Thread
from time import monotonic

import boto3
from botocore.config import Config
from botocore.credentials import RefreshableCredentials
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError

_AWS_ERRORS = (BotoCoreError, ClientError)
_REGION = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)+-\d+")
STARTER_MODEL = "amazon.nova-lite-v1:0"


def _explain(error: Exception) -> str:
    """Do not put request bodies, service messages, or credentials in local logs."""
    code = type(error).__name__
    if isinstance(error, ClientError):
        code = error.response.get("Error", {}).get("Code", "ClientError")
    if code in {
        "ExpiredToken",
        "ExpiredTokenException",
        "UnauthorizedSSOTokenError",
        "TokenRetrievalError",
    }:
        message = (
            "AWS の認証期限が切れました。再認証後に実行記録を確認してください。自動再実行はしません。"
        )
    elif code == "NoCredentialsError":
        message = "AWS 認証情報がありません。EC2 の IAM ロール、ECS タスクロール、または AWS プロファイルを設定してください。"
    elif code in {"ProfileNotFound", "ConfigParseError", "InvalidConfigError"}:
        message = "AWS プロファイルの設定を確認してください。"
    elif re.search("Credential|AuthFailure|SecurityToken|UnrecognizedClient|Signature|SSOToken", code):
        message = "AWS の認証情報を確認してください。"
    elif re.search("AccessDenied|Unauthorized|NotAuthorized", code):
        operation = getattr(error, "operation_name", "")
        if operation in {"ListFoundationModels", "ListInferenceProfiles"}:
            message = f"モデル一覧の権限（bedrock:{operation}）がありません。AWS 接続の簡単設定または /aws setup で一覧を使わずに設定できます。"
        elif operation == "Converse":
            message = "Bedrock の推論が拒否されました。使用中の権限の bedrock:InvokeModel、対象モデルと提供元の利用条件を確認してください。"
        else:
            message = "AWS の権限が不足しています。IAM とモデルへのアクセスを確認してください。"
    elif re.search("Throttl|Quota|LimitExceeded|TooManyRequests", code):
        message = "Bedrock の利用上限に達しました。"
    elif re.search("Validation|InvalidParameter|ResourceNotFound", code):
        message = "モデル、呼び出し先、Converse 対応、ツール仕様や入力の長さを確認してください。"
    elif re.search("Timeout|Connection|Endpoint|HTTP|ServiceUnavailable|Proxy|SSL", code):
        message = "AWS との通信に失敗しました。送信済みの処理は結果不明です。"
    else:
        message = "Bedrock の呼び出しに失敗しました。"
    return f"{message} ({code})"


_session_lock = Lock()


@lru_cache(maxsize=4)
def _session(profile: str, region: str):
    """The SDK retains refreshable role credentials in memory for this process."""
    if not _REGION.fullmatch(region):
        raise ValueError("AWS リージョンを指定してください。例 ap-northeast-1")
    return boto3.Session(profile_name=profile or None, region_name=region)


def auth_status(settings: dict) -> str:
    """Only disclose the provider and refresh support. Never print credential fields."""
    try:
        with _session_lock:
            _session.cache_clear()
            credentials = _session(settings["profile"], settings["region"]).get_credentials()
            if not credentials:
                raise NoCredentialsError()
            credentials.get_frozen_credentials()
            provider = credentials.method
            refreshable = isinstance(credentials, RefreshableCredentials)
    except _AWS_ERRORS as error:
        raise RuntimeError(_explain(error)) from None
    except (KeyError, OSError, RuntimeError, ValueError) as error:
        raise RuntimeError(
            "AWS 認証元を確認できません。プロファイルと認証ヘルパーを確認してください。"
        ) from error
    labels = {
        "iam-role": "EC2 インスタンスロール",
        "container-role": "コンテナのタスクロール",
        "custom-process": "credential_process",
        "sso": "IAM Identity Center",
        "env": "環境変数",
        "shared-credentials-file": "共有認証情報ファイル",
        "assume-role": "AssumeRole",
    }
    note = (
        "SDK による自動更新に対応（認証元が有効な間）"
        if refreshable
        else "有効期限がある場合は認証元を更新して再起動してください"
    )
    return f"{labels.get(provider, provider)}　{note}。Bedrock の利用権限は未確認です。"


def _client(settings: dict, service: str):
    if "_signing" in settings:
        from .aws_auth import client

        return client(settings["_signing"](), service)
    with _session_lock:
        session = _session(settings.get("profile", ""), settings["region"])
        return session.client(
            service,
            config=Config(
                connect_timeout=5,
                read_timeout=120 if service == "bedrock-runtime" else 8,
                retries={"total_max_attempts": 1},
                ignore_configured_endpoint_urls=True,
            ),
        )


def _capabilities(model_id: str) -> tuple[bool, bool, int]:
    # ListFoundationModels has no Converse, tool, or context fields. Only enable
    # known families and use conservative *routing budgets* rather than exact limits.
    name = model_id.lower()
    if re.search(r"anthropic\.claude-(?:3|haiku|sonnet|opus|mythos|fable)", name):
        return True, True, 180_000
    if re.search(r"amazon\.nova-(?:\d+(?:\.\d+)?-)?(?:micro|lite|pro|premier)", name):
        return True, True, 100_000
    if re.search(r"cohere\.command-r|mistral\.mistral-large|meta\.llama(?:3-[123]|4-)", name):
        return True, True, 24_000
    if re.search(r"amazon\.titan-text|anthropic\.claude-v2|mistral\.mixtral|meta\.llama3-", name):
        return True, False, 4_096
    return False, False, 0


def _entry(settings: dict, info: dict, profile: bool) -> dict:
    region = settings["region"]
    if profile:
        identity = info["inferenceProfileId"]
        name = info.get("inferenceProfileName", identity)
        arns = [item["modelArn"] for item in info.get("models", [])]
        underlying = arns[0].rsplit("/", 1)[-1] if arns else identity
        regions = sorted({arn.split(":")[3] for arn in arns if arn.count(":") >= 5})
        cross = regions != [region] or identity.startswith("global.")
        active = info.get("status") == "ACTIVE"
        status = "推論プロファイル・推論未確認" if active else "推論プロファイルが無効です"
    else:
        identity = underlying = info["modelId"]
        name = info.get("modelName", identity)
        regions, cross = [region], False
        active = "ON_DEMAND" in info.get("inferenceTypesSupported", ["ON_DEMAND"])
        status = "利用状態未確認" if active else "直接呼び出し不可・推論プロファイル等が必要です"
    chat, tools, context = _capabilities(underlying)
    if not chat:
        status += "・Converse 対応未確認のため対象外"
    return {
        "id": identity,
        "name": name,
        "provider": info.get("providerName") or underlying.split(".")[0],
        "region": region,
        "profile": settings.get("profile", ""),
        "regions": regions,
        "cross": cross,
        "chat": chat,
        "tools": tools,
        "context": context,
        "available": None if active else False,
        "status": status,
        "kind": "profile" if profile else "foundation",
        "arn": info.get("inferenceProfileArn" if profile else "modelArn", ""),
        "targets": arns if profile else [],
    }


def regional_model(spec, model_id):
    """Build a single, explicitly confirmed regional candidate without catalog permissions."""
    # Profile IDs, arbitrary ARNs and wildcard resources require the discovery flow.
    if (
        not isinstance(model_id, str)
        or not re.fullmatch(
            r"(?:amazon|anthropic|cohere|meta|mistral)\.[a-z0-9][a-z0-9.-]{0,120}(?::[0-9]+)?", model_id
        )
        or not _capabilities(model_id)[0]
    ):
        raise ValueError(
            "対応する基盤モデル ID を指定してください。推論プロファイルは詳細設定で選択します。"
        )
    entry = _entry(spec, dict(modelId=model_id), False)
    if model_id == STARTER_MODEL:
        entry["name"] = "Amazon Nova Lite"
    entry.update(manual=True, status="一覧取得なし・リージョン対応と推論権限は未確認")
    return entry


def _availability(client, entry: dict) -> None:
    state = client.get_foundation_model_availability(modelId=entry["id"])
    checks = (
        ("認可を確認", state.get("authorizationStatus"), "AUTHORIZED"),
        ("利用権・提供元の初回手続きを確認", state.get("entitlementAvailability"), "AVAILABLE"),
        ("リージョンの対応を確認", state.get("regionAvailability"), "AVAILABLE"),
        (
            "契約・提供元の初回手続きを確認",
            state.get("agreementAvailability", {}).get("status"),
            "AVAILABLE",
        ),
    )
    failures = [f"{key} {value}" for key, value, ok in checks if value and value != ok]
    if failures:
        entry.update(available=False, status=" / ".join(failures))
    elif all(value for _, value, _ in checks):
        entry.update(available=True, status="利用条件確認済み・推論未確認")


def discover(settings: dict) -> list[dict]:
    """Explicit catalog refresh. Never run inference or start a subscription here."""
    try:
        client = _client(settings, "bedrock")
    except _AWS_ERRORS as error:
        raise RuntimeError(_explain(error)) from None
    entries, warnings = [], []
    try:
        reply = client.list_foundation_models(byOutputModality="TEXT")
        entries.extend(_entry(settings, item, False) for item in reply["modelSummaries"])
    except _AWS_ERRORS as error:
        warnings.append("基盤モデル一覧 " + _explain(error))
    try:
        params = {}
        while True:
            page = client.list_inference_profiles(**params)
            entries.extend(_entry(settings, item, True) for item in page["inferenceProfileSummaries"])
            if not page.get("nextToken"):
                break
            params = {"nextToken": page["nextToken"]}
    except _AWS_ERRORS as error:
        warnings.append("推論プロファイル一覧 " + _explain(error))

    # Availability is a separate API with its own quota. Prioritize opted-in IDs
    # and bound extra GETs so discovery still works with list-only permissions.
    deadline = monotonic() + 6
    allowed = set(settings.get("allowed", []))
    candidates = [
        e for e in entries if e["kind"] == "foundation" and e["chat"] and e["available"] is None
    ]
    for entry in sorted(candidates, key=lambda e: e["id"] not in allowed)[:24]:
        if monotonic() >= deadline or not hasattr(client, "get_foundation_model_availability"):
            break
        try:
            _availability(client, entry)
        except _AWS_ERRORS as error:
            entry["status"] = "利用状態未確認・" + _explain(error)
            if (
                not isinstance(error, ClientError)
                or error.response["Error"]["Code"] != "ValidationException"
            ):
                break
    if "_warnings" in settings:
        settings["_warnings"].extend(warnings)
    if warnings:
        if not entries:
            raise RuntimeError(" / ".join(warnings))
        entries[0]["status"] += " / " + " / ".join(warnings)
    # A partial catalog response must not remove an explicitly selected direct model.
    for entry in settings.get("models", []):
        if entry.get("manual") and not any(m["id"] == entry["id"] for m in entries):
            entries.append(regional_model(settings, entry["id"]))
    return entries


def select(
    settings: dict, fixed: str, prompt: str, needs_tools: bool, context_size: int
) -> tuple[dict, str]:
    """Choose locally once, preserving a pinned destination on every turn."""
    auto = fixed in ("", "auto", None)
    allowed = set(settings.get("allowed", []))
    models = [
        m for m in settings.get("models", []) if (m["id"] in allowed if auto else m["id"] == fixed)
    ]
    if not models:
        if auto:
            raise ValueError(
                "自動選定の候補がありません。モデル一覧を更新し、使用を許可する候補を選んでください。"
            )
        raise ValueError(f"固定モデル {fixed} が一覧にありません。設定を確認してください。")
    candidates, reasons = [], []
    for model in models:
        if any(model.get(k, settings.get(k, "")) != settings.get(k, "") for k in ("region", "profile")):
            reasons.append("AWS 設定が変更されました。モデル一覧を更新してください")
        elif model.get("cross") and not settings.get("cross"):
            reasons.append("クロスリージョン推論が許可されていません")
        elif model.get("available") is False:
            reasons.append(model.get("status") or "モデルは利用できません")
        elif not model.get("chat"):
            reasons.append("Converse に未対応または対応未確認です")
        elif needs_tools and not model.get("tools"):
            reasons.append("必要なツールに対応していません")
        elif context_size > model.get("context", 0):
            reasons.append("文脈が選定上限を超えています")
        else:
            candidates.append(model)
    if not candidates:
        label = "許可された候補" if auto else f"固定モデル {fixed}"
        raise ValueError(
            f"{label} を使えません。{' / '.join(dict.fromkeys(reasons))}。モデル設定を確認してください。"
        )
    if not auto:
        return candidates[0], "スレッドに固定したモデル"

    coding = re.search(
        r"コード|ファイル|リポジトリ|実装|修正|デバッグ|テスト|[.]py\b|code|debug|refactor",
        prompt,
        re.IGNORECASE,
    )
    light = len(prompt) <= 240 and not needs_tools and not coding
    if coding:
        preferred, reason = r"coder|code|sonnet|opus|nova-pro", "コード分析向けを優先"
    elif light:
        preferred, reason = r"micro|lite|haiku|mini|small", "短い入力に軽量モデルを優先"
    else:
        preferred, reason = r"pro|sonnet|opus|large", "複雑な依頼に分析向けを優先"

    def rank(model: dict) -> tuple:
        name = model["id"] + " " + model.get("name", "")
        return (
            not bool(re.search(preferred, name, re.IGNORECASE)),
            bool(model.get("cross")),
            model.get("available") is None,
        )

    chosen = min(candidates, key=rank)
    if rank(chosen)[0]:
        reason = "文脈上限と必要機能が合う候補を選択"
    return chosen, "自動選定・" + ("ツール対応・" if needs_tools else "") + reason


def _interruptible(call: Callable, check: Callable[[], None]):
    """Return control promptly on stop even during a blocking SDK socket read.

    A sent request may still be billed. Only the caller can act on a response,
    so a late reply can never request a tool or update a deleted thread.
    """
    check()
    future = Future()

    def worker():
        try:
            future.set_result(call())
        except Exception as exc:  # noqa: BLE001 - re-raised by future.result() on the caller's thread
            future.set_exception(exc)

    Thread(target=worker, daemon=True, name="sumiito-bedrock").start()
    while not wait([future], timeout=0.1).done:
        check()
    check()
    try:
        return future.result()
    except _AWS_ERRORS as error:
        raise RuntimeError(_explain(error)) from None


def converse(
    settings: dict,
    model: dict,
    system: str,
    messages: list[dict],
    specs: dict[str, dict],
    invoke: Callable[[str, dict], dict],
    check: Callable[[], None],
    usage: Callable[[dict], None],
) -> str:
    history = list(messages)
    params = {"modelId": model["id"], "system": [{"text": system}]}
    enabled = specs if model.get("tools") else {}
    if enabled:
        params["toolConfig"] = {"tools": [{"toolSpec": spec} for spec in enabled.values()]}
    seen = set()
    while True:
        client = _interruptible(lambda: _client(settings, "bedrock-runtime"), check)
        check()
        if "_sent" in settings:
            settings["_sent"]()
        response = _interruptible(lambda: client.converse(messages=list(history), **params), check)
        usage(response.get("usage") or {})
        message = response.get("output", {}).get("message", {})
        blocks = message.get("content", [])
        reason = response.get("stopReason")
        if reason != "tool_use":
            answer = "\n".join(item["text"] for item in blocks if "text" in item)
            if not answer or reason not in {"end_turn", "stop_sequence", "max_tokens", None}:
                raise RuntimeError(f"Bedrock の応答が完了しませんでした ({reason})。")
            if reason == "max_tokens":
                answer += "\n[出力上限に達したため、途中までの回答です]"
            return answer

        requests = [block["toolUse"] for block in blocks if "toolUse" in block]
        if not requests or len(seen) + len(requests) > 16:
            raise RuntimeError("ツール要求が空か、呼び出し上限の 16 回を超えました。")
        results = []
        for request in requests:
            check()
            name, args, uid = request.get("name"), request.get("input"), request.get("toolUseId")
            if not isinstance(uid, str) or not uid or uid in seen:
                raise ValueError("モデルのツール要求 ID が不正か重複しています。再実行しません。")
            if not isinstance(name, str) or name not in enabled or not isinstance(args, dict):
                raise ValueError("無効なツールまたは引数が指定されました。")
            seen.add(uid)
            output = invoke(name, args)
            check()
            results.append(
                {"toolResult": {"toolUseId": uid, "content": [{"text": output["text"] or "(空)"}]}}
            )
        history.extend([message, {"role": "user", "content": results}])
