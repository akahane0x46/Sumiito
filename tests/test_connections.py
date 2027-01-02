"""Offline acceptance cases for the shared authentication and onboarding paths."""

import json
import time
from datetime import UTC, datetime
from threading import Thread
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError

from sumiito import aws_auth as aws
from sumiito import aws_login, bedrock, connections
from sumiito.app import App, Store
from sumiito.cli import Terminal
from sumiito.runtime import Run

REGION = "ap-northeast-1"
AC = "001234567890"
DEV = "000123456789"
MODEL = "amazon.nova-lite-v1:0"
SPEC = dict(
    name="dev",
    region=REGION,
    profile="admin",
    mode="assume",
    account_id=DEV,
    account_name="開発",
    role="team/BedrockRole",
)
REF = dict(start_url="https://d-example.awsapps.com/start", sso_region="us-east-1")
DIRECT = dict(name="home", region=REGION, profile="admin", mode="direct")


def error(code):
    return ClientError({"Error": {"Code": code, "Message": "PRIVATE_SESSION_TOKEN"}}, "Test")


class Cloud:
    def __init__(self):
        self.uid = "one"
        self.role_calls = 0
        self.deny = False
        self.block_catalog = False
        self.credential_error = ""
        self.sessions = []
        self.sent = []
        self.role_name = "BedrockRole"
        self.contract = False
        self.assume_id = DEV
        self.count = 0

    def profile(self, spec):
        if self.credential_error:
            raise error(self.credential_error)
        self.count += 1
        return dict(Account=AC, Arn=f"arn:aws:iam::{AC}:user/admin", UserId=self.uid), dict(
            provider="credential_process", refreshable=True, credential_expiry=None
        )

    def signer(self, region, key, secret, token):
        assert key == "TEMP"
        return dict(
            Account=self.assume_id,
            Arn=f"arn:aws:sts::{self.assume_id}:assumed-role/{self.role_name}/session{self.count}",
            UserId=f"role-id:session{self.count}",
        )

    def client(self, signer, service):
        if service == "sts":
            return SimpleNamespace(get_caller_identity=lambda: signer, assume_role=self.assume)
        if service == "bedrock-runtime":

            def converse(**payload):
                self.sent.append((signer, payload))
                if getattr(self, "unknown", False):
                    raise error("RequestTimeout")
                return dict(
                    output=dict(message={"role": "assistant", "content": [{"text": "回答"}]}),
                    stopReason="end_turn",
                )

            return SimpleNamespace(converse=converse)
        if service == "iam":
            return SimpleNamespace(
                simulate_principal_policy=lambda **kw: dict(
                    EvaluationResults=[
                        dict(EvalResourceName=r, EvalDecision="allowed") for r in kw["ResourceArns"]
                    ]
                )
            )
        assert service == "bedrock"
        return self

    def assume(self, **kw):
        assert kw["RoleArn"].endswith("role/team/BedrockRole")
        self.role_calls += 1
        if self.deny:
            raise error("AccessDenied")
        return dict(
            Credentials=dict(
                AccessKeyId="TEMP",
                SecretAccessKey="SECRET",
                SessionToken="TOKEN",
                Expiration=datetime.fromtimestamp(time.time() + 3600, UTC),
            )
        )

    def list_foundation_models(self, **kw):
        if self.block_catalog:
            raise error("AccessDeniedException")
        return {
            "modelSummaries": [
                {
                    "modelId": MODEL,
                    "modelName": "Nova Lite",
                    "modelArn": f"arn:aws:bedrock:{REGION}::foundation-model/{MODEL}",
                }
            ]
        }

    def list_inference_profiles(self, **kw):
        if self.block_catalog:
            raise error("AccessDeniedException")
        return {"inferenceProfileSummaries": []}

    def get_foundation_model_availability(self, **kw):
        return {"agreementAvailability": {"status": "NOT_AVAILABLE"}} if self.contract else {}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    c = Cloud()
    monkeypatch.setattr(aws, "client", c.client)
    monkeypatch.setattr(aws, "_profile", c.profile)
    monkeypatch.setattr(aws, "_signer", c.signer)
    monkeypatch.setattr(aws_login, "_vault", lambda: None)
    monkeypatch.setattr(aws, "source_options", lambda: [])
    monkeypatch.setattr(aws, "default_region", lambda profile="": REGION)
    monkeypatch.setattr(bedrock, "_session", lambda *_: pytest.fail("SDK fallback"))
    app = App("GUI", Store(tmp_path / "private"))
    app.start()
    yield app, c
    app.close()


def enroll(app, spec=SPEC):
    p = app.dispatch("aws_preview", spec)
    consent = dict(token=p["token"], confirmed=True)
    d = app.dispatch("aws_diagnose", consent)
    assert d["models"]
    app.dispatch("aws_save", consent | dict(allowed=[MODEL]))
    return p


def turn(app, prompt="test", answer=None):
    app.dispatch("send", dict(text=prompt))
    run = app.run
    seen = []
    # Allow for SQLite commits on shared Windows CI disks. The event releases
    # the test as soon as the worker finishes, without a fixed sleep.
    until = time.monotonic() + 30
    while not run.finished.wait(0.015):
        assert time.monotonic() < until
        if run.approval and run.approval["id"] not in seen:
            assert answer is not None, run.approval
            seen.append(run.approval["id"])
            run.answer(seen[-1], answer)
    return run, seen


def test_id_case_no_implicit_direct_and_no_root(world):
    app, c = world
    parsed = aws.normalize(SPEC)
    assert parsed["role_arn"] == "arn:aws:iam::000123456789:role/team/BedrockRole"
    for fields in (
        dict(role=""),
        dict(mode=""),
        dict(role=parsed["role_arn"], account_id=AC),
        dict(account_id="1234"),
    ):
        with pytest.raises(ValueError):
            aws.normalize(SPEC | fields)
    with pytest.raises(ValueError):
        aws.normalize(SPEC | dict(account_id=""), [SPEC, SPEC | dict(account_id=AC)])
    with pytest.raises(ValueError):
        aws.normalize(SPEC | dict(account_id=""))
    with pytest.raises(ValueError, match="ルート"):
        aws._identity(dict(Account=AC, Arn=f"arn:aws:iam::{AC}:root", UserId="root"))
    p = app.dispatch("aws_preview", DIRECT)
    assert AC in p["status"] and "ログイン期限 不明" in p["status"]
    with pytest.raises(ValueError, match="確認"):
        app.dispatch("aws_diagnose", dict(token=p["token"]))
    assert not app.state()["connections"] and not c.sent


def test_shared_selection_defaults_and_first_model(world, tmp_path):
    app, c = world
    enroll(app)
    app.dispatch("update", {"model": MODEL})
    app.dispatch("update", {"model": "auto"})
    old = app.tid
    (tmp_path / ".env").write_text("SUMIITO_AWS_CONNECTION=bad")
    other = App("CLI", app.store)
    other.start()
    assert other.state()["thread"]["connection"] == aws.DEFAULT
    other.dispatch("aws_use", dict(name="dev"))
    assert other.state()["settings"]["allowed"] == [MODEL]
    enroll(other, DIRECT)
    assert other.state()["thread"]["connection"] == "home"
    assert app.state()["thread"]["connection"] == "dev"
    assert app.state()["thread"]["first_model"] == MODEL
    pending = Run(app, "before")
    other.dispatch("settings", dict(allowed=[]))
    pending.check()
    pending._work()
    assert pending.status == "success"
    assert c.sent[-1][0]["Account"] == DEV
    (app.store.path.parent / ".env").write_text("SUMIITO_AWS_CONNECTION=home")
    other.start()
    assert other.state()["thread"]["connection"] == "home"
    other.start(old)
    assert other.state()["thread"]["connection"] == "dev"
    assert other.state()["messages"][-1]["text"].startswith("回答")
    (app.store.path.parent / ".env").write_text("SUMIITO_AWS_CONNECTION=unknown")
    other.start()
    assert turn(other)[0].held
    assert len(c.sent) == 1
    other.close()


def test_denied_switch_never_falls_back_and_requires_explicit_recovery(world):
    app, c = world
    enroll(app)
    enroll(app, DIRECT)
    c.deny = True
    with pytest.raises(ValueError, match="アクセス拒否"):
        app.dispatch("aws_use", {"name": "dev"})
    assert app.state()["thread"]["pending"] == "dev"
    assert turn(app)[0].held and not c.sent
    assert app.state()["held"]["prompt"] == "test"
    c.deny = False
    app.dispatch("aws_use", dict(name="dev"))
    assert turn(app, answer=True)[0].status == "success"
    assert c.sent[-1][0]["Account"] == DEV
    assert len(c.sent[-1][1]["messages"]) == 1
    app.dispatch("aws_disconnect")
    assert turn(app)[0].held and len(c.sent) == 1


def test_principal_change_confirmation_and_no_replay(world):
    app, c = world
    enroll(app)
    assert turn(app)[0].status == "success"
    c.uid = "changed"
    run, seen = turn(app, answer=False)
    assert run.status == "denied" and seen and len(c.sent) == 1
    assert turn(app, answer=True)[1]
    assert turn(app)[0].status == "success"
    c.unknown = True
    run, _ = turn(app)
    assert run.sent and not run.held and not app.state()["held"] and len(c.sent) == 4
    c.unknown = False
    app.dispatch("update", {"model": MODEL})
    app.dispatch("legacy", dict(region="us-east-1"))
    assert turn(app)[0].status == "failed" and len(c.sent) == 4


def test_long_lived_login_short_roles_and_expiry(world, monkeypatch):
    app, c = world
    clock = [time.time()]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    enroll(app)
    before = c.role_calls
    start = clock[0]
    for hour in (0, 8, 11.99, 13, 23):
        clock[0] = start + hour * 3600
        assert turn(app)[0].status == "success"
    assert c.role_calls == before + 4 and len(c.sent) == 5
    for reason in (
        "ExpiredToken",
        "MFATokenRequired",
        "UnauthorizedSSOTokenError",
        "InvalidGrantException",
    ):
        c.credential_error = reason
        run, _ = turn(app, "未送信")
        assert run.held and "PRIVATE_SESSION_TOKEN" not in run.output
        assert len(c.sent) == 5
    c.credential_error = ""
    assert turn(app, "再認証完了")[0].status == "success"
    assert len(c.sent) == 6 and b"PRIVATE_SESSION_TOKEN" not in app.store.path.read_bytes()


def test_assisted_setup_rediagnose_and_minimal_request(world):
    app, c = world
    c.block_catalog = True
    p = app.dispatch("aws_preview", DIRECT)
    args = dict(confirmed=True, token=p["token"])
    result = app.dispatch("aws_diagnose", args)
    assert result["models"] == [] and "bedrock:ListFoundationModels" in result["request"]
    assert "InvokeModel" not in result["request"] and "PRIVATE_SESSION_TOKEN" not in str(result)
    c.block_catalog = False
    c.contract = True
    assert not app.dispatch("aws_diagnose", args)["models"][0]["available"]
    with pytest.raises(ValueError):
        app.dispatch("aws_save", args | dict(allowed=[MODEL]))
    c.contract = False
    app.dispatch("aws_diagnose", args)
    proposal = app.dispatch("aws_policy", args | dict(allowed=[MODEL]))
    assert (
        "bedrock:InvokeModel" in proposal
        and "ListFoundationModels" not in proposal
        and "未確認" in proposal
    )
    assert "bedrock:InvokeModel" not in app.dispatch(
        "aws_policy", args | dict(allowed=[MODEL], simulate=True)
    )
    app.dispatch("aws_save", args | dict(allowed=[MODEL]))
    assert len(app.state()["connections"]) == 1 and not c.sent
    p = app.dispatch("aws_preview", SPEC)
    app.dispatch("aws_cancel", p)
    assert app.state()["thread"]["connection"] == "home" and not c.sent


def test_cli_unconfigured_wizard_and_named_connection(world, monkeypatch, capsys):
    app, c = world
    term = Terminal(app)
    it = iter(["yes"])
    monkeypatch.setattr(term, "read", lambda _: next(it))
    term.command("/aws setup")
    assert app.state()["thread"]["connection"] == "bedrock"
    it = iter(["yes", "1", "yes"])
    term.command(
        '/aws setup dev --profile admin --role team/BedrockRole --account-name "開発 環境" --account-id 000123456789'
    )
    term.command("/aws list 開発")
    term.command("/aws status")
    assert "開発 環境" in capsys.readouterr().out
    assert not c.sent


def test_quick_default_no_listing_shared_by_cli_and_gui(world, monkeypatch):
    app, cloud = world
    app.dispatch("aws_disconnect")
    monkeypatch.setattr(bedrock, "discover", lambda _: pytest.fail("unexpected List call"))
    p = app.dispatch("aws_quick", {"mode": "direct"})
    assert p["spec"]["profile"] == "" and p["spec"]["region"] == REGION
    assert p["allowed"] == [MODEL] and p["can_default"] and not cloud.sent
    assert not app.state()["connections"]
    args = dict(token=p["token"], allowed=p["allowed"], make_default=True)
    with pytest.raises(ValueError, match="確認"):
        app.dispatch("aws_save", args)
    app.dispatch("aws_save", args | dict(confirmed=True))
    cli = App("CLI", app.store)
    cli.start()
    assert cli.state()["thread"]["connection"] == p["spec"]["name"]
    assert cli.state()["settings"]["allowed"] == [MODEL]
    assert not cloud.sent
    assert turn(cli)[0].status == "success"
    assert len(cloud.sent) == 1 and cloud.sent[0][1]["modelId"] == MODEL
    cli.close()


def test_quick_role_confirmation_and_denied_catalog(world, monkeypatch):
    app, cloud = world
    term = Terminal(app)
    role = "arn:aws:iam::000123456789:role/team/BedrockRole"
    cloud.block_catalog = True
    it = iter(["no", "yes"])
    monkeypatch.setattr(term, "read", lambda _: next(it))
    term.command("/aws setup --role " + role)
    assert not app.state()["connections"]
    term.command("/aws setup --role " + role)
    assert app.state()["settings"]["spec"]["role_arn"] == role
    assert not cloud.sent
    assert turn(app)[0].status == "success"
    assert cloud.sent[0][0]["Account"] == DEV
    cloud.deny = True
    with pytest.raises(ValueError, match="アクセス拒否"):
        app.dispatch("aws_quick", dict(mode="assume", role=role))
    assert len(app.state()["connections"]) == 1


def test_regional_fallback_after_list_denial_and_invalid_inputs(world):
    app, c = world
    c.block_catalog = True
    p = app.dispatch("aws_preview", DIRECT)
    consent = dict(token=p["token"], confirmed=True)
    assert not app.dispatch("aws_diagnose", consent)["models"]
    for invalid in [
        "global." + MODEL,
        "apac." + MODEL,
        "arn:aws:bedrock:us-east-1:123456789012:inference-profile/x",
        "amazon.nova-lite-*",
    ]:
        with pytest.raises(ValueError):
            app.dispatch("aws_regional", consent | dict(model=invalid))
    with pytest.raises(ValueError):
        app.dispatch("aws_quick", dict(mode="assume", role=""))
    app.dispatch("aws_regional", consent | dict(model=MODEL))
    app.dispatch("aws_save", consent | dict(allowed=[MODEL]))
    assert not c.sent and app.state()["settings"]["models"][0]["manual"]


def test_quick_respects_env_and_does_not_replace_previous_settings(world, monkeypatch):
    app, c = world
    enroll(app)
    (app.store.path.parent / ".env").write_text("SUMIITO_AWS_CONNECTION=dev")
    monkeypatch.setattr(aws, "default_region", lambda profile: "us-west-2")
    p = app.dispatch("aws_quick", dict(mode="direct", profile="other"))
    assert p["spec"]["region"] == "us-west-2" and not p["can_default"]
    app.dispatch("aws_save", dict(token=p["token"], confirmed=True, allowed=p["allowed"]))
    assert app.state()["thread"]["connection"] == "bedrock"
    app.start()
    assert app.state()["thread"]["connection"] == "dev" and not c.sent


class Portal:
    refreshes = 0

    def register_client(self, **kw):
        return dict(
            clientId="private-client",
            clientSecret="PRIVATE-SECRET",
            clientSecretExpiresAt=time.time() + 90000,
        )

    def start_device_authorization(self, **kw):
        return dict(
            deviceCode="PRIVATE-DEVICE",
            userCode="ABCD",
            verificationUri="https://example.org",
            interval=1,
            expiresIn=300,
        )

    def create_token(self, **kw):
        if kw["grantType"] == "refresh_token":
            self.refreshes += 1
        return dict(accessToken="PRIVATE-ACCESS", refreshToken="PRIVATE-REFRESH", expiresIn=3600)

    def list_accounts(self, **kw):
        row = dict(accountName="開発", accountId=AC if "nextToken" not in kw else DEV)
        return dict(accountList=[row], nextToken=None if "nextToken" in kw else "p2")

    def list_account_roles(self, **kw):
        return dict(
            roleList=[dict(roleName="UseBedrock" if "nextToken" in kw else "First")],
            nextToken=None if "nextToken" in kw else "p2",
        )

    def get_role_credentials(self, **kw):
        assert kw["roleName"] == "UseBedrock" and kw["accountId"] == DEV
        return dict(
            roleCredentials=dict(
                accessKeyId="TEMP",
                secretAccessKey="PRIVATE-SECRET",
                sessionToken="PRIVATE-SESSION",
                expiration=(time.time() + 3600) * 1000,
            )
        )


@pytest.mark.parametrize("persistent", [False, True])
def test_builtin_device_flow_safe_storage_shared_refresh(world, monkeypatch, persistent):
    app, c = world
    service = Portal()

    def get_service(name, region):
        assert region == "us-east-1"
        return service

    monkeypatch.setattr(aws_login, "_service", get_service)
    secrets = {}
    if persistent:
        monkeypatch.setattr(
            aws_login,
            "_vault",
            lambda: SimpleNamespace(
                get_password=lambda s, k: secrets.get(k),
                set_password=lambda s, k, v: secrets.update({k: v}),
            ),
        )
    login = app.dispatch("aws_login", REF)
    assert "PRIVATE" not in str(login)
    app.aws.auth.login.pending[login["ticket"]]["next"] = 0
    result = app.dispatch("aws_poll", login)
    assert result["saved"] == persistent and "PRIVATE" not in str(result)
    assert len(app.dispatch("aws_accounts", REF)) == 2
    assert app.dispatch("aws_roles", REF | dict(account_id=DEV)) == ["First", "UseBedrock"]
    c.role_name = "AWSReservedSSO_UseBedrock_abcd"
    spec = SPEC | REF | dict(profile="", mode="sso", role="UseBedrock")
    enroll(app, spec)
    assert app.state()["settings"]["spec"]["origin"] == "AWS"
    assert "PRIVATE" not in json.dumps(app.state()) and b"PRIVATE" not in app.store.path.read_bytes()
    other = App("CLI", app.store)
    other.start(app.tid)
    start = time.time()
    monkeypatch.setattr(time, "time", lambda: start + 3900)
    results = []
    threads = [
        Thread(target=lambda a: results.append(a.dispatch("aws_status")), args=(a,))
        for a in (app, other)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert (
        len(results) == 2 and service.refreshes == 1 and all("ログイン期限 不明" in r for r in results)
    )
    if not persistent:
        assert "メモリ内" in results[0]
        aws_login._MEMORY.clear()
        with pytest.raises(ValueError, match="未ログイン"):
            other.dispatch("aws_status")
    other.close()


def test_stale_setup_does_not_overwrite_a_new_selection(world):
    app, c = world
    enroll(app)
    second = App("CLI", app.store)
    second.start()
    preview = app.dispatch("aws_preview", SPEC | dict(edit=True))
    consent = dict(token=preview["token"], confirmed=True, allowed=[MODEL])
    app.dispatch("aws_diagnose", consent)
    enroll(second, SPEC | dict(edit=True, region="us-east-1"))
    with pytest.raises(ValueError, match="設定が変更"):
        app.dispatch("aws_save", consent)
    assert app.state()["settings"]["region"] == "us-east-1"
    assert turn(app, answer=False)[0].status == "denied"
    assert not c.sent
    second.close()


def test_wrong_account_and_identity_change_while_confirming(world):
    app, c = world
    initial = app.dispatch("aws_preview", DIRECT)
    c.uid = "changed"
    with pytest.raises(ValueError, match="認証主体"):
        app.dispatch("aws_diagnose", dict(token=initial["token"], confirmed=True))
    c.assume_id = AC
    with pytest.raises(ValueError, match="アカウント"):
        app.dispatch("aws_preview", SPEC)
    assert not app.state()["connections"] and not c.sent


def test_vault_large_record_rotation_and_interrupted_write(tmp_path, monkeypatch):
    stored = {}

    def put(service, key, text):
        assert len(text.encode("utf-16-le")) <= 2560
        if "FAIL" in text:
            raise OSError("unavailable")
        stored[service, key] = text

    vault = SimpleNamespace(
        set_password=put,
        get_password=lambda s, k: stored.get((s, k)),
        delete_password=lambda s, k: stored.pop((s, k)),
    )
    login = aws_login.Login(tmp_path)
    monkeypatch.setattr(aws_login, "_vault", lambda: vault)
    monkeypatch.setattr(aws_login, "sys", SimpleNamespace(platform="win32"))
    key = login.key(REF)
    for size in (4800, 3000):
        record = {"access": "A" * size}
        assert login.save(key, record)
        assert login.load(key) == (record, True)
    assert len(stored) == 4
    assert not login.save(key, {"access": "B" * 1800 + "FAIL"})
    assert len(stored) == 4
    aws_login._MEMORY.pop(key)
    assert login.load(key) == (record, True)


def test_profile_policy_restricts_destinations_and_global_scope(world):
    app, c = world
    verified = app.aws.auth.resolve(aws.normalize(DIRECT))
    entry = bedrock._entry(
        DIRECT,
        dict(
            inferenceProfileId="global." + MODEL,
            inferenceProfileArn=f"arn:aws:bedrock:{REGION}:{AC}:inference-profile/global.{MODEL}",
            models=[dict(modelArn=f"arn:aws:bedrock:us-west-2::foundation-model/{MODEL}")],
            status="ACTIVE",
        ),
        True,
    )
    proposal = connections.policy(DIRECT, verified, [entry], [])
    assert "bedrock:InferenceProfileArn" in proposal
    assert f"arn:aws:bedrock:{REGION}::foundation-model/{MODEL}" in proposal
    assert f"arn:aws:bedrock:::foundation-model/{MODEL}" in proposal
    assert "foundation-model/*" not in proposal and "InvokeModelWithResponseStream" not in proposal
    assert not c.sent
