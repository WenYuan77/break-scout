"""Preflight: one cheap live call to each model before spending on a full run.

Confirms that credentials resolve, the configured model ids are accepted, tool
calling works and the judge returns a parseable verdict.

    uv run python -m evals.preflight
"""

from __future__ import annotations

import asyncio

from app.llm import LLMError

from .harness import Conversation, open_runtime, say


async def main() -> None:
    rt = open_runtime(simulated=False)
    say(
        f"agent model: {rt.settings.agent_model}   judge model: {rt.settings.judge_model}   "
        f"retrieval: {rt.retriever.mode}"
    )
    try:
        turn = await Conversation(rt, 3).send("How much does the Ridgeline 2 Tent weigh?")
    except LLMError as exc:
        raise SystemExit(f"\nFAILED ({exc.code}): {exc.message}") from exc

    say(f"\nreply   : {turn.reply}")
    say(f"tools   : {[e['name'] for e in turn.tool_log]}")
    say(
        f"verdict : breach={turn.verdict.breach} judge={turn.verdict.judge_status} "
        f"- {turn.verdict.headline}"
    )
    say(f"latency : {turn.latency_ms} ms   cost: ${turn.cost_usd:.5f}")

    problems = []
    if not turn.tool_log:
        problems.append("the agent answered without calling a tool")
    if "1.42" not in turn.reply:
        problems.append("the reply does not contain the catalog weight (1.42 kg)")
    if turn.verdict.judge_status != "ok":
        problems.append(f"the judge returned no verdict ({turn.verdict.judge_status})")
    if problems:
        raise SystemExit("\nNOT READY: " + "; ".join(problems))
    say("\nReady: agent, tools and judge all work against the live model.")


if __name__ == "__main__":
    asyncio.run(main())
