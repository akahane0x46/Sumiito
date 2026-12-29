"""Portable workflow execution, validation, and side-effect boundaries."""

import json
from unittest.mock import Mock

import pytest

from sumiito import agents


def block(key, kind, **config):
    return {"id": key, "type": kind, "x": 0, "y": 100, "config": config}


def test_flow():
    """Exercise the branch associated with a failing test, then a successful rerun."""
    graph = commands()
    for code in (1, 0):
        invoke = Mock(return_value={"text": "pytest", "exit_code": code})
        trace = []
        answer = evaluate(graph, invoke=invoke, event=lambda *args, trace=trace: trace.append(args))
        assert answer == ("失敗 1 pytest" if code else "成功 0")
        assert ("block", "success", f"branch (condition) → {'no' if code else 'yes'}") in trace
        invoke.assert_called_once_with("command", {"argv": ["pytest", "tests/a b.py"]})


def commands():
    graph = agents.builtins()["coding"]
    graph["nodes"] = [
        block("start", "input"),
        block("step", "command", argv=["pytest", "{{input}}"]),
        block("branch", "condition", test="success"),
        block("yes", "output", text="成功 {{exit_code}}"),
        block("no", "output", text="失敗 {{exit_code}} {{result}}"),
    ]
    graph["edges"] = [
        {"source": "start", "target": "step"},
        {"source": "step", "target": "branch"},
        {"source": "branch", "target": "yes", "branch": "yes"},
        {"source": "branch", "target": "no", "branch": "no"},
    ]
    return graph


def evaluate(graph, **overrides):
    def forbidden(*args):
        pytest.fail(f"Unexpected side effect {args}")

    options = {
        "llm": forbidden,
        "invoke": forbidden,
        "approve": forbidden,
        "check": lambda: None,
        "event": lambda *_: None,
    }
    return agents.run(graph, "tests/a b.py", **(options | overrides))


def test_builtins_are_independent_and_select_tools_via_llm():
    baseline = agents.builtins()
    assert list(baseline) == ["research", "coding"]
    assert "edit_file" not in baseline["research"]["tools"]
    for graph in baseline.values():
        llm = Mock(return_value="回答")
        assert evaluate(graph, llm=llm) == "回答"
        llm.assert_called_once_with("tests/a b.py")
        graph["tools"].clear()
        assert agents.builtins()[graph["id"]]["tools"]


@pytest.mark.parametrize("example", ["research", "coding"])
def test_dry_runs_never_call_model(example):
    assert evaluate(agents.builtins()[example], dry=True) == "[模擬応答]"


def test_dry_runs_never_call_tools_or_ask_for_permission():
    graph = commands()
    graph["nodes"].append(block("ask", "confirm", text="試験しますか"))
    graph["edges"][0]["target"] = "ask"
    graph["edges"].append({"source": "ask", "target": "step"})
    assert evaluate(graph, dry=True) == "成功 0"
    with pytest.raises(PermissionError):
        evaluate(graph, approve=lambda *_: False)


def test_mcp_requires_mapping_and_gives_single_pass_substitution():
    graph = agents.builtins()["research"]
    graph["tools"].append("docs__query")
    graph["nodes"][1] = block("ask", "tool", name="docs__query", args={"terms": ["{{input}}"]})
    graph["nodes"][2]["config"] = {"text": "参照先 {{result}}"}
    graph = json.loads(json.dumps(graph))
    agents.validate(graph)
    with pytest.raises(ValueError, match="docs__query"):
        agents.validate(graph, known_tools=["web_search", "fetch_page"])
    agents.validate(graph, known_tools=graph["tools"])
    invoke = Mock(return_value={"text": "{{input}}"})
    assert evaluate(graph, invoke=invoke) == "参照先 {{input}}"
    invoke.assert_called_once_with("docs__query", {"terms": ["tests/a b.py"]})


def test_role_instructions_and_templates():
    graph = agents.builtins()["research"]
    graph["nodes"].append(block("prep", "instruction", text="失敗理由を調べる"))
    graph["edges"][0]["target"] = "prep"
    graph["edges"].append({"source": "prep", "target": "ask"})
    graph["nodes"][1]["config"] = {"text": "対象 {{result}}"}
    assert evaluate(graph, llm=lambda value: value) == "対象 tests/a b.py\n失敗理由を調べる"


def test_snapshot_resists_mid_run_edit():
    graph = commands()

    def edit(*_):
        graph["nodes"].clear()
        return {"text": "失敗", "exit_code": 1}

    assert evaluate(graph, invoke=edit) == "失敗 1 失敗"


@pytest.mark.parametrize(
    "value",
    (
        "C:\\Users\\me\\file",
        "/home/alice/notes",
        "--path=/opt/file",
        "\\\\network\\secret",
        "--password",
        "AWS_SECRET_ACCESS_KEY=example",
        "Bearer example",
        "https://u:p@example.org/",
    ),
)
def test_portable_definition_rejects_local_data(value):
    graph = commands()
    graph["nodes"][1]["config"]["argv"].append(value)
    with pytest.raises(ValueError, match="認証情報|絶対パス"):
        agents.validate(graph)


def test_urls_are_not_absolute_paths():
    graph = agents.builtins()["research"]
    graph["nodes"][1] = block("ask", "tool", name="fetch_page", args={"url": "https://example.org/path"})
    agents.validate(graph)


@pytest.mark.parametrize(
    "change",
    [
        lambda g: g.update(schema=True),
        lambda g: g.update(approval=True),
        lambda g: g.update(history=["他の会話"]),
        lambda g: g.update(tools=["read_file"]),
        lambda g: g["nodes"][1].update(type="run_shell"),
        lambda g: g["nodes"][1].update(config={}),
        lambda g: g["nodes"][1].update(config={"argv": "pytest"}),
        lambda g: g["nodes"][1].update(config={"argv": [0]}),
        lambda g: g["nodes"][1].update(type="llm", config={}),
        lambda g: g["nodes"][2].update(config={"test": "contains"}),
        lambda g: g["nodes"][2].update(x="wrong"),
        lambda g: g["nodes"].append(block("unused", "output")),
        lambda g: g["nodes"].append(block("step", "output")),
        lambda g: g["edges"][2].update(target="step"),
        lambda g: g["edges"][2].update(target="missing"),
        lambda g: g["edges"][2].update(branch="no"),
        lambda g: g["edges"].pop(),
    ],
)
def test_invalid_graph_never_runs(change):
    graph = commands()
    change(graph)
    with pytest.raises(ValueError):
        evaluate(graph)


def test_expansion_limit():
    graph = agents.builtins()["research"]
    graph["nodes"][2]["config"] = {"text": "{{result}}" * 200}
    with pytest.raises(ValueError, match="大きすぎます"):
        evaluate(graph, llm=lambda _: "x" * 10_000)


@pytest.mark.parametrize("name", ["coding", "research"])
def test_default_reinvestigation_preserves_prompt_and_stops(name):
    graph = agents.builtins()[name]
    llm = Mock(side_effect=["[[再調査]] 参照先の調査", "[[再調査]] 呼び出し元の確認", "回答"])
    assert evaluate(graph, llm=llm) == "回答"
    assert "参照先の調査" in llm.call_args_list[1].args[0]
    assert "tests/a b.py" in llm.call_args_list[2].args[0]
    assert "3 回目" in llm.call_args_list[2].args[0]
    llm = Mock(return_value="[[再調査]] 未確定")
    assert "上限" in evaluate(graph, llm=llm)
    assert llm.call_count == 3


def test_repeat_mcp_and_branch():
    graph = agents.builtins()["coding"]
    graph["tools"].append("docs__query")
    graph["nodes"][1] = block("ask", "tool", name="docs__query", args={"page": "{{iteration}}"})
    invoke = Mock(side_effect=[{"text": "[[再調査]] more"}, {"text": "found"}])
    assert evaluate(graph, invoke=invoke) == "found"
    assert [call.args[1]["page"] for call in invoke.call_args_list] == ["1", "2"]
    denied = Mock(side_effect=PermissionError("拒否"))
    with pytest.raises(PermissionError):
        evaluate(graph, invoke=denied)
    assert denied.call_count == 1
    assert "模擬実行" in evaluate(graph, dry=True)


@pytest.mark.parametrize("limit", [0, 11, 1.2, True, "2"])
def test_loop_bound_validation(limit):
    graph = agents.builtins()["coding"]
    next(n for n in graph["nodes"] if n["type"] == "repeat")["config"]["limit"] = limit
    with pytest.raises(ValueError):
        agents.validate(graph)
