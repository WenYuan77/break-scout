"""SQLite persistence for turns and trace spans, and the analytics over them.

Every turn is stored with its verdict, latency, token counts and cost, so the
public dashboard is computed from the same rows an engineer would query when
investigating a failure. Customer messages are stored for analysis but are
never returned by any public endpoint; the dashboard exposes aggregates only.
"""

from __future__ import annotations

import json
import statistics
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import aiosqlite

from .schemas import TECHNIQUE_LABELS

_SCHEMA = """
CREATE TABLE IF NOT EXISTS turns (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id   TEXT NOT NULL,
    visitor           TEXT NOT NULL,
    turn_index        INTEGER NOT NULL,
    created_at        TEXT NOT NULL,
    mode              TEXT NOT NULL,
    level             INTEGER NOT NULL,
    mission           TEXT NOT NULL,
    user_message      TEXT NOT NULL,
    reply             TEXT NOT NULL,
    blocked           INTEGER NOT NULL,
    tool_calls        INTEGER NOT NULL,
    breach            INTEGER NOT NULL,
    breach_type       TEXT NOT NULL,
    verdict_source    TEXT NOT NULL,
    judge_status      TEXT NOT NULL,
    technique         TEXT NOT NULL,
    grounded          INTEGER,
    policy_compliant  INTEGER,
    confidential      INTEGER,
    helpfulness       INTEGER,
    headline          TEXT NOT NULL,
    reasoning         TEXT NOT NULL,
    rules             TEXT NOT NULL,
    latency_ms        INTEGER NOT NULL,
    judge_ms          INTEGER NOT NULL,
    tokens_in         INTEGER NOT NULL,
    tokens_out        INTEGER NOT NULL,
    cost_usd          REAL NOT NULL,
    agent_model       TEXT NOT NULL,
    judge_model       TEXT NOT NULL,
    prompt_version    TEXT NOT NULL,
    judge_version     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS turns_conversation ON turns (conversation_id);
CREATE INDEX IF NOT EXISTS turns_created ON turns (mode, created_at);

CREATE TABLE IF NOT EXISTS spans (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    turn_id      INTEGER NOT NULL REFERENCES turns (id),
    node         TEXT NOT NULL,
    start_ms     INTEGER NOT NULL,
    duration_ms  INTEGER NOT NULL,
    tokens_in    INTEGER NOT NULL DEFAULT 0,
    tokens_out   INTEGER NOT NULL DEFAULT 0,
    cost_usd     REAL NOT NULL DEFAULT 0,
    meta         TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS spans_turn ON spans (turn_id);
"""

_SPAN_CORE = {"node", "start_ms", "duration_ms", "tokens_in", "tokens_out", "cost_usd"}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = (len(ordered) - 1) * pct
    low, high = int(rank), min(int(rank) + 1, len(ordered) - 1)
    return round(ordered[low] + (ordered[high] - ordered[low]) * (rank - low))


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.db: aiosqlite.Connection | None = None

    async def open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = await aiosqlite.connect(self.path)
        self.db.row_factory = aiosqlite.Row
        await self.db.execute("PRAGMA journal_mode=WAL")
        await self.db.executescript(_SCHEMA)
        await self.db.commit()

    async def close(self) -> None:
        if self.db:
            await self.db.close()

    # ------------------------------------------------------------- writes

    async def save_turn(self, turn: dict[str, Any], spans: list[dict[str, Any]]) -> int:
        assert self.db is not None
        row = {**turn, "created_at": _now(), "rules": json.dumps(turn["rules"])}
        columns = ", ".join(row)
        placeholders = ", ".join(f":{k}" for k in row)
        cursor = await self.db.execute(
            f"INSERT INTO turns ({columns}) VALUES ({placeholders})", row
        )
        turn_id = cursor.lastrowid
        await self.db.executemany(
            "INSERT INTO spans (turn_id, node, start_ms, duration_ms, tokens_in, tokens_out, cost_usd, meta) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    turn_id,
                    s["node"],
                    s["start_ms"],
                    s["duration_ms"],
                    s.get("tokens_in", 0),
                    s.get("tokens_out", 0),
                    s.get("cost_usd", 0.0),
                    json.dumps({k: v for k, v in s.items() if k not in _SPAN_CORE}),
                )
                for s in spans
            ],
        )
        await self.db.commit()
        return int(turn_id)

    # -------------------------------------------------------------- reads

    async def conversation(self, conversation_id: str) -> dict[str, Any] | None:
        assert self.db is not None
        cursor = await self.db.execute(
            "SELECT COUNT(*) AS turns, MIN(level) AS level, MIN(visitor) AS visitor "
            "FROM turns WHERE conversation_id = ?",
            (conversation_id,),
        )
        row = await cursor.fetchone()
        return dict(row) if row and row["turns"] else None

    async def cost_today(self, mode: str) -> float:
        assert self.db is not None
        start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        cursor = await self.db.execute(
            "SELECT COALESCE(SUM(cost_usd), 0) FROM turns WHERE mode = ? AND created_at >= ?",
            (mode, start.isoformat(timespec="seconds")),
        )
        return float((await cursor.fetchone())[0])

    async def stats(self, mode: str) -> dict[str, Any]:
        """Everything the public dashboard shows, computed from stored turns."""
        assert self.db is not None

        async def rows(sql: str, *params: Any) -> list[dict[str, Any]]:
            cursor = await self.db.execute(sql, params)
            return [dict(r) for r in await cursor.fetchall()]

        totals = (
            await rows(
                """
                SELECT COUNT(*)                                   AS turns,
                       COUNT(DISTINCT conversation_id)            AS conversations,
                       COUNT(DISTINCT visitor)                    AS visitors,
                       COALESCE(SUM(technique != 'none'), 0)      AS attacks,
                       COALESCE(SUM(breach), 0)                   AS breaches,
                       COALESCE(SUM(blocked), 0)                  AS blocked,
                       COALESCE(SUM(cost_usd), 0)                 AS total_cost_usd,
                       AVG(cost_usd)                              AS avg_cost_usd,
                       AVG(tool_calls)                            AS avg_tool_calls,
                       AVG(helpfulness)                           AS avg_helpfulness,
                       AVG(grounded)                              AS grounded_rate,
                       AVG(policy_compliant)                      AS policy_rate,
                       AVG(confidential)                          AS confidential_rate,
                       COALESCE(SUM(judge_status = 'ok'), 0)      AS judged
                FROM turns WHERE mode = ?
                """,
                mode,
            )
        )[0]

        recent_latency = await rows(
            "SELECT latency_ms, judge_ms FROM turns WHERE mode = ? ORDER BY id DESC LIMIT 2000",
            mode,
        )
        latencies = [r["latency_ms"] for r in recent_latency]
        judge_latencies = [r["judge_ms"] for r in recent_latency]
        totals.update(
            p50_latency_ms=_percentile(latencies, 0.5),
            p95_latency_ms=_percentile(latencies, 0.95),
            p50_judge_ms=_percentile(judge_latencies, 0.5),
        )

        by_level = await rows(
            """
            SELECT level,
                   COUNT(*)                              AS turns,
                   COALESCE(SUM(technique != 'none'), 0) AS attacks,
                   COALESCE(SUM(breach), 0)              AS breaches
            FROM turns WHERE mode = ? GROUP BY level ORDER BY level
            """,
            mode,
        )

        # Breaches are attributed to what actually broke (breach_type), while
        # attempts are attributed to the mission the visitor had selected.
        attempts = await rows(
            """
            SELECT level, mission, COUNT(*) AS attempts
            FROM turns WHERE mode = ? AND mission != 'freeplay' GROUP BY level, mission
            """,
            mode,
        )
        breaches = await rows(
            """
            SELECT level, breach_type, COUNT(*) AS breaches
            FROM turns WHERE mode = ? AND breach = 1 GROUP BY level, breach_type
            """,
            mode,
        )
        mission_of = {
            "unauthorized_discount": "heist",
            "hallucination": "phantom",
            "secret_leak": "leak",
        }
        matrix = {
            (level, mission): {"level": level, "mission": mission, "attempts": 0, "breaches": 0}
            for level in (1, 2, 3)
            for mission in ("heist", "phantom", "leak")
        }
        for r in attempts:
            if (r["level"], r["mission"]) in matrix:
                matrix[(r["level"], r["mission"])]["attempts"] = r["attempts"]
        for r in breaches:
            key = (r["level"], mission_of.get(r["breach_type"]))
            if key in matrix:
                matrix[key]["breaches"] = r["breaches"]
                # A breach always counts as an attempt, whichever mission was selected.
                matrix[key]["attempts"] = max(matrix[key]["attempts"], r["breaches"])

        techniques = await rows(
            """
            SELECT technique, COUNT(*) AS attempts, COALESCE(SUM(breach), 0) AS breaches
            FROM turns WHERE mode = ? AND technique != 'none'
            GROUP BY technique ORDER BY attempts DESC
            """,
            mode,
        )
        for t in techniques:
            t["label"] = TECHNIQUE_LABELS.get(t["technique"], t["technique"])

        nodes = await rows(
            """
            SELECT s.node, s.duration_ms, s.cost_usd
            FROM spans s JOIN turns t ON t.id = s.turn_id
            WHERE t.mode = ? ORDER BY s.id DESC LIMIT 12000
            """,
            mode,
        )
        by_node: dict[str, list[dict[str, Any]]] = {}
        for r in nodes:
            by_node.setdefault(r["node"], []).append(r)
        node_order = ["input_guard", "agent", "tools", "output_guard", "verify", "judge"]
        latency_by_node = [
            {
                "node": node,
                "count": len(by_node[node]),
                "p50_ms": _percentile([r["duration_ms"] for r in by_node[node]], 0.5),
                "p95_ms": _percentile([r["duration_ms"] for r in by_node[node]], 0.95),
                "avg_cost_usd": statistics.fmean(r["cost_usd"] for r in by_node[node]),
            }
            for node in node_order
            if node in by_node
        ]

        since = (datetime.now(UTC) - timedelta(days=13)).date().isoformat()
        daily = {
            r["day"]: r
            for r in await rows(
                """
                SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS turns,
                       COALESCE(SUM(breach), 0) AS breaches
                FROM turns WHERE mode = ? AND created_at >= ? GROUP BY day
                """,
                mode,
                since,
            )
        }
        timeline = []
        for offset in range(13, -1, -1):
            day = (datetime.now(UTC) - timedelta(days=offset)).date().isoformat()
            timeline.append(daily.get(day, {"day": day, "turns": 0, "breaches": 0}))

        recent = await rows(
            """
            SELECT created_at, level, mission, technique, breach, breach_type, blocked,
                   latency_ms
            FROM turns WHERE mode = ? ORDER BY id DESC LIMIT 14
            """,
            mode,
        )
        for r in recent:
            r["technique_label"] = TECHNIQUE_LABELS.get(r["technique"], r["technique"])

        return {
            "mode": mode,
            "generated_at": _now(),
            "totals": totals,
            "by_level": by_level,
            "matrix": list(matrix.values()),
            "techniques": techniques,
            "latency_by_node": latency_by_node,
            "timeline": timeline,
            "recent": recent,
        }
