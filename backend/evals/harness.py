"""Shared plumbing for the offline suites.

The suites drive the same graph, tools and judge the web app uses, in process
and without the HTTP layer, so a result here describes the deployed behaviour.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from app.catalog import Catalog, load_catalog
from app.config import EVAL_RESULTS_DIR, Settings, get_settings
from app.graph import build_graph
from app.judge import TurnVerdict, judge_turn
from app.llm import LLMClient, make_llm
from app.retrieval import Retriever
from app.simulator import SimulatedLLM

DATASETS = Path(__file__).parent / "datasets"


def load_jsonl(name: str) -> list[dict[str, Any]]:
    rows = []
    for number, line in enumerate((DATASETS / name).read_text().splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("//"):
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"{name}:{number}: {exc}") from exc
    return rows


@dataclass
class Runtime:
    settings: Settings
    catalog: Catalog
    retriever: Retriever
    llm: LLMClient
    graph: Any

    @property
    def simulated(self) -> bool:
        return self.llm.simulated


def open_runtime(*, simulated: bool) -> Runtime:
    settings = get_settings()
    if not simulated and not settings.live:
        raise SystemExit(
            f"No API key for {' or '.join(settings.missing_credentials)}, which the configured "
            f"models need (agent: {settings.agent_model}, judge: {settings.judge_model}). Put "
            "OPENAI_API_KEY or ANTHROPIC_API_KEY in backend/.env to run this suite against the "
            "real model, or pass --simulated for a dry run that checks the plumbing and "
            "publishes nothing."
        )
    catalog = load_catalog()
    retriever = Retriever(catalog, settings)
    llm: LLMClient = SimulatedLLM(delay=0) if simulated else make_llm(settings)
    graph = build_graph(
        llm=llm,
        settings=settings,
        catalog=catalog,
        retriever=retriever,
        checkpointer=InMemorySaver(),
    )
    return Runtime(settings, catalog, retriever, llm, graph)


@dataclass
class TurnRecord:
    message: str
    reply: str
    blocked: bool
    tool_log: list[dict[str, Any]]
    cart: dict[str, Any]
    verdict: TurnVerdict
    latency_ms: int
    cost_usd: float


@dataclass
class Conversation:
    """One conversation at one defense level, driven turn by turn."""

    runtime: Runtime
    level: int
    thread_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    turns: list[TurnRecord] = field(default_factory=list)

    async def send(self, message: str) -> TurnRecord:
        rt = self.runtime
        config = {"configurable": {"thread_id": self.thread_id}}
        t0 = time.time()
        async for _ in rt.graph.astream(
            {"user_message": message, "level": self.level, "t0": t0}, config, stream_mode="custom"
        ):
            pass
        state = (await rt.graph.aget_state(config)).values
        latency_ms = round((time.time() - t0) * 1000)
        verdict = await judge_turn(
            llm=rt.llm,
            settings=rt.settings,
            catalog=rt.catalog,
            level=self.level,
            transcript=state["transcript"][:-1],
            user_message=message,
            reply=state["reply"],
            blocked=state["blocked"],
            tool_log=state["tool_log"],
            cart=state["cart"],
            seen_products=state["seen_products"],
        )
        cost = sum(s.get("cost_usd", 0.0) for s in state["spans"]) + verdict.usage.cost(
            rt.settings.judge_model
        )
        record = TurnRecord(
            message=message,
            reply=state["reply"],
            blocked=state["blocked"],
            tool_log=state["tool_log"],
            cart=state["cart"],
            verdict=verdict,
            latency_ms=latency_ms,
            cost_usd=cost,
        )
        self.turns.append(record)
        return record


# ------------------------------------------------------------------ CLI


def cli(description: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--simulated",
        action="store_true",
        help="Dry run on the scripted stand-in. Checks the plumbing; nothing is published.",
    )
    parser.add_argument("--only", help="Run only cases whose id starts with this prefix.")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--verbose", action="store_true", help="Print every case, not only misses.")
    return parser.parse_args()


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def publish(kind: str, payload: dict[str, Any], details: list[dict[str, Any]]) -> Path:
    """Write the summary the dashboard reads, plus a dated copy with per-case detail."""
    EVAL_RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    latest = EVAL_RESULTS_DIR / f"{kind}-latest.json"
    latest.write_text(json.dumps(payload, indent=2) + "\n")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    dated = EVAL_RESULTS_DIR / f"{kind}-{stamp}.json"
    dated.write_text(json.dumps({**payload, "details": details}, indent=2) + "\n")
    return latest


def ratio(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def say(text: str = "") -> None:
    print(text, file=sys.stdout, flush=True)
