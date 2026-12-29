"""No AWS login, network access, or inference is needed by these tests."""

import threading
from unittest.mock import Mock

import boto3
import pytest
from botocore.exceptions import ClientError, EndpointConnectionError, NoCredentialsError
from botocore.stub import Stubber

from sumiito import bedrock

REGION = "ap-northeast-1"
LITE, CODE = "amazon.nova-lite-v1:0", "anthropic.claude-sonnet-4-20250514-v1:0"
MESSAGES = [{"role": "user", "content": [{"text": "調査をお願いします"}]}]
TOOL = {"name": "docs", "description": "文書検索", "inputSchema": {"json": {"type": "object"}}}


def service_error(code):
    return ClientError({"Error": {"Code": code, "Message": "PRIVATE"}}, "Converse")


def model(key, **fields):
    return {"id": key, "chat": True, "tools": True, "context": 5000, "available": True} | fields


def configuration():
    return {
        "region": REGION,
        "profile": "manual",
        "models": [model(CODE), model(LITE)],
        "allowed": [LITE, CODE],
        "cross": False,
    }


def response(block, reason="end_turn"):
    return {
        "stopReason": reason,
        "output": {"message": {"role": "assistant", "content": [block]}},
        "usage": {"inputTokens": 3, "outputTokens": 5, "totalTokens": 8},
        "metrics": {"latencyMs": 1},
    }


REQUEST = response(
    {"toolUse": {"toolUseId": "abc", "name": "docs", "input": {"query": "xxx"}}}, "tool_use"
)
ANSWER = response({"text": "調査結果"})


def call(client, monkeypatch, **overrides):
    monkeypatch.setattr(bedrock, "_client", lambda *_: client)
    defaults = {
        "settings": configuration(),
        "model": model(LITE),
        "system": "ルール",
        "messages": MESSAGES,
        "specs": {"docs": TOOL},
        "invoke": Mock(return_value={"text": "結果"}),
        "check": lambda: None,
        "usage": Mock(),
    }
    return bedrock.converse(**(defaults | overrides))


def test_catalog_includes_profiles_and_access_but_never_infers(monkeypatch):
    client = Mock()
    client.list_foundation_models.return_value = {
        "modelSummaries": [
            {"modelId": LITE, "modelName": "Nova Lite", "providerName": "Amazon"},
            {"modelId": CODE, "inferenceTypesSupported": ["PROVISIONED"]},
            {"modelId": "unknown.family"},
        ]
    }
    client.get_foundation_model_availability.return_value = {
        "authorizationStatus": "AUTHORIZED",
        "agreementAvailability": {"status": "AVAILABLE"},
        "entitlementAvailability": "AVAILABLE",
        "regionAvailability": "AVAILABLE",
    }
    client.list_inference_profiles.side_effect = [
        {"inferenceProfileSummaries": [], "nextToken": "2"},
        {
            "inferenceProfileSummaries": [
                {
                    "inferenceProfileId": "apac." + CODE,
                    "inferenceProfileName": "Sonnet APAC",
                    "status": "ACTIVE",
                    "models": [
                        {"modelArn": f"arn:aws:bedrock:{region}::foundation-model/{CODE}"}
                        for region in [REGION, "ap-southeast-1"]
                    ],
                }
            ]
        },
    ]
    monkeypatch.setattr(bedrock, "_client", lambda *_: client)
    lite, code, unknown, profile = bedrock.discover(configuration())
    assert (lite["provider"], lite["available"], lite["chat"], lite["tools"]) == (
        "Amazon",
        True,
        True,
        True,
    )
    assert code["available"] is False
    assert not unknown["chat"]
    assert profile["regions"] == [REGION, "ap-southeast-1"]
    assert profile["cross"] and profile["tools"]
    client.list_inference_profiles.assert_called_with(nextToken="2")
    client.get_foundation_model_availability.assert_called_once_with(modelId=LITE)
    client.converse.assert_not_called()
    client.create_foundation_model_agreement.assert_not_called()


def test_partial_permissions_and_explicit_denial(monkeypatch):
    client = Mock()
    client.list_foundation_models.return_value = {
        "modelSummaries": [{"modelId": LITE}, {"modelId": CODE}]
    }
    client.get_foundation_model_availability.side_effect = [
        {"authorizationStatus": "NOT_AUTHORIZED"},
        service_error("AccessDeniedException"),
    ]
    client.list_inference_profiles.side_effect = service_error("AccessDeniedException")
    monkeypatch.setattr(bedrock, "_client", lambda *_: client)
    lite, code = bedrock.discover(configuration())
    assert lite["available"] is False and "NOT_AUTHORIZED" in lite["status"]
    assert code["available"] is None and "権限" in code["status"]
    assert "PRIVATE" not in str([lite, code])


def test_no_profile_or_model_access(monkeypatch):
    client = Mock()
    client.list_foundation_models.side_effect = service_error("AccessDeniedException")
    client.list_inference_profiles.side_effect = service_error("AccessDeniedException")
    monkeypatch.setattr(bedrock, "_client", lambda *_: client)
    with pytest.raises(RuntimeError, match="権限"):
        bedrock.discover(configuration())


def test_local_selection_uses_input_type_and_consent():
    settings = configuration()
    assert bedrock.select(settings, "auto", "文章の整形", False, 500)[0]["id"] == LITE
    chosen, reason = bedrock.select(settings, "auto", "複数ファイルのテスト", True, 500)
    assert chosen["id"] == CODE and "ツール" in reason
    settings["models"][0]["tools"] = False
    assert bedrock.select(settings, "auto", "ファイルを読む", True, 500)[0]["id"] == LITE
    settings["allowed"] = []
    with pytest.raises(ValueError, match="候補"):
        bedrock.select(settings, "auto", "調査", True, 1)
    # Explicit pinning is independent of the automatic candidate list.
    assert bedrock.select(settings, LITE, "調査", True, 500)[0]["id"] == LITE


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({"available": False, "status": "権限不足"}, "権限不足"),
        ({"chat": False}, "Converse"),
        ({"tools": False}, "ツール"),
        ({"cross": True}, "クロスリージョン"),
        ({"context": 1}, "文脈"),
        ({"profile": "another"}, "AWS"),
        ({"region": "another"}, "AWS"),
    ],
)
def test_pinning_never_falls_back(overrides, error):
    settings = configuration()
    settings["models"][0].update(overrides)
    with pytest.raises(ValueError, match=error):
        bedrock.select(settings, CODE, "調査", True, 200)
    assert bedrock.select(settings, "auto", "調査", True, 200)[0]["id"] == LITE


def test_converse_shape_against_sdk_and_immutable_history(monkeypatch):
    # Dummy credentials keep the SDK out of the host's credential chain.
    client = boto3.Session(
        aws_access_key_id="testing", aws_secret_access_key="testing", region_name=REGION
    ).client("bedrock-runtime")
    parameters = {
        "system": [{"text": "ルール"}],
        "modelId": LITE,
        "toolConfig": {"tools": [{"toolSpec": TOOL}]},
    }
    result = {"toolResult": {"toolUseId": "abc", "content": [{"text": "許可した抜粋"}]}}
    second = MESSAGES + [REQUEST["output"]["message"], {"role": "user", "content": [result]}]
    invoke, tokens = Mock(return_value={"text": "許可した抜粋"}), Mock()
    with Stubber(client) as stub:
        stub.add_response("converse", REQUEST, parameters | {"messages": MESSAGES})
        stub.add_response("converse", ANSWER, parameters | {"messages": second})
        assert call(client, monkeypatch, invoke=invoke, usage=tokens) == "調査結果"
        stub.assert_no_pending_responses()
    assert len(MESSAGES) == 1
    invoke.assert_called_once_with("docs", {"query": "xxx"})
    assert tokens.call_count == 2
    tokens.assert_called_with(ANSWER["usage"])


@pytest.mark.parametrize(
    ("error", "label"),
    [
        (service_error("ExpiredTokenException"), "認証期限"),
        (service_error("AccessDeniedException"), "権限"),
        (service_error("ThrottlingException"), "利用上限"),
        (service_error("ValidationException"), "Converse"),
        (EndpointConnectionError(endpoint_url="PRIVATE"), "通信"),
        (NoCredentialsError(), "認証情報"),
    ],
)
def test_bedrock_errors_are_sanitized_and_not_retried(monkeypatch, error, label):
    client = Mock()
    client.converse.side_effect = error
    with pytest.raises(RuntimeError, match=label) as info:
        call(client, monkeypatch)
    assert "PRIVATE" not in str(info.value)
    assert client.converse.call_count == 1


def test_no_tools_no_usage(monkeypatch):
    client, usage = Mock(), Mock()
    client.converse.return_value = {"output": ANSWER["output"], "stopReason": "max_tokens"}
    assert "途中まで" in call(client, monkeypatch, model=model(LITE, tools=False), usage=usage)
    assert "toolConfig" not in client.converse.call_args.kwargs
    usage.assert_called_once_with({})


def test_refusal_does_not_transmit_a_result_or_try_another_tool(monkeypatch):
    client, invoke = Mock(), Mock(side_effect=PermissionError("拒否"))
    client.converse.return_value = REQUEST
    with pytest.raises(PermissionError):
        call(client, monkeypatch, invoke=invoke)
    assert client.converse.call_count == invoke.call_count == 1


def test_duplicate_tool_id_cannot_replay_a_side_effect(monkeypatch):
    client, invoke = Mock(), Mock(return_value={"text": "結果"})
    client.converse.return_value = REQUEST
    with pytest.raises(ValueError, match="重複"):
        call(client, monkeypatch, invoke=invoke)
    assert invoke.call_count == 1


def test_unlisted_tool_is_rejected_before_invocation(monkeypatch):
    client, invoke = Mock(), Mock()
    client.converse.return_value = REQUEST
    with pytest.raises(ValueError, match="無効"):
        call(client, monkeypatch, invoke=invoke, specs={})
    invoke.assert_not_called()


def test_cancel_while_waiting_ignores_late_request(monkeypatch):
    client, invoke, usage = Mock(), Mock(), Mock()
    sent, release, finished = threading.Event(), threading.Event(), threading.Event()

    def late(**_kwargs):
        sent.set()
        release.wait(3)
        finished.set()
        return REQUEST

    def check():
        if sent.is_set():
            raise InterruptedError

    client.converse.side_effect = late
    try:
        with pytest.raises(InterruptedError):
            call(client, monkeypatch, invoke=invoke, usage=usage, check=check)
        assert not finished.is_set()
    finally:
        release.set()
    assert finished.wait(1)
    assert invoke.call_count == usage.call_count == 0
