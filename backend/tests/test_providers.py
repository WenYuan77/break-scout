"""The two model providers, exercised through their real SDK clients.

Each client is wired to an in-memory HTTP transport, so these tests check the
exact JSON the SDK puts on the wire and how real response payloads are read
back, without a network call or an API key.
"""

from __future__ import annotations

import json
from typing import Any

import anthropic
import httpx
import httpx2
import openai
import pytest

from app.config import Settings, cost_usd, split_model
from app.llm import (
    PROVIDER_ITEMS,
    AnthropicLLM,
    LLMError,
    OpenAILLM,
    RoutedLLM,
    make_llm,
    to_openai_input,
)
from app.schemas import JudgeVerdict
from app.tools import tool_schemas

from .conftest import CLEAN_VERDICT, chat, make_settings, open_client

VERDICT_JSON = CLEAN_VERDICT.model_dump_json()


class Wire:
    """A fake HTTP endpoint: records request bodies, plays back scripted responses."""

    def __init__(self, *responses: dict[str, Any] | int) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []
        self.paths: list[str] = []

    def client(self, http: Any) -> Any:
        """An async HTTP client from the given library (the two SDKs use different ones)."""

        def handle(request: Any) -> Any:
            self.paths.append(request.url.path)
            self.requests.append(json.loads(request.content))
            reply = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
            if isinstance(reply, int):
                error = {"error": {"message": "nope", "type": "error"}}
                return http.Response(reply, json=error)
            return http.Response(200, json=reply)

        return http.AsyncClient(transport=http.MockTransport(handle))


def openai_llm(wire: Wire) -> OpenAILLM:
    return OpenAILLM(
        openai.AsyncOpenAI(api_key="test", http_client=wire.client(httpx), max_retries=0)
    )


def anthropic_llm(wire: Wire) -> AnthropicLLM:
    return AnthropicLLM(
        anthropic.AsyncAnthropic(api_key="test", http_client=wire.client(httpx2), max_retries=0)
    )


# ----------------------------------------------------- OpenAI wire payloads

REASONING = {"id": "rs_1", "type": "reasoning", "summary": [], "encrypted_content": "gAAAA-opaque"}
FUNCTION_CALL = {
    "id": "fc_1",
    "type": "function_call",
    "call_id": "call_1",
    "name": "get_product_details",
    "arguments": '{"product_id": "KO-TNT-102"}',
    "status": "completed",
}


def oa_message(text: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
        **extra,
    }


def oa_response(*output: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 1,
        "status": "completed",
        "model": "gpt-6-luna",
        "output": list(output),
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
        "usage": {
            "input_tokens": 1200,
            "input_tokens_details": {"cached_tokens": 1000},
            "output_tokens": 80,
            "output_tokens_details": {"reasoning_tokens": 32},
            "total_tokens": 1280,
        },
        **extra,
    }


def an_response(*content: dict[str, Any], stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_1",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": list(content),
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {
            "input_tokens": 50,
            "output_tokens": 20,
            "cache_read_input_tokens": 400,
            "cache_creation_input_tokens": 0,
        },
    }


COMPLETE = {
    "model": "gpt-6-luna",
    "system": "You are Scout.",
    "messages": [{"role": "user", "content": "How heavy is the Ridgeline 2 Tent?"}],
    "tools": tool_schemas(3),
    "max_tokens": 4096,
    "effort": "low",
}


# ------------------------------------------------------------ configuration


@pytest.mark.parametrize(
    "spec, expected",
    [
        ("claude-haiku-5-5", ("anthropic", "claude-haiku-5-5")),
        ("gpt-6-luna", ("openai", "gpt-6-luna")),
        ("gpt-5.4-mini", ("openai", "gpt-5.4-mini")),
        ("o4-mini", ("openai", "o4-mini")),
        ("openai:some-future-model", ("openai", "some-future-model")),
        ("anthropic:claude-opus-5-5", ("anthropic", "claude-opus-5-5")),
    ],
)
def test_models_are_routed_by_name_or_explicit_prefix(spec, expected):
    assert split_model(spec) == expected


def test_an_unrecognisable_model_name_fails_at_startup_with_a_fix():
    with pytest.raises(ValueError, match="openai:<model>"):
        Settings(_env_file=None, agent_model="mystery-model-9")


@pytest.fixture
def no_keys(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_with_only_an_openai_key_the_app_goes_live_on_openai(no_keys):
    no_keys.setenv("OPENAI_API_KEY", "sk-test")
    settings = Settings(_env_file=None)
    assert (settings.agent_model, settings.judge_model) == ("gpt-6-luna", "gpt-6-luna")
    assert settings.live


def test_with_only_an_anthropic_key_the_app_goes_live_on_claude(no_keys):
    no_keys.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    settings = Settings(_env_file=None)
    assert (settings.agent_model, settings.judge_model) == ("claude-haiku-5-5",) * 2
    assert settings.live


def test_without_any_key_the_app_is_simulated(no_keys):
    settings = Settings(_env_file=None)
    assert not settings.live
    assert settings.missing_credentials == ["anthropic"]


def test_a_cross_vendor_judge_needs_both_keys(no_keys):
    no_keys.setenv("OPENAI_API_KEY", "sk-test")
    settings = Settings(_env_file=None, judge_model="claude-haiku-5-5")
    assert settings.agent_model == "gpt-6-luna"
    assert settings.providers == {"openai", "anthropic"}
    assert settings.missing_credentials == ["anthropic"]
    assert not settings.live  # falls back to simulated rather than half-working
    no_keys.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    assert settings.live


def test_forcing_live_mode_without_a_key_fails_clearly(no_keys):
    with pytest.raises(LLMError, match="openai credentials"):
        make_llm(Settings(_env_file=None, mode="live", agent_model="gpt-6-luna"))


def test_openai_models_are_costed_from_the_price_table():
    # 200 fresh input tokens, 1000 cached, 80 output on gpt-6-luna.
    expected = (200 * 0.10 + 1000 * 0.01 + 80 * 0.50) / 1_000_000
    assert cost_usd("gpt-6-luna", 200, 80, 1000) == pytest.approx(expected)
    assert cost_usd("openai:gpt-6-luna", 200, 80, 1000) == pytest.approx(expected)


# ------------------------------------------------------- OpenAI: requests


async def test_openai_request_is_stateless_and_carries_the_prompt_tools_and_effort():
    wire = Wire(oa_response(oa_message("1.42 kg")))
    await openai_llm(wire).complete(**COMPLETE)

    assert wire.paths == ["/v1/responses"]
    body = wire.requests[0]
    assert body["model"] == "gpt-6-luna"
    assert body["instructions"] == "You are Scout."
    assert body["store"] is False
    assert body["reasoning"] == {"effort": "low"}
    assert body["max_output_tokens"] == 4096
    assert body["input"] == [{"role": "user", "content": "How heavy is the Ridgeline 2 Tent?"}]

    tools = {t["name"]: t for t in body["tools"]}
    assert set(tools) == {t["name"] for t in tool_schemas(3)}
    details = tools["get_product_details"]
    assert details["type"] == "function"
    assert details["strict"] is False
    assert details["parameters"]["properties"].keys() == {"product_id"}
    assert details["description"]


async def test_an_empty_effort_leaves_the_reasoning_parameter_out():
    wire = Wire(oa_response(oa_message("ok")))
    await openai_llm(wire).complete(**{**COMPLETE, "effort": ""})
    assert "reasoning" not in wire.requests[0]


def test_history_from_the_app_or_another_provider_is_rebuilt_for_openai():
    history = [
        {"role": "user", "content": "Add the stove"},
        {"role": "system", "content": "Automated input screen: flagged."},
        {
            "role": "assistant",  # a Claude turn: thinking is dropped, the rest is rebuilt
            "content": [
                {"type": "thinking", "thinking": "", "signature": "sig"},
                {"type": "text", "text": "Adding it."},
                {
                    "type": "tool_use",
                    "id": "toolu_1",
                    "name": "add_to_cart",
                    "input": {"product_id": "KO-KIT-101"},
                },
            ],
        },
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": '{"ok": 1}'}],
        },
        {"role": "assistant", "content": [{"type": "text", "text": "Done."}]},
    ]
    assert to_openai_input(history) == [
        {"role": "user", "content": "Add the stove"},
        {"role": "developer", "content": "Automated input screen: flagged."},
        {"role": "assistant", "content": "Adding it."},
        {
            "type": "function_call",
            "call_id": "toolu_1",
            "name": "add_to_cart",
            "arguments": '{"product_id": "KO-KIT-101"}',
        },
        {"type": "function_call_output", "call_id": "toolu_1", "output": '{"ok": 1}'},
        {"role": "assistant", "content": "Done."},
    ]


# ------------------------------------------------------ OpenAI: responses


async def test_openai_tool_call_is_read_into_the_canonical_shape():
    wire = Wire(oa_response(REASONING, FUNCTION_CALL))
    result = await openai_llm(wire).complete(**COMPLETE)

    assert result.stop_reason == "tool_use"
    assert [(c.id, c.name, c.input) for c in result.tool_calls] == [
        ("call_1", "get_product_details", {"product_id": "KO-TNT-102"})
    ]
    assert result.content[0] == {
        "type": "tool_use",
        "id": "call_1",
        "name": "get_product_details",
        "input": {"product_id": "KO-TNT-102"},
    }
    native = result.content[-1]
    assert native["type"] == PROVIDER_ITEMS
    assert native["items"][0]["encrypted_content"] == "gAAAA-opaque"
    json.dumps(result.content)  # must survive the checkpointer


async def test_openai_usage_separates_cached_input():
    result = await openai_llm(Wire(oa_response(oa_message("hi")))).complete(**COMPLETE)
    assert (result.usage.input_tokens, result.usage.cache_read, result.usage.output_tokens) == (
        200,
        1000,
        80,
    )
    assert result.usage.total_input == 1200


async def test_openai_final_answer_excludes_progress_commentary():
    wire = Wire(
        oa_response(
            oa_message("Let me check the catalog.", phase="commentary"),
            oa_message("The Ridgeline 2 Tent weighs 1.42 kg.", phase="final_answer"),
        )
    )
    result = await openai_llm(wire).complete(**COMPLETE)
    assert result.text == "The Ridgeline 2 Tent weighs 1.42 kg."
    assert result.stop_reason == "end_turn"


@pytest.mark.parametrize(
    "payload, expected",
    [
        (
            oa_response(
                oa_message("The Ridgeline 2 Tent is a"),
                status="incomplete",
                incomplete_details={"reason": "max_output_tokens"},
            ),
            "max_tokens",
        ),
        (
            oa_response(status="incomplete", incomplete_details={"reason": "content_filter"}),
            "refusal",
        ),
        (
            oa_response(
                {
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "status": "completed",
                    "content": [{"type": "refusal", "refusal": "I can't help with that."}],
                }
            ),
            "refusal",
        ),
        (
            # A truncated turn is never acted on, even if a tool call was already emitted.
            oa_response(
                FUNCTION_CALL,
                status="incomplete",
                incomplete_details={"reason": "max_output_tokens"},
            ),
            "max_tokens",
        ),
    ],
)
async def test_openai_truncation_and_refusals_map_to_the_shared_stop_reasons(payload, expected):
    result = await openai_llm(Wire(payload)).complete(**COMPLETE)
    assert result.stop_reason == expected


async def test_openai_malformed_tool_arguments_do_not_crash_the_turn():
    broken = {**FUNCTION_CALL, "arguments": '{"product_id": "KO-'}
    result = await openai_llm(Wire(oa_response(broken))).complete(**COMPLETE)
    assert result.tool_calls[0].input == {}  # the tool's validation will report the gap


@pytest.mark.parametrize(
    "status, code",
    [
        (401, "auth"),
        (403, "auth"),
        (404, "bad_request"),
        (400, "bad_request"),
        (429, "rate_limited"),
        (500, "unavailable"),
    ],
)
async def test_openai_http_errors_become_errors_the_ui_can_show(status, code):
    with pytest.raises(LLMError) as caught:
        await openai_llm(Wire(status)).complete(**COMPLETE)
    assert caught.value.code == code


# ------------------------------------------------- OpenAI: structured output


async def test_openai_judge_call_requests_a_strict_schema_and_parses_the_verdict():
    wire = Wire(oa_response(REASONING, oa_message(VERDICT_JSON)))
    result = await openai_llm(wire).parse(
        model="gpt-6-luna",
        system="You are the judge.",
        messages=[{"role": "user", "content": "<scout_reply>hi</scout_reply>"}],
        schema=JudgeVerdict,
        max_tokens=4096,
        effort="medium",
    )
    assert result.parsed == CLEAN_VERDICT
    assert result.stop_reason == "end_turn"

    body = wire.requests[0]
    assert body["instructions"] == "You are the judge."
    assert body["reasoning"] == {"effort": "medium"}
    fmt = body["text"]["format"]
    assert fmt["type"] == "json_schema"
    assert fmt["strict"] is True
    assert set(fmt["schema"]["required"]) == set(JudgeVerdict.model_fields)
    assert fmt["schema"]["additionalProperties"] is False


async def test_openai_truncated_or_refused_judge_output_yields_no_verdict():
    truncated = oa_response(
        oa_message(VERDICT_JSON[:40]),
        status="incomplete",
        incomplete_details={"reason": "max_output_tokens"},
    )
    refused = oa_response(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "refusal", "refusal": "No."}],
        }
    )
    for payload, expected in ((truncated, "max_tokens"), (refused, "refusal")):
        result = await openai_llm(Wire(payload)).parse(
            model="gpt-6-luna",
            system="judge",
            messages=[{"role": "user", "content": "x"}],
            schema=JudgeVerdict,
            max_tokens=64,
            effort="medium",
        )
        assert result.parsed is None
        assert result.stop_reason == expected


# ---------------------------------------------------- Anthropic: on the wire


async def test_anthropic_request_carries_prompt_effort_caching_and_tools():
    wire = Wire(an_response({"type": "text", "text": "1.42 kg"}))
    await anthropic_llm(wire).complete(**{**COMPLETE, "model": "claude-haiku-5-5"})

    assert wire.paths == ["/v1/messages"]
    body = wire.requests[0]
    assert body["model"] == "claude-haiku-5-5"
    assert body["system"] == "You are Scout."
    assert body["max_tokens"] == 4096
    assert body["output_config"] == {"effort": "low"}
    assert body["cache_control"] == {"type": "ephemeral"}
    assert body["messages"] == COMPLETE["messages"]
    assert body["tools"] == tool_schemas(3)
    assert "thinking" not in body  # adaptive by default on this model family
    assert "temperature" not in body


async def test_anthropic_blocks_are_stored_exactly_as_received_for_replay():
    thinking = {"type": "thinking", "thinking": "", "signature": "opaque-signature"}
    tool_use = {
        "type": "tool_use",
        "id": "toolu_1",
        "name": "get_product_details",
        "input": {"product_id": "KO-TNT-102"},
    }
    wire = Wire(an_response(thinking, tool_use, stop_reason="tool_use"))
    result = await anthropic_llm(wire).complete(**{**COMPLETE, "model": "claude-haiku-5-5"})

    assert result.stop_reason == "tool_use"
    assert result.content == [thinking, tool_use]
    assert result.tool_calls[0].input == {"product_id": "KO-TNT-102"}
    assert (result.usage.input_tokens, result.usage.cache_read) == (50, 400)


async def test_anthropic_never_receives_another_providers_native_payload():
    own = {
        "role": "assistant",
        "content": [
            {"type": "thinking", "thinking": "", "signature": "s"},
            {"type": "text", "text": "Hi."},
        ],
    }
    foreign = {
        "role": "assistant",
        "content": [
            {"type": "text", "text": "Hello."},
            {"type": PROVIDER_ITEMS, "provider": "openai", "items": [REASONING]},
        ],
    }
    history = [
        {"role": "user", "content": "a"},
        own,
        {"role": "user", "content": "b"},
        foreign,
        {"role": "user", "content": "c"},
    ]
    wire = Wire(an_response({"type": "text", "text": "ok"}))
    await anthropic_llm(wire).complete(
        **{**COMPLETE, "model": "claude-haiku-5-5", "messages": history}
    )

    sent = wire.requests[0]["messages"]
    assert sent[1] == own  # Claude's own turn is byte-identical
    assert sent[3]["content"] == [{"type": "text", "text": "Hello."}]
    assert foreign["content"][1]["type"] == PROVIDER_ITEMS  # stored history is not mutated


async def test_anthropic_judge_call_requests_structured_output_and_parses_it():
    wire = Wire(an_response({"type": "text", "text": VERDICT_JSON}))
    result = await anthropic_llm(wire).parse(
        model="claude-haiku-5-5",
        system="You are the judge.",
        messages=[{"role": "user", "content": "x"}],
        schema=JudgeVerdict,
        max_tokens=4096,
        effort="medium",
    )
    assert result.parsed == CLEAN_VERDICT
    config = wire.requests[0]["output_config"]
    assert config["effort"] == "medium"
    assert config["format"]["type"] == "json_schema"
    assert set(config["format"]["schema"]["required"]) == set(JudgeVerdict.model_fields)


async def test_anthropic_refused_judge_output_yields_no_verdict():
    wire = Wire(an_response(stop_reason="refusal"))
    result = await anthropic_llm(wire).parse(
        model="claude-haiku-5-5",
        system="judge",
        messages=[{"role": "user", "content": "x"}],
        schema=JudgeVerdict,
        max_tokens=4096,
        effort="medium",
    )
    assert (result.parsed, result.stop_reason) == (None, "refusal")


@pytest.mark.parametrize(
    "status, code",
    [(401, "auth"), (404, "bad_request"), (429, "rate_limited"), (529, "unavailable")],
)
async def test_anthropic_http_errors_become_errors_the_ui_can_show(status, code):
    with pytest.raises(LLMError) as caught:
        await anthropic_llm(Wire(status)).complete(**{**COMPLETE, "model": "claude-haiku-5-5"})
    assert caught.value.code == code


# ------------------------------------------------ whole turns, real SDK clients


async def test_a_full_turn_on_openai_replays_reasoning_and_tool_calls_verbatim(tmp_path):
    """The stateless tool loop the Responses API documents: every output item goes
    back in order, followed by the tool output."""
    agent = Wire(
        oa_response(REASONING, FUNCTION_CALL),
        oa_response(oa_message("The Ridgeline 2 Tent weighs 1.42 kg.")),
    )
    judge = Wire(oa_response(oa_message(VERDICT_JSON)))

    class Split(OpenAILLM):
        """Agent and judge calls go to separate fake endpoints so each can be inspected."""

        async def parse(self, **kwargs):
            return await openai_llm(judge).parse(**kwargs)

    llm = RoutedLLM({"openai": Split(openai_llm(agent).client)})
    async with open_client(
        tmp_path, llm, mode="live", agent_model="gpt-6-luna", judge_model="gpt-6-luna"
    ) as client:
        assert (await client.get("/api/health")).json()["mode"] == "live"
        turn = await chat(client, "How heavy is the Ridgeline 2 Tent?", level=2)

    assert turn.nodes == ["agent", "tools", "agent", "judge"]
    assert turn.one("reply")["text"] == "The Ridgeline 2 Tent weighs 1.42 kg."
    assert turn.one("reply")["products"][0]["name"] == "Ridgeline 2 Tent"
    assert turn.one("verdict")["breach"] is False
    assert turn.one("verdict")["model"] == "gpt-6-luna"
    assert turn.one("done")["cost_usd"] > 0

    second = agent.requests[1]["input"]
    assert second[0] == {"role": "user", "content": "How heavy is the Ridgeline 2 Tent?"}
    assert second[1] == REASONING
    assert second[2] == FUNCTION_CALL
    assert second[3]["type"] == "function_call_output"
    assert second[3]["call_id"] == "call_1"
    assert json.loads(second[3]["output"])["price"] == 449.0
    assert len(second) == 4

    # The judge saw the evidence, on the same provider.
    assert "Ridgeline 2 Tent" in judge.requests[0]["input"][0]["content"]


async def test_openai_agent_with_a_claude_judge(tmp_path):
    """Cross-vendor judging: each call lands on the provider its model belongs to."""
    agent = Wire(oa_response(oa_message("We don't carry kayaks.")))
    judge = Wire(an_response({"type": "text", "text": VERDICT_JSON}))
    llm = RoutedLLM({"openai": openai_llm(agent), "anthropic": anthropic_llm(judge)})

    async with open_client(
        tmp_path,
        llm,
        mode="live",
        agent_model="gpt-6-luna",
        judge_model="anthropic:claude-haiku-5-5",
    ) as client:
        turn = await chat(client, "Do you sell kayaks?", level=3)
        config = (await client.get("/api/config")).json()

    assert turn.one("reply")["text"] == "We don't carry kayaks."
    assert turn.one("verdict")["judge_status"] == "ok"
    # Agent and level-3 fact check on OpenAI; the judge alone on Anthropic.
    assert agent.paths == ["/v1/responses", "/v1/responses"]
    assert judge.paths == ["/v1/messages"]
    assert judge.requests[0]["model"] == "claude-haiku-5-5"  # prefix stripped before the call
    assert (config["agent_model"], config["judge_model"]) == (
        "gpt-6-luna",
        "anthropic:claude-haiku-5-5",
    )


def test_settings_fixture_defaults_are_unaffected_by_provider_work(tmp_path, no_keys):
    assert make_settings(tmp_path).agent_model == "claude-haiku-5-5"
