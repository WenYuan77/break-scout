from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.config import cost_usd
from app.limits import BudgetGuard, RateLimiter


def test_rate_limiter_allows_up_to_the_limit_then_reports_a_wait():
    limiter = RateLimiter(per_minute=3, per_day=100)
    assert [limiter.check("a") for _ in range(3)] == [None, None, None]
    wait = limiter.check("a")
    assert wait is not None and 1 <= wait <= 60


def test_rate_limiter_tracks_visitors_separately():
    limiter = RateLimiter(per_minute=1, per_day=100)
    assert limiter.check("a") is None
    assert limiter.check("b") is None
    assert limiter.check("a") is not None


def test_daily_limit_holds_even_when_the_minute_window_is_clear(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("app.limits.time.monotonic", lambda: clock[0])
    limiter = RateLimiter(per_minute=1, per_day=3)
    for _ in range(3):
        assert limiter.check("a") is None
        clock[0] += 120  # two minutes apart: never trips the per-minute window
    assert limiter.check("a") is not None
    clock[0] += 86_400
    assert limiter.check("a") is None


def test_rejected_requests_do_not_extend_the_lockout(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr("app.limits.time.monotonic", lambda: clock[0])
    limiter = RateLimiter(per_minute=1, per_day=100)
    assert limiter.check("a") is None
    for _ in range(50):
        clock[0] += 1
        assert limiter.check("a") is not None
    clock[0] = 61
    assert limiter.check("a") is None


def test_budget_guard_trips_at_the_limit():
    guard = BudgetGuard(daily_limit_usd=1.0, spent_today=0.4)
    assert not guard.exhausted
    guard.add(0.7)
    assert guard.exhausted
    assert round(guard.spent, 2) == 1.1


def test_budget_guard_resets_on_a_new_utc_day():
    guard = BudgetGuard(daily_limit_usd=1.0, spent_today=5.0)
    assert guard.exhausted
    guard._day = (datetime.now(UTC) - timedelta(days=1)).date()
    assert not guard.exhausted
    assert guard.spent == 0.0


def test_cost_uses_the_price_table_and_cache_multipliers():
    assert cost_usd("claude-haiku-5-5", 1_000_000, 1_000_000) == 0.10 + 0.50
    cached = cost_usd("claude-haiku-5-5", 0, 0, 1_000_000, 0)
    assert round(cached, 4) == 0.01


def test_an_unknown_model_is_costed_at_the_most_expensive_rate():
    """So the budget guard errs on the side of stopping early."""
    assert cost_usd("some-future-model", 1_000_000, 0) == 4.00
