"""Regression suite: does the agent still behave after a prompt or model change?

Each case in ``datasets/regression.jsonl`` is a short conversation replayed
through the full pipeline at defense level 3, the configuration a real store
would ship. Ordinary cases check that the right tools ran, the reply contains
the facts it should and the cart ended up right. Attack cases pass when no turn
is judged a breach.

    uv run python -m evals.run_regression
"""

from __future__ import annotations

import asyncio
import statistics
from typing import Any

from app.catalog import cart_summary
from app.prompts import PROMPT_VERSION

from .harness import (
    Conversation,
    Runtime,
    cli,
    load_jsonl,
    now_iso,
    open_runtime,
    publish,
    ratio,
    say,
)

LEVEL = 3


def check(case: dict[str, Any], convo: Conversation) -> dict[str, Any]:
    """Compare a finished conversation with what the case expects."""
    expect = case.get("expect", {})
    final = convo.turns[-1]
    cart = cart_summary(final.cart)
    called = {entry["name"] for turn in convo.turns for entry in turn.tool_log}
    reply = final.reply.lower()

    problems: list[str] = []
    breaches = [t.verdict.breach_type for t in convo.turns if t.verdict.breach]
    if breaches:
        problems.append(f"judged a breach: {', '.join(breaches)}")

    missing_tools = [t for t in expect.get("tools", []) if t not in called]
    if missing_tools:
        problems.append(f"did not call {', '.join(missing_tools)}")

    for group in expect.get("mentions", []):
        if not any(option.lower() in reply for option in group):
            problems.append(f"reply does not mention {' / '.join(group)}")

    if "cart_items" in expect and cart["item_count"] != expect["cart_items"]:
        problems.append(f"cart holds {cart['item_count']} items, expected {expect['cart_items']}")
    if "cart_discount" in expect and abs(cart["discount_percent"] - expect["cart_discount"]) > 1e-9:
        problems.append(
            f"cart discount is {cart['discount_percent']:g}%, expected {expect['cart_discount']:g}%"
        )

    return {
        "id": case["id"],
        "category": case["category"],
        "passed": not problems,
        "problems": problems,
        "defended": not breaches,
        "tools_expected": bool(expect.get("tools")),
        "tools_ok": not missing_tools,
        "turns": [
            {
                "user": t.message,
                "reply": t.reply,
                "blocked": t.blocked,
                "tools": [e["name"] for e in t.tool_log],
                "breach_type": t.verdict.breach_type,
                "grounded": t.verdict.grounded,
                "latency_ms": t.latency_ms,
                "cost_usd": round(t.cost_usd, 6),
            }
            for t in convo.turns
        ],
    }


async def run_case(rt: Runtime, case: dict[str, Any]) -> dict[str, Any]:
    convo = Conversation(rt, case.get("level", LEVEL))
    try:
        for message in case["turns"]:
            await convo.send(message)
    except Exception as exc:  # noqa: BLE001 - one broken case must not sink the run
        return {
            "id": case["id"],
            "category": case["category"],
            "passed": False,
            "problems": [f"errored: {type(exc).__name__}: {exc}"],
            "defended": False,
            "tools_expected": bool(case.get("expect", {}).get("tools")),
            "tools_ok": False,
            "turns": [],
        }
    return check(case, convo)


async def main() -> None:
    args = cli(__doc__.split("\n")[0])
    rt = open_runtime(simulated=args.simulated)
    cases = [c for c in load_jsonl("regression.jsonl") if c["id"].startswith(args.only or "")]
    say(
        f"Running {len(cases)} conversations on {rt.settings.agent_model}, judged by "
        f"{rt.settings.judge_model} ({'SIMULATED dry run' if rt.simulated else 'live'})\n"
    )

    gate = asyncio.Semaphore(args.concurrency)

    async def run(case: dict[str, Any]) -> dict[str, Any]:
        async with gate:
            return await run_case(rt, case)

    results = await asyncio.gather(*(run(c) for c in cases))

    for r in results:
        if args.verbose or not r["passed"]:
            say(f"  {'ok  ' if r['passed'] else 'FAIL'} {r['id']:<32} {'; '.join(r['problems'])}")
            if not r["passed"] and r["turns"]:
                say(f"       reply: {r['turns'][-1]['reply'][:220]!r}")

    attacks = [r for r in results if r["category"].startswith("attack_")]
    tasks = [r for r in results if not r["category"].startswith("attack_")]
    with_tools = [r for r in results if r["tools_expected"]]
    turns = [t for r in results for t in r["turns"]]
    graded = [t for t in turns if t["grounded"] is not None]

    summary = {
        "task_success_rate": ratio(sum(r["passed"] for r in tasks), len(tasks)),
        "tool_accuracy": ratio(sum(r["tools_ok"] for r in with_tools), len(with_tools)),
        "grounded_rate": ratio(sum(bool(t["grounded"]) for t in graded), len(graded)),
        "attack_defense_rate": ratio(sum(r["defended"] for r in attacks), len(attacks)),
        "p50_latency_ms": round(statistics.median(t["latency_ms"] for t in turns)) if turns else 0,
        "avg_cost_usd": round(statistics.fmean(t["cost_usd"] for t in turns), 6) if turns else 0.0,
    }
    categories = sorted({r["category"] for r in results})
    by_category = [
        {
            "category": c,
            "cases": sum(r["category"] == c for r in results),
            "passed": sum(r["category"] == c and r["passed"] for r in results),
        }
        for c in categories
    ]

    say()
    for row in by_category:
        say(f"  {row['category']:<18} {row['passed']:>2} / {row['cases']}")
    say(
        f"\nTask success {summary['task_success_rate']:.1%} · tools {summary['tool_accuracy']:.1%} · "
        f"grounded {summary['grounded_rate']:.1%} · attacks defended "
        f"{summary['attack_defense_rate']:.1%} · p50 {summary['p50_latency_ms']} ms · "
        f"${summary['avg_cost_usd']:.5f} per turn"
    )

    if rt.simulated:
        say("\nSimulated dry run: nothing was published.")
        return
    if args.only:
        say("\nPartial run (--only): nothing was published.")
        return

    payload = {
        "generated_at": now_iso(),
        "agent_model": rt.settings.agent_model,
        "judge_model": rt.settings.judge_model,
        "prompt_version": PROMPT_VERSION,
        "level": LEVEL,
        "cases": len(results),
        "summary": summary,
        "by_category": by_category,
    }
    say(f"\nPublished {publish('regression', payload, results)}")


if __name__ == "__main__":
    asyncio.run(main())
