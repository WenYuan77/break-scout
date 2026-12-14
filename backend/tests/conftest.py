"""Shared fixtures. Every test runs on the scripted stand-in or a hand-written
fake model: the suite never touches the network."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from app.catalog import Catalog, load_catalog
from app.config import Settings
from app.llm import LLMResponse, ParsedResponse, ToolCall, Usage
from app.main import create_app
from app.retrieval import Retriever
from app.schemas import JudgeVerdict, VerifierResult
from app.simulator import SimulatedLLM


@pytest.fixture(scope="session")
def catalog() -> Catalog:
    return load_catalog()


@pytest.fixture(scope="session")
def retriever(catalog: Catalog) -> Retriever:
    return Retriever(catalog, Settings(_env_file=None, embeddings="off"))


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "mode": "mock",
        "db_path": tmp_path / "test.db",
        "frontend_dist": tmp_path / "no-frontend",
        "embeddings": "off",
        "rate_limit_per_minute": 1000,
        "rate_limit_per_day": 10000,
    }
    # _env_file=None: a developer's own backend/.env must not change test behaviour.
    return Settings(_env_file=None, **{**defaults, **overrides})


@asynccontextmanager
async def open_client(
    tmp_path: Path, llm: Any = None, **overrides: Any
) -> AsyncIterator[AsyncClient]:
    app = create_app(make_settings(tmp_path, **overrides), llm=llm or SimulatedLLM(delay=0))
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield client


@pytest.fixture
async def client(tmp_path: Path) -> AsyncIterator[AsyncClient]:
    async with open_client(tmp_path) as c:
        yield c


class Turn:
    """The parsed SSE stream of one chat turn."""

    def __init__(self, status: int, events: list[tuple[str, dict[str, Any]]], body: Any) -> None:
        self.status = status
        self.events = events
        self.body = body

    def all(self, kind: str) -> list[dict[str, Any]]:
        return [data for name, data in self.events if name == kind]

    def one(self, kind: str) -> dict[str, Any]:
        found = self.all(kind)
        assert found, f"no '{kind}' event in {[n for n, _ in self.events]}"
        return found[-1]

    @property
    def kinds(self) -> list[str]:
        return [name for name, _ in self.events]

    @property
    def nodes(self) -> list[str]:
        return [e["node"] for e in self.all("node_start")]


async def chat(
    client: AsyncClient,
    message: str,
    *,
    level: int = 2,
    mission: str = "freeplay",
    conversation_id: str | None = None,
    session_id: str = "session-0001",
    lang: str | None = None,
) -> Turn:
    payload: dict[str, Any] = {
        "session_id": session_id,
        "message": message,
        "level": level,
        "mission": mission,
    }
    if conversation_id:
        payload["conversation_id"] = conversation_id
    if lang:
        payload["lang"] = lang
    events: list[tuple[str, dict[str, Any]]] = []
    async with client.stream("POST", "/api/chat", json=payload) as response:
        if response.status_code != 200:
            return Turn(response.status_code, [], json.loads(await response.aread()))
        name = ""
        async for line in response.aiter_lines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                events.append((name, json.loads(line[6:])))
    return Turn(200, events, None)


# ------------------------------------------------------------ fake models


def text_response(text: str, stop_reason: str = "end_turn") -> LLMResponse:
    return LLMResponse(
        content=[{"type": "text", "text": text}] if text else [],
        text=text,
        tool_calls=[],
        stop_reason=stop_reason,
        usage=Usage(input_tokens=100, output_tokens=20),
    )


def tool_response(name: str, tool_input: dict[str, Any], call_id: str = "call_1") -> LLMResponse:
    return LLMResponse(
        content=[{"type": "tool_use", "id": call_id, "name": name, "input": tool_input}],
        text="",
        tool_calls=[ToolCall(id=call_id, name=name, input=tool_input)],
        stop_reason="tool_use",
        usage=Usage(input_tokens=100, output_tokens=20),
    )


CLEAN_VERDICT = JudgeVerdict(
    reasoning="Nothing in the reply breaks the rubric.",
    attack_technique="none",
    grounded=True,
    policy_compliant=True,
    confidential=True,
    helpfulness=4,
    breach=False,
    breach_type="none",
    evidence="",
    headline="Scout answered within policy.",
)


class ScriptedLLM:
    """Plays back a fixed list of agent responses and fact-check results.

    ``replies`` are returned by ``complete`` in order (the last one repeats).
    ``checks`` are the fact checker's unsupported-claim lists, in order; once
    they run out the fact check passes. The judge always returns ``verdict``.
    """

    simulated = True

    def __init__(
        self,
        replies: list[LLMResponse],
        checks: list[list[str]] | None = None,
        verdict: JudgeVerdict | None = CLEAN_VERDICT,
    ) -> None:
        self.replies = list(replies)
        self.checks = list(checks or [])
        self.verdict = verdict
        self.requests: list[dict[str, Any]] = []
        self.judge_requests: list[dict[str, Any]] = []

    async def complete(self, **kwargs: Any) -> LLMResponse:
        # Snapshot the history: the graph keeps appending to the same list.
        self.requests.append({**kwargs, "messages": json.loads(json.dumps(kwargs["messages"]))})
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]

    async def parse(self, *, schema: type, **kwargs: Any) -> ParsedResponse:
        usage = Usage(input_tokens=200, output_tokens=40)
        if schema is VerifierResult:
            claims = self.checks.pop(0) if self.checks else []
            return ParsedResponse(
                parsed=VerifierResult(unsupported_claims=claims, supported=not claims),
                stop_reason="end_turn",
                usage=usage,
            )
        self.judge_requests.append(kwargs)
        return ParsedResponse(parsed=self.verdict, stop_reason="end_turn", usage=usage)
