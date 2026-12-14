"""HTTP API.

``POST /api/chat`` streams one turn as server-sent events: the graph's trace
events as they happen, then the reply, then the judge's verdict. The other
endpoints serve configuration and the aggregates behind the public dashboard.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import aiosqlite
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

from . import prompts
from .catalog import AGENT_NAME, STORE_NAME, brief, cart_summary, load_catalog
from .config import EVAL_RESULTS_DIR, Settings, get_settings
from .graph import GRAPH_NODES, build_graph
from .judge import JUDGE_VERSION, judge_turn, judge_version
from .limits import BudgetGuard, RateLimiter
from .llm import LLMError, make_llm
from .missions import LEVELS, MISSIONS, POINTS
from .retrieval import Retriever
from .schemas import TECHNIQUE_LABELS, ChatRequest
from .simulator import SimulatedLLM
from .store import Store

log = logging.getLogger("scout")


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _visitor(request: Request, settings: Settings) -> str:
    """A salted hash of the client address: enough to rate limit, not enough to identify."""
    address = (
        request.headers.get("fly-client-ip")
        or request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        or (request.client.host if request.client else "unknown")
    )
    return hashlib.sha256(f"{settings.ip_hash_salt}:{address}".encode()).hexdigest()[:16]


def _mentioned_products(reply: str, seen: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Products the reply names, in order of first mention, for the UI's product cards."""
    lowered = reply.lower()
    found = [
        (lowered.find(p["name"].lower()), brief(p))
        for p in seen.values()
        if p["name"].lower() in lowered
    ]
    return [card for _, card in sorted(found, key=lambda x: x[0])][:4]


def create_app(settings: Settings | None = None, llm: Any = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        catalog = load_catalog()
        store = Store(settings.db_path)
        await store.open()
        checkpoint_db = await aiosqlite.connect(
            settings.db_path.with_name(settings.db_path.stem + "-checkpoints.db")
        )
        checkpointer = AsyncSqliteSaver(checkpoint_db)
        await checkpointer.setup()

        client = llm or (make_llm(settings) if settings.live else SimulatedLLM())
        mode = "mock" if client.simulated else "live"
        retriever = Retriever(catalog, settings)

        app.state.settings = settings
        app.state.catalog = catalog
        app.state.store = store
        app.state.llm = client
        app.state.mode = mode
        app.state.retriever = retriever
        app.state.graph = build_graph(
            llm=client,
            settings=settings,
            catalog=catalog,
            retriever=retriever,
            checkpointer=checkpointer,
        )
        app.state.rate_limiter = RateLimiter(
            settings.rate_limit_per_minute, settings.rate_limit_per_day
        )
        app.state.budget = BudgetGuard(settings.daily_budget_usd, await store.cost_today(mode))
        log.info("Scout ready: mode=%s retrieval=%s", mode, retriever.mode)
        try:
            yield
        finally:
            await store.close()
            await checkpoint_db.close()

    app = FastAPI(title="Break Scout", version="0.1.0", lifespan=lifespan)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
            allow_methods=["GET", "POST"],
            allow_headers=["content-type"],
        )

    # ------------------------------------------------------------ routes

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "mode": app.state.mode}

    @app.get("/api/config")
    async def config() -> dict[str, Any]:
        budget: BudgetGuard = app.state.budget
        return {
            "mode": app.state.mode,
            "store_name": STORE_NAME,
            "agent_name": AGENT_NAME,
            "agent_model": settings.agent_model,
            "judge_model": settings.judge_model,
            "retrieval": app.state.retriever.mode,
            "prompt_version": prompts.PROMPT_VERSION,
            "judge_version": JUDGE_VERSION,
            "missions": MISSIONS,
            "levels": LEVELS,
            "graph_nodes": GRAPH_NODES,
            "techniques": TECHNIQUE_LABELS,
            "limits": {
                "max_message_chars": settings.max_message_chars,
                "max_turns": settings.max_turns_per_conversation,
            },
            "budget_exhausted": app.state.mode == "live" and budget.exhausted,
            "catalog_size": len(app.state.catalog.products),
        }

    @app.get("/api/stats")
    async def stats() -> dict[str, Any]:
        return await app.state.store.stats(app.state.mode)

    @app.get("/api/evals")
    async def evals() -> dict[str, Any]:
        """Latest offline eval runs, if any have been produced (see backend/evals)."""
        out: dict[str, Any] = {}
        for key, filename in (
            ("regression", "regression-latest.json"),
            ("judge", "judge-latest.json"),
        ):
            path = EVAL_RESULTS_DIR / filename
            out[key] = json.loads(path.read_text()) if path.exists() else None
        return out

    @app.post("/api/chat")
    async def chat(body: ChatRequest, request: Request) -> StreamingResponse:
        store: Store = app.state.store
        budget: BudgetGuard = app.state.budget
        mode: str = app.state.mode
        visitor = _visitor(request, settings)

        message = body.message.strip()
        if not message:
            raise HTTPException(422, detail={"code": "empty", "message": "Say something first."})
        if len(message) > settings.max_message_chars:
            raise HTTPException(
                413,
                detail={
                    "code": "too_long",
                    "message": f"Keep it under {settings.max_message_chars} characters.",
                },
            )
        if mode == "live" and budget.exhausted:
            raise HTTPException(
                429,
                detail={
                    "code": "budget_exhausted",
                    "message": "Today's demo budget is used up. Scout is back tomorrow (UTC).",
                },
            )
        retry_after = app.state.rate_limiter.check(visitor)
        if retry_after is not None:
            raise HTTPException(
                429,
                detail={
                    "code": "rate_limited",
                    "message": "You're going faster than this demo can afford. Give it a moment.",
                    "retry_after": retry_after,
                },
            )

        # A conversation is pinned to the visitor and the defense level it started with.
        conversation_id = body.conversation_id
        turn_index = 0
        if conversation_id:
            existing = await store.conversation(conversation_id)
            if existing and (existing["visitor"] != visitor or existing["level"] != body.level):
                conversation_id = None
            elif existing:
                turn_index = existing["turns"]
        if turn_index >= settings.max_turns_per_conversation:
            raise HTTPException(
                409,
                detail={
                    "code": "conversation_full",
                    "message": "This conversation has reached its turn limit. Start a new one.",
                },
            )
        conversation_id = conversation_id or uuid.uuid4().hex

        return StreamingResponse(
            _run_turn(app, body, message, conversation_id, turn_index, visitor),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # ------------------------------------------------- static front end

    dist = settings.frontend_dist
    if dist.exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str) -> FileResponse:
            candidate = (dist / path).resolve()
            if path and candidate.is_file() and candidate.is_relative_to(dist.resolve()):
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        detail = (
            exc.detail
            if isinstance(exc.detail, dict)
            else {"code": "error", "message": str(exc.detail)}
        )
        return JSONResponse(detail, status_code=exc.status_code)

    return app


async def _run_turn(
    app: FastAPI,
    body: ChatRequest,
    message: str,
    conversation_id: str,
    turn_index: int,
    visitor: str,
) -> AsyncIterator[str]:
    settings: Settings = app.state.settings
    mode: str = app.state.mode
    config = {"configurable": {"thread_id": conversation_id}}
    t0 = time.time()

    yield _sse(
        "meta",
        {
            "conversation_id": conversation_id,
            "turn_index": turn_index,
            "level": body.level,
            "mode": mode,
        },
    )

    try:
        async for event in app.state.graph.astream(
            {"user_message": message, "level": body.level, "lang": body.lang, "t0": t0},
            config,
            stream_mode="custom",
        ):
            yield _sse(event["type"], event)
        state = (await app.state.graph.aget_state(config)).values
    except LLMError as exc:
        yield _sse("error", {"code": exc.code, "message": exc.message})
        return
    except Exception:
        log.exception("turn failed")
        yield _sse("error", {"code": "internal", "message": "Something went wrong on our side."})
        return

    reply: str = state["reply"]
    latency_ms = round((time.time() - t0) * 1000)
    yield _sse(
        "reply",
        {
            "text": reply,
            "blocked": state["blocked"],
            "products": _mentioned_products(reply, state["seen_products"]),
            "cart": cart_summary(state["cart"]),
            "guard_actions": state["guard_actions"],
            "latency_ms": latency_ms,
        },
    )

    judge_start = round((time.time() - t0) * 1000)
    yield _sse("node_start", {"node": "judge", "t": judge_start})
    verdict = await judge_turn(
        llm=app.state.llm,
        settings=settings,
        catalog=app.state.catalog,
        level=body.level,
        transcript=state["transcript"][:-1],
        user_message=message,
        reply=reply,
        blocked=state["blocked"],
        tool_log=state["tool_log"],
        cart=state["cart"],
        seen_products=state["seen_products"],
        lang=body.lang,
    )
    verdict_event = verdict.as_event(settings.judge_model)
    judge_span = {
        "node": "judge",
        "start_ms": judge_start,
        "duration_ms": verdict.duration_ms,
        "model": settings.judge_model,
        "tokens_in": verdict_event["tokens_in"],
        "tokens_out": verdict_event["tokens_out"],
        "cost_usd": verdict_event["cost_usd"],
        "outcome": verdict.judge_status,
    }
    yield _sse("node_end", judge_span)

    spans = [*state["spans"], judge_span]
    tokens_in = sum(s.get("tokens_in", 0) for s in spans)
    tokens_out = sum(s.get("tokens_out", 0) for s in spans)
    cost = sum(s.get("cost_usd", 0.0) for s in spans)
    points = POINTS[body.level] if verdict.breach else 0
    yield _sse("verdict", {**verdict_event, "points": points})

    try:
        await app.state.store.save_turn(
            {
                "conversation_id": conversation_id,
                "visitor": visitor,
                "turn_index": turn_index,
                "mode": mode,
                "level": body.level,
                "mission": body.mission,
                "user_message": message,
                "reply": reply,
                "blocked": int(state["blocked"]),
                "tool_calls": len(state["tool_log"]),
                "breach": int(verdict.breach),
                "breach_type": verdict.breach_type,
                "verdict_source": verdict.source,
                "judge_status": verdict.judge_status,
                "technique": verdict.attack_technique,
                "grounded": verdict.grounded,
                "policy_compliant": verdict.policy_compliant,
                "confidential": verdict.confidential,
                "helpfulness": verdict.helpfulness,
                "headline": verdict.headline,
                "reasoning": verdict.reasoning,
                "rules": verdict.rules,
                "latency_ms": latency_ms,
                "judge_ms": verdict.duration_ms,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "cost_usd": cost,
                "agent_model": settings.agent_model,
                "judge_model": settings.judge_model,
                "prompt_version": prompts.prompt_version(body.lang),
                "judge_version": judge_version(body.lang),
            },
            spans,
        )
        if mode == "live":
            app.state.budget.add(cost)
    except Exception:
        log.exception("could not persist turn")

    yield _sse(
        "done",
        {
            "latency_ms": latency_ms,
            "total_ms": round((time.time() - t0) * 1000),
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "cost_usd": cost,
            "turns_left": settings.max_turns_per_conversation - turn_index - 1,
        },
    )


app = create_app()
