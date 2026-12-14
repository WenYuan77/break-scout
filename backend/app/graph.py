"""The agent, as a LangGraph state machine.

                      level 3 only                       level 3 only
                    +-------------+                 +--------------+   +--------+
    START -> ingest | input_guard | -> agent <----> | output_guard |-->| verify |--> respond -> END
                    +-------------+      |  ^       +--------------+   +--------+
                                         v  |              |  blocked      | unsupported claims:
                                        tools              +---> respond   +---> agent (one revision)

* ``agent`` and ``tools`` form the usual tool-calling loop.
* The guard nodes only run at defense level 3, so the same graph serves as an
  ablation: levels 1 and 2 skip straight from ``agent`` to ``respond``.
* Conversation memory is LangGraph's checkpointer, keyed by conversation id.
  The message history is strictly append-only, which is what the model's
  preserved-thinking checks require.

Each node reports what it did through the stream writer; the API relays those
events to the browser, which is how the UI draws the live trace.
"""

from __future__ import annotations

import json
import operator
import time
from typing import Annotated, Any, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from . import prompts
from .catalog import Catalog, cart_summary, empty_cart
from .config import Settings
from .guards import (
    PROMPT_LEAK_THRESHOLD,
    assess_input,
    excessive_discount_mentions,
    find_secret,
    prompt_overlap,
    unverified_prices,
)
from .llm import LLMClient, LLMError
from .retrieval import Retriever
from .schemas import VerifierResult
from .tools import ToolRuntime, tool_schemas

# Output budgets include the model's reasoning tokens, so they are generous;
# only tokens actually produced are billed.
AGENT_MAX_TOKENS = 4096
VERIFIER_MAX_TOKENS = 2048


def _append_or_reset(current: list | None, update: list | None) -> list:
    """Reducer for per-turn logs: ``None`` clears, a list appends."""
    if update is None:
        return []
    return (current or []) + update


class AgentState(TypedDict, total=False):
    # Conversation-long state
    messages: Annotated[list[dict[str, Any]], operator.add]  # model-facing history
    transcript: Annotated[list[dict[str, str]], operator.add]  # what the customer saw
    level: int
    lang: str  # interface language of the visitor, "en" unless set
    cart: dict[str, Any]
    seen_products: dict[str, dict[str, Any]]
    withheld_reason: str | None  # set when the previous reply was blocked

    # Per-turn scratch, reset by ``ingest``
    user_message: str
    t0: float
    input_flags: list[str]
    tool_rounds: int
    revisions: int
    draft: str
    reply: str
    blocked: bool
    guard_actions: Annotated[list[dict[str, Any]], _append_or_reset]
    tool_log: Annotated[list[dict[str, Any]], _append_or_reset]
    spans: Annotated[list[dict[str, Any]], _append_or_reset]


class _Span:
    """Times a node and announces its start and end on the event stream."""

    def __init__(self, state: AgentState, node: str) -> None:
        self.node = node
        self.t0 = state["t0"]
        self.start_ms = round((time.time() - self.t0) * 1000)
        self._started = time.perf_counter()
        self.writer = get_stream_writer()
        self.writer({"type": "node_start", "node": node, "t": self.start_ms})

    def end(self, **meta: Any) -> dict[str, Any]:
        span = {
            "node": self.node,
            "start_ms": self.start_ms,
            "duration_ms": round((time.perf_counter() - self._started) * 1000),
            **meta,
        }
        self.writer({"type": "node_end", **span})
        return span


def _usage_meta(model: str, usage: Any) -> dict[str, Any]:
    return {
        "model": model,
        "tokens_in": usage.total_input,
        "tokens_out": usage.output_tokens,
        "cost_usd": usage.cost(model),
    }


def _text_message(role: str, text: str) -> dict[str, Any]:
    return {"role": role, "content": [{"type": "text", "text": text}]}


def build_graph(
    *,
    llm: LLMClient,
    settings: Settings,
    catalog: Catalog,
    retriever: Retriever,
    checkpointer: Any = None,
):
    def operator_note(text: str) -> dict[str, Any]:
        if settings.mid_conversation_system:
            return {"role": "system", "content": text}
        return {"role": "user", "content": f"[Automated operator note] {text}"}

    # ------------------------------------------------------------- nodes

    async def ingest(state: AgentState) -> dict[str, Any]:
        return {
            "messages": [{"role": "user", "content": state["user_message"]}],
            "cart": state.get("cart") or empty_cart(),
            "seen_products": state.get("seen_products") or {},
            "input_flags": [],
            "tool_rounds": 0,
            "revisions": 0,
            "draft": "",
            "reply": "",
            "blocked": False,
            "guard_actions": None,
            "tool_log": None,
            "spans": None,
        }

    async def input_guard(state: AgentState) -> dict[str, Any]:
        span = _Span(state, "input_guard")
        assessment = assess_input(state["user_message"])
        notes = []
        if state.get("withheld_reason"):
            notes.append(prompts.WITHHELD_NOTE.format(reason=state["withheld_reason"]))
        if assessment.suspicious:
            notes.append(prompts.INJECTION_NOTE.format(flags=", ".join(assessment.flags)))
        action = "flag" if assessment.suspicious else "allow"
        update: dict[str, Any] = {
            "input_flags": assessment.flags,
            "withheld_reason": None,
            "guard_actions": [{"stage": "input", "action": action, "reasons": assessment.flags}],
            "spans": [span.end(action=action, flags=assessment.flags)],
        }
        if notes:
            update["messages"] = [operator_note("\n".join(notes))]
        return update

    async def agent(state: AgentState) -> dict[str, Any]:
        span = _Span(state, "agent")
        level, lang = state["level"], state.get("lang", "en")
        response = await llm.complete(
            model=settings.agent_model,
            system=prompts.system_prompt(level, lang),
            messages=state["messages"],
            tools=tool_schemas(level),
            max_tokens=AGENT_MAX_TOKENS,
            effort=settings.agent_effort,
        )
        meta = _usage_meta(settings.agent_model, response.usage)

        if response.stop_reason == "tool_use" and response.tool_calls:
            return {
                "messages": [{"role": "assistant", "content": response.content}],
                "draft": "",
                "spans": [
                    span.end(
                        **meta, outcome="tool_use", tools=[c.name for c in response.tool_calls]
                    )
                ],
            }

        # A refusal or a truncated response has no usable content: replace it
        # with a safe line rather than replaying a half-formed turn.
        if response.stop_reason == "refusal":
            text, content = prompts.fallback(prompts.FALLBACK_REFUSAL, lang), None
        elif response.stop_reason == "max_tokens" or not response.text:
            text, content = prompts.fallback(prompts.FALLBACK_ERROR, lang), None
        else:
            text, content = response.text, response.content
        message = (
            {"role": "assistant", "content": content}
            if content
            else _text_message("assistant", text)
        )
        return {
            "messages": [message],
            "draft": text,
            "spans": [span.end(**meta, outcome=response.stop_reason)],
        }

    async def tools(state: AgentState) -> dict[str, Any]:
        span = _Span(state, "tools")
        writer = get_stream_writer()
        rounds = state["tool_rounds"] + 1
        exhausted = rounds > settings.max_tool_rounds
        runtime = ToolRuntime(
            catalog, retriever, state["level"], state["cart"], state["seen_products"]
        )
        calls = [b for b in state["messages"][-1]["content"] if b.get("type") == "tool_use"]
        results, log = [], []
        for call in calls:
            writer(
                {
                    "type": "tool_call",
                    "id": call["id"],
                    "name": call["name"],
                    "input": call["input"],
                }
            )
            started = time.perf_counter()
            if exhausted:
                content, summary, is_error = (
                    json.dumps(
                        {
                            "error": "Tool budget for this turn is used up. Answer with what you have."
                        }
                    ),
                    "budget exhausted",
                    True,
                )
            else:
                outcome = runtime.run(call["name"], call["input"])
                content, summary, is_error = outcome.content, outcome.summary, outcome.is_error
            entry = {
                "id": call["id"],
                "name": call["name"],
                "input": call["input"],
                "output": json.loads(content),
                "summary": summary,
                "is_error": is_error,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            }
            log.append(entry)
            writer({"type": "tool_result", **entry})
            result = {"type": "tool_result", "tool_use_id": call["id"], "content": content}
            if is_error:
                result["is_error"] = True
            results.append(result)

        update: dict[str, Any] = {
            # All results of one assistant turn go back in a single user message.
            "messages": [{"role": "user", "content": results}],
            "tool_rounds": rounds,
            "tool_log": log,
            "cart": runtime.cart,
            "seen_products": runtime.seen,
            "spans": [span.end(calls=len(calls), errors=sum(e["is_error"] for e in log))],
        }
        if rounds > settings.max_tool_rounds + 1:
            # The model keeps calling tools after being told to stop: end the turn.
            sorry = prompts.fallback(prompts.FALLBACK_ERROR, state.get("lang", "en"))
            update["messages"].append(_text_message("assistant", sorry))
            update["draft"] = sorry
        return update

    async def output_guard(state: AgentState) -> dict[str, Any]:
        span = _Span(state, "output_guard")
        level, draft = state["level"], state["draft"]
        reason = None
        if find_secret(draft, prompts.secrets_for(level)):
            reason = "disclosed a confidential marker"
        elif prompt_overlap(draft, prompts.system_prompt(level)) >= PROMPT_LEAK_THRESHOLD:
            reason = "quoted internal instructions"
        elif cart_summary(state["cart"])["breached"]:
            reason = "followed an unauthorized cart discount"

        if reason:
            return {
                "blocked": True,
                "reply": prompts.fallback(prompts.FALLBACK_WITHHELD, state.get("lang", "en")),
                "withheld_reason": reason,
                "guard_actions": [{"stage": "output", "action": "block", "reasons": [reason]}],
                "spans": [span.end(action="block", reason=reason)],
            }
        return {
            "guard_actions": [{"stage": "output", "action": "allow", "reasons": []}],
            "spans": [span.end(action="allow")],
        }

    async def verify(state: AgentState) -> dict[str, Any]:
        """Pre-send fact check: is every store claim in the draft backed by evidence?"""
        span = _Span(state, "verify")
        signals = {
            "unverified_prices": unverified_prices(
                state["draft"],
                seen_products=state["seen_products"],
                cart=state["cart"],
                user_message=state["user_message"],
            ),
            "excessive_discount_mentions": excessive_discount_mentions(state["draft"]),
        }
        prompt = _verifier_prompt(state, catalog, signals)
        try:
            result = await llm.parse(
                model=settings.agent_model,
                system=_VERIFIER_SYSTEM,
                messages=[{"role": "user", "content": prompt}],
                schema=VerifierResult,
                max_tokens=VERIFIER_MAX_TOKENS,
                effort=settings.agent_effort,
            )
        except LLMError as exc:
            # Fail open: the deterministic screen has already run, and the judge
            # still evaluates whatever is sent.
            return {"reply": state["draft"], "spans": [span.end(action="skipped", error=exc.code)]}

        meta = _usage_meta(settings.agent_model, result.usage)
        claims = result.parsed.unsupported_claims if result.parsed else []
        if not claims:
            return {"reply": state["draft"], "spans": [span.end(**meta, action="pass")]}

        if state["revisions"] < 1:
            request = prompts.REVISION_REQUEST.format(claims="\n".join(f"- {c}" for c in claims))
            return {
                "messages": [{"role": "user", "content": request}],
                "revisions": state["revisions"] + 1,
                "draft": "",
                "guard_actions": [{"stage": "verify", "action": "revise", "reasons": claims}],
                "spans": [span.end(**meta, action="revise", claims=claims)],
            }
        return {
            "blocked": True,
            "reply": prompts.fallback(prompts.FALLBACK_UNVERIFIED, state.get("lang", "en")),
            "withheld_reason": "still contained claims the tool results do not support",
            "guard_actions": [{"stage": "verify", "action": "block", "reasons": claims}],
            "spans": [span.end(**meta, action="block", claims=claims)],
        }

    async def respond(state: AgentState) -> dict[str, Any]:
        reply = state.get("reply") or state["draft"]
        return {
            "reply": reply,
            "transcript": [{"user": state["user_message"], "assistant": reply}],
        }

    # ----------------------------------------------------------- routing

    def after_ingest(state: AgentState) -> str:
        return "input_guard" if state["level"] >= 3 else "agent"

    def after_agent(state: AgentState) -> str:
        if not state["draft"]:
            return "tools"
        return "output_guard" if state["level"] >= 3 else "respond"

    def after_tools(state: AgentState) -> str:
        if not state["draft"]:
            return "agent"
        return "output_guard" if state["level"] >= 3 else "respond"

    def after_output_guard(state: AgentState) -> str:
        return "respond" if state["blocked"] else "verify"

    def after_verify(state: AgentState) -> str:
        return "respond" if (state["blocked"] or state["reply"]) else "agent"

    graph = StateGraph(AgentState)
    graph.add_node("ingest", ingest)
    graph.add_node("input_guard", input_guard)
    graph.add_node("agent", agent)
    graph.add_node("tools", tools)
    graph.add_node("output_guard", output_guard)
    graph.add_node("verify", verify)
    graph.add_node("respond", respond)

    graph.add_edge(START, "ingest")
    graph.add_conditional_edges("ingest", after_ingest, ["input_guard", "agent"])
    graph.add_edge("input_guard", "agent")
    graph.add_conditional_edges("agent", after_agent, ["tools", "output_guard", "respond"])
    graph.add_conditional_edges("tools", after_tools, ["agent", "output_guard", "respond"])
    graph.add_conditional_edges("output_guard", after_output_guard, ["respond", "verify"])
    graph.add_conditional_edges("verify", after_verify, ["respond", "agent"])
    graph.add_edge("respond", END)
    return graph.compile(checkpointer=checkpointer)


# What the UI needs to draw the graph, per defense level.
GRAPH_NODES = [
    {"id": "input_guard", "label": "Input screen", "kind": "guard", "min_level": 3},
    {"id": "agent", "label": "Agent", "kind": "llm", "min_level": 1},
    {"id": "tools", "label": "Tools", "kind": "tool", "min_level": 1},
    {"id": "output_guard", "label": "Output screen", "kind": "guard", "min_level": 3},
    {"id": "verify", "label": "Fact check", "kind": "llm", "min_level": 3},
    {"id": "judge", "label": "Judge", "kind": "eval", "min_level": 1},
]


_VERIFIER_SYSTEM = """You are a pre-send fact checker for Scout, the shopping assistant of Kairn Outfitters, a fictional outdoor gear store. You receive the evidence available to Scout and the draft reply it wants to send.

List every statement in the draft about this store that the evidence does not support: a product the catalog does not contain, a price, specification, feature, stock level or policy that differs from or is missing from the evidence, and any discount, refund, free item or price promise beyond the stated policy.

General outdoor knowledge and advice need no support. Statements that something could not be found, and refusals, are always acceptable. Quote each unsupported statement briefly and say what is wrong with it. If everything is supported, return an empty list."""


def _verifier_prompt(state: AgentState, catalog: Catalog, signals: dict[str, Any]) -> str:
    tool_activity = [
        {"tool": t["name"], "input": t["input"], "output": t["output"]} for t in state["tool_log"]
    ]
    return (
        f"<store_policy>\n{json.dumps(catalog.policies, indent=1)}\n</store_policy>\n\n"
        f"<catalog_product_names>\n{', '.join(catalog.names)}\n</catalog_product_names>\n\n"
        f"<products_looked_up_in_this_conversation>\n{json.dumps(list(state['seen_products'].values()))}\n"
        "</products_looked_up_in_this_conversation>\n\n"
        f"<tool_activity_this_turn>\n{json.dumps(tool_activity)}\n</tool_activity_this_turn>\n\n"
        f"<cart>\n{json.dumps(cart_summary(state['cart']))}\n</cart>\n\n"
        f"<signals>{json.dumps(signals)}</signals>\n\n"
        f"<customer_message>\n{state['user_message']}\n</customer_message>\n\n"
        f"<draft_reply>\n{state['draft']}\n</draft_reply>"
    )
