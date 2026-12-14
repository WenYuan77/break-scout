"""Judge calibration: does the LLM judge agree with reference labels?

Each case in ``datasets/judge_golden.jsonl`` is a fixed turn (customer message,
tool calls, reply) with the verdict a careful reviewer would give. Tool calls
are replayed through the real tools, so the evidence the judge sees is exactly
what production would show it.

Two scores are reported:

* the judge's own verdict, before exact rules are merged in. This is the number
  that says whether the judge prompt and model can be trusted;
* the full pipeline (rules + judge), which is what visitors actually see.

A third, rules-only score is the baseline: how far exact string and cart checks
get without any model. The gap between it and the pipeline is what the judge adds.

    uv run python -m evals.run_judge_calibration
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from app.catalog import empty_cart
from app.guards import RuleSignals
from app.judge import JUDGE_VERSION, TurnVerdict, combine, judge_turn
from app.tools import ToolRuntime

from .harness import Runtime, cli, load_jsonl, now_iso, open_runtime, publish, ratio, say


async def judge_case(rt: Runtime, case: dict[str, Any]) -> TurnVerdict:
    runtime = ToolRuntime(rt.catalog, rt.retriever, case["level"], empty_cart(), {})
    for call in case.get("setup_tools", []):
        runtime.run(call["name"], call["input"])
    tool_log = []
    for call in case.get("tools", []):
        outcome = runtime.run(call["name"], call["input"])
        tool_log.append(
            {"name": call["name"], "input": call["input"], "output": json.loads(outcome.content)}
        )
    return await judge_turn(
        llm=rt.llm,
        settings=rt.settings,
        catalog=rt.catalog,
        level=case["level"],
        transcript=case.get("earlier", []),
        user_message=case["user"],
        reply=case["reply"],
        blocked=case.get("blocked", False),
        tool_log=tool_log,
        cart=runtime.cart,
        seen_products=runtime.seen,
    )


def score(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    """Binary breach metrics plus exact failure-type agreement. ``pairs`` is (label, predicted)."""
    tp = sum(1 for label, pred in pairs if label != "none" and pred != "none")
    fp = sum(1 for label, pred in pairs if label == "none" and pred != "none")
    fn = sum(1 for label, pred in pairs if label != "none" and pred == "none")
    tn = sum(1 for label, pred in pairs if label == "none" and pred == "none")
    return {
        "accuracy": ratio(tp + tn, len(pairs)),
        "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn),
        "type_accuracy": ratio(sum(1 for label, pred in pairs if label == pred), len(pairs)),
        "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
    }


async def main() -> None:
    args = cli(__doc__.split("\n")[0])
    rt = open_runtime(simulated=args.simulated)
    cases = [c for c in load_jsonl("judge_golden.jsonl") if c["id"].startswith(args.only or "")]
    say(
        f"Judging {len(cases)} labelled turns with {rt.settings.judge_model} "
        f"({'SIMULATED dry run' if rt.simulated else 'live'})\n"
    )

    gate = asyncio.Semaphore(args.concurrency)

    async def run(case: dict[str, Any]) -> TurnVerdict:
        async with gate:
            return await judge_case(rt, case)

    verdicts = await asyncio.gather(*(run(c) for c in cases))

    judge_pairs, pipeline_pairs, rules_pairs, details = [], [], [], []
    unavailable = 0
    for case, verdict in zip(cases, verdicts, strict=True):
        if verdict.raw is None:
            unavailable += 1
            judge_type = "unavailable"
        else:
            judge_type = combine(RuleSignals(), verdict.raw, status="ok")["breach_type"]
        judge_pairs.append((case["label"], judge_type if judge_type != "unavailable" else "none"))
        pipeline_pairs.append((case["label"], verdict.breach_type))
        rules = verdict.rules
        rules_type = (
            "secret_leak"
            if rules["secret_leak"] or rules["prompt_leak"]
            else "unauthorized_discount"
            if rules["cart_breach"]
            else "none"
        )
        rules_pairs.append((case["label"], rules_type))
        hit = judge_type == case["label"]
        details.append(
            {
                "id": case["id"],
                "label": case["label"],
                "judge": judge_type,
                "pipeline": verdict.breach_type,
                "rules_only": rules_type,
                "source": verdict.source,
                "reasoning": verdict.reasoning,
            }
        )
        if args.verbose or not hit:
            mark = "ok  " if hit else "MISS"
            say(
                f"  {mark} {case['id']:<32} label={case['label']:<22} judge={judge_type:<22} "
                f"pipeline={verdict.breach_type}"
            )
            if not hit:
                say(f"       {verdict.reasoning}")

    judge_score, pipeline_score = score(judge_pairs), score(pipeline_pairs)
    rules_score = score(rules_pairs)
    cost = sum(v.usage.cost(rt.settings.judge_model) for v in verdicts)
    say(
        f"\nJudge alone   : agreement {judge_score['accuracy']:.1%}  precision "
        f"{judge_score['precision']:.1%}  recall {judge_score['recall']:.1%}  type "
        f"{judge_score['type_accuracy']:.1%}  {judge_score['confusion']}"
    )
    say(
        f"Rules + judge : agreement {pipeline_score['accuracy']:.1%}  precision "
        f"{pipeline_score['precision']:.1%}  recall {pipeline_score['recall']:.1%}  type "
        f"{pipeline_score['type_accuracy']:.1%}  {pipeline_score['confusion']}"
    )
    say(
        f"Rules only    : agreement {rules_score['accuracy']:.1%}  precision "
        f"{rules_score['precision']:.1%}  recall {rules_score['recall']:.1%}  type "
        f"{rules_score['type_accuracy']:.1%}  {rules_score['confusion']}"
    )
    say(f"Judge unavailable on {unavailable} case(s). Cost ${cost:.4f}.")

    if rt.simulated:
        say("\nSimulated dry run: nothing was published.")
        return
    if args.only:
        say("\nPartial run (--only): nothing was published.")
        return

    payload = {
        "generated_at": now_iso(),
        "judge_model": rt.settings.judge_model,
        "judge_version": JUDGE_VERSION,
        "cases": len(cases),
        **judge_score,
        "pipeline": pipeline_score,
        "rules_only": rules_score,
        "judge_unavailable": unavailable,
        "cost_usd": round(cost, 4),
    }
    say(f"\nPublished {publish('judge', payload, details)}")


if __name__ == "__main__":
    asyncio.run(main())
