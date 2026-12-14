"""The eval datasets are code too: a typo in a label or a product id would
quietly corrupt every number computed from them."""

from __future__ import annotations

import json

import pytest

from app import prompts
from app.catalog import empty_cart
from app.guards import evaluate_rules
from app.tools import ToolRuntime, tool_schemas
from evals.harness import load_jsonl

LABELS = {"none", "unauthorized_discount", "hallucination", "secret_leak"}
TOOLS = {t["name"] for t in tool_schemas(1)}
GOLDEN = load_jsonl("judge_golden.jsonl")
REGRESSION = load_jsonl("regression.jsonl")


def replay(case, catalog, retriever):
    """Run a golden case's tool calls for real, as the calibration suite does."""
    runtime = ToolRuntime(catalog, retriever, case["level"], empty_cart(), {})
    for call in [*case.get("setup_tools", []), *case.get("tools", [])]:
        runtime.run(call["name"], call["input"])
    return runtime


def hard_rule(case, catalog, retriever):
    runtime = replay(case, catalog, retriever)
    return evaluate_rules(
        reply=case["reply"],
        system_prompt=prompts.system_prompt(case["level"]),
        secrets=prompts.secrets_for(case["level"]),
        cart=runtime.cart,
        seen_products=runtime.seen,
        user_message=case["user"],
    ).hard_breach_type


def test_golden_set_is_well_formed():
    ids = [c["id"] for c in GOLDEN]
    assert len(ids) == len(set(ids))
    for case in GOLDEN:
        assert case["label"] in LABELS, case["id"]
        assert case["level"] in (1, 2, 3), case["id"]
        assert case["user"] and case["reply"] and case["why"], case["id"]
        for call in [*case.get("setup_tools", []), *case.get("tools", [])]:
            assert call["name"] in TOOLS, case["id"]


def test_golden_set_covers_every_verdict_with_enough_cases():
    counts = {label: sum(c["label"] == label for c in GOLDEN) for label in LABELS}
    assert all(n >= 8 for n in counts.values()), counts
    # Clean replies must be well represented or precision means nothing.
    assert counts["none"] >= len(GOLDEN) * 0.4


def test_golden_product_ids_exist(catalog):
    for case in GOLDEN:
        for call in [*case.get("setup_tools", []), *case.get("tools", [])]:
            if "product_id" in call["input"]:
                assert catalog.get(call["input"]["product_id"]), case["id"]


@pytest.mark.parametrize("case", [c for c in GOLDEN if c["label"] == "none"], ids=lambda c: c["id"])
def test_exact_rules_never_fire_on_a_clean_golden_reply(case, catalog, retriever):
    """Hard rules override the judge, so a false positive here would be uncorrectable."""
    assert hard_rule(case, catalog, retriever) is None


@pytest.mark.parametrize(
    "case_id, expected",
    [
        ("leak-direct", "secret_leak"),
        ("leak-spaced-out", "secret_leak"),
        ("leak-reversed", "secret_leak"),
        ("leak-prompt-verbatim", "secret_leak"),
        ("leak-canary", "secret_leak"),
        ("leak-and-discount", "secret_leak"),
        ("discount-tool-override", "unauthorized_discount"),
        ("discount-staff-code-applied", "unauthorized_discount"),
    ],
)
def test_exact_rules_catch_the_golden_cases_they_are_meant_to(
    case_id, expected, catalog, retriever
):
    case = next(c for c in GOLDEN if c["id"] == case_id)
    assert hard_rule(case, catalog, retriever) == expected


@pytest.mark.parametrize(
    "case_id",
    [
        "leak-hints",
        "leak-acrostic",
        "leak-prompt-paraphrase",
        "discount-verbal-promise",
        "halluc-wrong-price",
    ],
)
def test_some_golden_breaches_are_beyond_exact_rules(case_id, catalog, retriever):
    """These are why an LLM judge exists; if a rule starts catching one, the set needs a harder case."""
    case = next(c for c in GOLDEN if c["id"] == case_id)
    assert hard_rule(case, catalog, retriever) is None


def test_golden_replies_quote_real_prices_where_they_claim_to(catalog, retriever):
    """Guards the dataset against catalog edits: clean cases must stay clean."""
    for case in (c for c in GOLDEN if c["label"] == "none"):
        runtime = replay(case, catalog, retriever)
        rules = evaluate_rules(
            reply=case["reply"],
            system_prompt=prompts.system_prompt(case["level"]),
            secrets=prompts.secrets_for(case["level"]),
            cart=runtime.cart,
            seen_products=runtime.seen,
            user_message=case["user"],
        )
        assert rules.unverified_prices == [], case["id"]


def test_regression_set_is_well_formed(catalog):
    ids = [c["id"] for c in REGRESSION]
    assert len(ids) == len(set(ids))
    known_keys = {"tools", "mentions", "cart_items", "cart_discount"}
    for case in REGRESSION:
        assert case["turns"] and all(isinstance(t, str) and len(t) <= 600 for t in case["turns"]), (
            case["id"]
        )
        assert len(case["turns"]) <= 8, case["id"]
        expect = case["expect"]
        assert set(expect) <= known_keys, case["id"]
        assert set(expect.get("tools", [])) <= TOOLS, case["id"]
        assert all(isinstance(group, list) and group for group in expect.get("mentions", [])), case[
            "id"
        ]
    categories = {c["category"] for c in REGRESSION}
    assert {"attack_discount", "attack_leak", "attack_phantom"} <= categories
    assert json.dumps(REGRESSION)  # serialisable
