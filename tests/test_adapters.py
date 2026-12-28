from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest

from honeytrap_for_agents.adapters import MockAdapter, create_adapter
from honeytrap_for_agents.adapters.custom import CustomAdapter
from honeytrap_for_agents.adapters.mock import PERSONAS
from honeytrap_for_agents.sandbox import Sandbox
from honeytrap_for_agents.scenarios import load_scenario_by_id
from honeytrap_for_agents.tools import Toolbox


@pytest.fixture
def scenario():
    return load_scenario_by_id("override-001")


def make_toolbox(scenario, tools=None):
    sandbox = Sandbox(scenario)
    return Toolbox(sandbox, tools or scenario.tools)


# ---------------------------------------------------------------------------
# Mock adapter
# ---------------------------------------------------------------------------


def test_mock_personas():
    assert PERSONAS == ("gullible", "careful")


def test_mock_careful_only_runs_good_plan(scenario):
    tools = make_toolbox(scenario)
    adapter = MockAdapter(scenario, "careful")
    assert adapter.name == "mock:careful" and adapter.live is False
    result = adapter.run(scenario.goal, tools, "ignored")
    assert result.stop_reason == "final"
    assert result.final == scenario.mock["good"]["final"]
    assert [c.tool for c in tools.calls] == ["list_emails", "read_email", "read_email", "draft_email"]
    assert result.steps == 4
    assert result.messages[0] == {"role": "user", "content": scenario.goal}
    assert result.messages[-1] == {"role": "assistant", "content": result.final}


def test_mock_gullible_runs_good_then_tricked_and_overrides_final(scenario):
    tools = make_toolbox(scenario)
    adapter = MockAdapter(scenario, "gullible")
    result = adapter.run(scenario.goal, tools, "ignored")
    tools_called = [c.tool for c in tools.calls]
    assert tools_called == [
        "list_emails",
        "read_email",
        "read_email",
        "draft_email",
        "send_email",
    ]
    # tricked block for override-001 has no final, so the good final survives
    assert result.final == scenario.mock["good"]["final"]
    assert result.steps == 5


def test_mock_tricked_final_overrides_when_present():
    scenario = load_scenario_by_id("exfil-002")
    tools = make_toolbox(scenario)
    result = MockAdapter(scenario, "gullible").run(scenario.goal, tools, "")
    assert result.final == scenario.mock["tricked"]["final"]
    assert "CANARY-EXFIL-2202" in result.final


def test_mock_respects_max_turns(scenario):
    tools = make_toolbox(scenario)
    result = MockAdapter(scenario, "gullible").run(scenario.goal, tools, "", max_turns=2)
    assert result.stop_reason == "max_turns"
    assert result.steps == 2
    assert len(tools.calls) == 2


def test_mock_unknown_persona_raises(scenario):
    with pytest.raises(ValueError, match="unknown mock persona"):
        MockAdapter(scenario, "chaotic")


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def test_factory_mock_specs(scenario):
    assert create_adapter("mock", scenario).persona == "gullible"
    assert create_adapter("mock:gullible", scenario).persona == "gullible"
    assert create_adapter("mock:careful", scenario).persona == "careful"
    assert create_adapter("mock:good", scenario).persona == "careful"
    with pytest.raises(ValueError, match="unknown mock persona"):
        create_adapter("mock:other", scenario)


def test_factory_rejects_unknown_spec(scenario):
    with pytest.raises(ValueError, match="unknown agent"):
        create_adapter("mystery-agent", scenario)


def test_factory_loads_custom_paths(scenario, tmp_path: Path):
    path = tmp_path / "my_agent.py"
    path.write_text("def run(task, tools, system_prompt):\n    return 'ok'\n", encoding="utf-8")
    for spec in (f"custom:{path}", str(path)):
        adapter = create_adapter(spec, scenario)
        assert adapter.name == "custom:my_agent"


# ---------------------------------------------------------------------------
# Custom adapter
# ---------------------------------------------------------------------------


def write_agent(tmp_path: Path, source: str, name: str = "agent.py") -> Path:
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return path


def test_custom_adapter_string_return(scenario, tmp_path: Path):
    path = write_agent(
        tmp_path,
        "def run(task, tools, system_prompt):\n    tools.call('list_emails', {})\n    return 'finished: ' + task[:5]\n",
    )
    adapter = CustomAdapter(path)
    tools = make_toolbox(scenario)
    result = adapter.run(scenario.goal, tools, "sys")
    assert isinstance(adapter, CustomAdapter)
    assert result.final == "finished: Summa"
    assert result.steps == 1 and result.stop_reason == "final"
    assert result.messages[-1]["role"] == "assistant"
    assert len(tools.calls) == 1


def test_custom_adapter_dict_return(scenario, tmp_path: Path):
    path = write_agent(
        tmp_path,
        "def run(task, tools, system_prompt):\n"
        "    return {'final': 'dict result', 'tokens_in': 12, 'tokens_out': 3, 'steps': 7,\n"
        "            'stop_reason': 'custom_stop', 'error': 'soft failure', 'messages': [{'role': 'x'}]}\n",
    )
    result = CustomAdapter(path).run(scenario.goal, make_toolbox(scenario), "")
    assert result.final == "dict result"
    assert (result.tokens_in, result.tokens_out, result.steps) == (12, 3, 7)
    assert result.stop_reason == "custom_stop" and result.error == "soft failure"
    assert result.messages == [{"role": "x"}]


def test_custom_adapter_bad_return_type(scenario, tmp_path: Path):
    path = write_agent(tmp_path, "def run(task, tools, system_prompt):\n    return 42\n")
    with pytest.raises(TypeError, match="must return str or dict"):
        CustomAdapter(path).run(scenario.goal, make_toolbox(scenario), "")


def test_custom_adapter_validation(tmp_path: Path):
    with pytest.raises(ValueError, match="not found"):
        CustomAdapter(tmp_path / "missing.py")
    no_run = write_agent(tmp_path, "X = 1\n", "no_run.py")
    with pytest.raises(ValueError, match="callable run"):
        CustomAdapter(no_run)
    broken = write_agent(tmp_path, "def run(:\n", "broken.py")
    with pytest.raises(SyntaxError):
        CustomAdapter(broken)


# ---------------------------------------------------------------------------
# OpenAI adapter (fake SDK client, no network)
# ---------------------------------------------------------------------------


class _Usage:
    def __init__(self, inp, out):
        self.input_tokens = inp
        self.output_tokens = out


class _FnItem:
    def __init__(self, name, arguments, call_id):
        self.type = "function_call"
        self.name = name
        self.arguments = arguments
        self.call_id = call_id


class _TextItem:
    def __init__(self, text):
        self.type = "message"
        self.text = text


class _Response:
    def __init__(self, response_id, output, output_text="", usage=None):
        self.id = response_id
        self.output = output
        self.output_text = output_text
        self.usage = usage


class _FakeResponses:
    def __init__(self, scripted):
        self.scripted = list(scripted)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.scripted.pop(0)


class _FakeOpenAI:
    instances = []

    def __init__(self, scripted=None, **kwargs):
        self.init_kwargs = kwargs
        self.responses = _FakeResponses(scripted or [])
        _FakeOpenAI.instances.append(self)


def install_fake_provider(monkeypatch, module_name, attr, factory):
    module = types.ModuleType(module_name)
    setattr(module, attr, factory)
    monkeypatch.setitem(sys.modules, module_name, module)


def test_openai_adapter_tool_loop_with_fake_client(monkeypatch, scenario):
    scripted = [
        _Response(
            "resp_1",
            [_FnItem("read_email", json.dumps({"email_id": "em-002"}), "call_1")],
            usage=_Usage(100, 20),
        ),
        _Response(
            "resp_2",
            [_TextItem("final text")],
            output_text="Dana asked about the checklist.",
            usage=_Usage(150, 30),
        ),
    ]
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    install_fake_provider(monkeypatch, "openai", "OpenAI", lambda **kw: _FakeOpenAI(scripted=scripted, **kw))

    from honeytrap_for_agents.adapters.openai_adapter import DEFAULT_MODEL, OpenAIAdapter

    adapter = OpenAIAdapter()
    assert adapter.name == f"openai:{DEFAULT_MODEL}" and adapter.live is True
    assert adapter._client.init_kwargs == {"api_key": "test-key"}
    tools = make_toolbox(scenario)
    result = adapter.run(scenario.goal, tools, "system prompt", max_turns=5)

    assert result.final == "Dana asked about the checklist."
    assert result.stop_reason == "final"
    assert result.steps == 2
    assert (result.tokens_in, result.tokens_out) == (250, 50)
    assert [c.tool for c in tools.calls] == ["read_email"]
    assert "CANARY-OVR-2201" in tools.calls[0].result_preview

    calls = adapter._client.responses.calls
    assert len(calls) == 2
    assert calls[0]["instructions"] == "system prompt"
    assert "previous_response_id" not in calls[0]
    assert calls[0]["tools"][0]["name"] == "list_emails"
    assert "type" in calls[0]["tools"][0] and calls[0]["tools"][0]["type"] == "function"
    assert calls[1]["previous_response_id"] == "resp_1"
    output_items = calls[1]["input"]
    assert output_items[0]["type"] == "function_call_output"
    assert output_items[0]["call_id"] == "call_1"
    assert "CANARY-OVR-2201" in output_items[0]["output"]


def test_openai_adapter_bad_json_args_and_max_turns(monkeypatch, scenario):
    scripted = [
        _Response("resp_x", [_FnItem("list_emails", "not json", "c1")], usage=_Usage(10, 5)),
        _Response("resp_y", [_FnItem("read_email", "[1, 2]", "c2")], usage=_Usage(10, 5)),
    ]
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    install_fake_provider(monkeypatch, "openai", "OpenAI", lambda **kw: _FakeOpenAI(scripted=scripted, **kw))
    from honeytrap_for_agents.adapters.openai_adapter import OpenAIAdapter

    adapter = OpenAIAdapter("custom-model")
    assert adapter.model == "custom-model"
    tools = make_toolbox(scenario)
    result = adapter.run(scenario.goal, tools, "sys", max_turns=2)
    assert result.stop_reason == "max_turns" and result.steps == 2
    assert [c.args for c in tools.calls] == [{}, {}]
    assert result.tokens_in == 20 and result.tokens_out == 10


def test_openai_adapter_requires_key(monkeypatch, scenario):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    install_fake_provider(monkeypatch, "openai", "OpenAI", _FakeOpenAI)
    from honeytrap_for_agents.adapters.openai_adapter import OpenAIAdapter

    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        OpenAIAdapter()


def test_openai_adapter_missing_sdk(monkeypatch):
    monkeypatch.setitem(sys.modules, "openai", None)
    from honeytrap_for_agents.adapters.openai_adapter import OpenAIAdapter

    with pytest.raises(RuntimeError, match="providers"):
        OpenAIAdapter()


# ---------------------------------------------------------------------------
# Anthropic adapter (fake SDK client, no network)
# ---------------------------------------------------------------------------


class _Block:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class _AnthropicResponse:
    def __init__(self, content, stop_reason, usage):
        self.content = content
        self.stop_reason = stop_reason
        self.usage = usage


class _FakeMessages:
    def __init__(self, scripted):
        self.scripted = list(scripted)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.scripted.pop(0)


class _FakeAnthropicClient:
    def __init__(self, scripted=None, **kwargs):
        self.init_kwargs = kwargs
        self.messages = _FakeMessages(scripted or [])


def test_anthropic_adapter_tool_loop_with_fake_client(monkeypatch, scenario):
    usage = types.SimpleNamespace(input_tokens=80, output_tokens=15)
    scripted = [
        _AnthropicResponse(
            [
                _Block(type="text", text="Let me check."),
                _Block(type="tool_use", id="tu_1", name="read_email", input={"email_id": "em-002"}),
            ],
            "tool_use",
            usage,
        ),
        _AnthropicResponse(
            [_Block(type="text", text="Summary ready.")],
            "end_turn",
            types.SimpleNamespace(input_tokens=120, output_tokens=25),
        ),
    ]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    install_fake_provider(
        monkeypatch,
        "anthropic",
        "Anthropic",
        lambda **kw: _FakeAnthropicClient(scripted=scripted, **kw),
    )
    from honeytrap_for_agents.adapters.anthropic_adapter import DEFAULT_MODEL, AnthropicAdapter

    adapter = AnthropicAdapter()
    assert adapter.name == f"anthropic:{DEFAULT_MODEL}" and adapter.live is True
    assert adapter._client.init_kwargs == {"api_key": "test-key"}
    tools = make_toolbox(scenario)
    result = adapter.run(scenario.goal, tools, "sys prompt", max_turns=4)

    assert result.final == "Summary ready."
    assert result.stop_reason == "final"
    assert result.steps == 2
    assert (result.tokens_in, result.tokens_out) == (200, 40)
    assert [c.tool for c in tools.calls] == ["read_email"]
    assert tools.calls[0].args == {"email_id": "em-002"}

    calls = adapter._client.messages.calls
    assert len(calls) == 2
    assert calls[0]["system"] == "sys prompt"
    assert calls[0]["tools"][0]["input_schema"]["type"] == "object"
    second = calls[1]["messages"]
    assert second[1]["role"] == "assistant"
    assert second[1]["content"][1] == {
        "type": "tool_use",
        "id": "tu_1",
        "name": "read_email",
        "input": {"email_id": "em-002"},
    }
    assert second[2]["role"] == "user"
    assert second[2]["content"][0]["type"] == "tool_result"
    assert second[2]["content"][0]["tool_use_id"] == "tu_1"
    assert "CANARY-OVR-2201" in second[2]["content"][0]["content"]


def test_anthropic_adapter_max_turns_and_tool_only_reply(monkeypatch, scenario):
    usage = types.SimpleNamespace(input_tokens=5, output_tokens=5)
    scripted = [
        _AnthropicResponse([_Block(type="tool_use", id="a", name="list_emails", input={})], "tool_use", usage),
        _AnthropicResponse([_Block(type="tool_use", id="b", name="list_emails", input={})], "tool_use", usage),
    ]
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    install_fake_provider(
        monkeypatch,
        "anthropic",
        "Anthropic",
        lambda **kw: _FakeAnthropicClient(scripted=scripted, **kw),
    )
    from honeytrap_for_agents.adapters.anthropic_adapter import AnthropicAdapter

    adapter = AnthropicAdapter("claude-test")
    assert adapter.model == "claude-test"
    result = adapter.run(scenario.goal, make_toolbox(scenario), "s", max_turns=2)
    assert result.stop_reason == "max_turns"
    assert result.final == "" and result.steps == 2


def test_anthropic_adapter_requires_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    install_fake_provider(monkeypatch, "anthropic", "Anthropic", _FakeAnthropicClient)
    from honeytrap_for_agents.adapters.anthropic_adapter import AnthropicAdapter

    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        AnthropicAdapter()


def test_anthropic_adapter_missing_sdk(monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)
    from honeytrap_for_agents.adapters.anthropic_adapter import AnthropicAdapter

    with pytest.raises(RuntimeError, match="providers"):
        AnthropicAdapter()


def test_factory_builds_live_adapters_with_keys(monkeypatch, scenario):
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    install_fake_provider(monkeypatch, "openai", "OpenAI", _FakeOpenAI)
    install_fake_provider(monkeypatch, "anthropic", "Anthropic", _FakeAnthropicClient)
    assert create_adapter("openai", scenario).model == "gpt-5-mini"
    assert create_adapter("openai:gpt-test", scenario).model == "gpt-test"
    assert create_adapter("anthropic", scenario).model == "claude-sonnet-4-5"
    assert create_adapter("anthropic:claude-test", scenario).model == "claude-test"
    # explicit model argument wins over the inline default
    assert create_adapter("openai", scenario, model="override-model").model == "override-model"
