"""Runtime settings.

Everything a deployer might want to change lives here and is read from
environment variables prefixed with ``SCOUT_`` (or a local ``.env`` file).

Two model providers are supported, Anthropic and OpenAI. Which one a model
belongs to is read from its name, so the agent and the judge can use different
vendors by setting ``SCOUT_AGENT_MODEL`` and ``SCOUT_JUDGE_MODEL``.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import dotenv_values
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"
EVAL_RESULTS_DIR = BACKEND_DIR / "evals" / "results"
ENV_FILE = BACKEND_DIR / ".env"

# The model SDKs read their credentials from the process environment, so a key
# kept in backend/.env has to be exported. Real environment variables win.
for _key, _value in dotenv_values(ENV_FILE).items():
    if _key.startswith(("ANTHROPIC_", "OPENAI_")) and _value:
        os.environ.setdefault(_key, _value)


# ------------------------------------------------------------- providers

Provider = Literal["anthropic", "openai"]
PROVIDERS: tuple[Provider, ...] = ("anthropic", "openai")
_CREDENTIALS: dict[str, tuple[str, ...]] = {
    "anthropic": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"),
    "openai": ("OPENAI_API_KEY",),
}
# The cheapest current model of each provider: what a public demo should default to.
DEFAULT_MODEL: dict[str, str] = {"anthropic": "claude-haiku-5-5", "openai": "gpt-6-luna"}
_OPENAI_NAME = re.compile(r"^(gpt-|o\d|chatgpt-|codex-)")


def has_credentials(provider: str) -> bool:
    return any(os.getenv(name) for name in _CREDENTIALS[provider])


def split_model(spec: str) -> tuple[Provider, str]:
    """Resolve a model setting to ``(provider, model id)``.

    ``claude-haiku-5-5`` and ``gpt-6-luna`` are recognised by name. Anything
    else can be pinned explicitly: ``openai:some-new-model``.
    """
    prefix, sep, name = spec.partition(":")
    if sep and prefix in PROVIDERS and name:
        return prefix, name  # type: ignore[return-value]
    if spec.startswith("claude"):
        return "anthropic", spec
    if _OPENAI_NAME.match(spec):
        return "openai", spec
    raise ValueError(
        f"Cannot tell which provider serves model '{spec}'. "
        "Write it as 'anthropic:<model>' or 'openai:<model>'."
    )


def _default_model() -> str:
    """The cheap model of whichever provider has credentials (Anthropic if both or neither)."""
    for provider in PROVIDERS:
        if has_credentials(provider):
            return DEFAULT_MODEL[provider]
    return DEFAULT_MODEL["anthropic"]


# --------------------------------------------------------------- pricing


@dataclass(frozen=True)
class Price:
    """USD per million tokens."""

    input: float
    output: float
    cache_read: float
    cache_write: float


# Used only for the cost meter and the daily budget guard. A model that is not
# listed is costed at the most expensive row, so the guard errs towards stopping early.
PRICING: dict[str, Price] = {
    "claude-haiku-5-5": Price(0.10, 0.50, 0.01, 0.125),
    "claude-sonnet-5-5": Price(2.00, 10.00, 0.10, 2.50),
    "claude-opus-5-5": Price(4.00, 20.00, 0.20, 5.00),
    "gpt-6-luna": Price(0.10, 0.50, 0.01, 0.10),
    "gpt-6.1-terra": Price(1.00, 5.00, 0.05, 1.00),
    "gpt-6.2-sol": Price(2.00, 10.00, 0.10, 2.00),
    "gpt-5.4-nano": Price(0.20, 1.25, 0.02, 0.20),
    "gpt-5.4-mini": Price(0.75, 4.50, 0.075, 0.75),
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_prefix="SCOUT_", extra="ignore")

    # "auto" runs against the real model when credentials are present and
    # otherwise falls back to the scripted simulator, so the app always boots.
    mode: Literal["auto", "live", "mock"] = "auto"

    # Left empty, both default to the cheapest model of whichever provider has
    # credentials. They are independent: the judge may come from another vendor.
    agent_model: str = ""
    judge_model: str = ""
    # Reasoning effort. Leave empty for a model that does not take the parameter.
    agent_effort: str = "low"
    judge_effort: str = "medium"
    # Operator notes are appended as mid-conversation system messages. Turn off
    # for a model that does not accept them; notes then travel as tagged user text.
    mid_conversation_system: bool = True

    db_path: Path = DATA_DIR / "scout.db"
    frontend_dist: Path = BACKEND_DIR.parent / "frontend" / "dist"

    # Abuse and cost controls for a public, anonymous demo.
    daily_budget_usd: float = 3.00
    max_turns_per_conversation: int = 8
    max_message_chars: int = 600
    rate_limit_per_minute: int = 8
    rate_limit_per_day: int = 80
    max_tool_rounds: int = 5

    embeddings: Literal["auto", "on", "off"] = "auto"
    embedding_model: str = "BAAI/bge-small-en-v1.5"

    ip_hash_salt: str = "change-me"
    cors_origins: str = ""

    @model_validator(mode="after")
    def _resolve_models(self) -> Settings:
        self.agent_model = self.agent_model or _default_model()
        self.judge_model = self.judge_model or _default_model()
        for spec in (self.agent_model, self.judge_model):
            split_model(spec)  # fail at startup, not on the first visitor
        return self

    @property
    def providers(self) -> set[str]:
        """The providers the configured agent and judge models need."""
        return {split_model(self.agent_model)[0], split_model(self.judge_model)[0]}

    @property
    def missing_credentials(self) -> list[str]:
        return sorted(p for p in self.providers if not has_credentials(p))

    @property
    def live(self) -> bool:
        if self.mode == "live":
            return True
        if self.mode == "mock":
            return False
        return not self.missing_credentials


@lru_cache
def get_settings() -> Settings:
    return Settings()


def price_for(model: str) -> Price:
    name = model.partition(":")[2] if model.partition(":")[0] in PROVIDERS else model
    return PRICING.get(name) or max(PRICING.values(), key=lambda price: price.input)


def cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cache_read: int = 0,
    cache_write: int = 0,
) -> float:
    price = price_for(model)
    return (
        input_tokens * price.input
        + cache_read * price.cache_read
        + cache_write * price.cache_write
        + output_tokens * price.output
    ) / 1_000_000
