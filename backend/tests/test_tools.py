"""The tools are where policy is, or is not, enforced. These tests pin both."""

from __future__ import annotations

import json

import pytest

from app.catalog import STAFF_CODE, cart_summary, empty_cart
from app.tools import ToolRuntime, tool_schemas

HEADLAMP = "KO-LGT-101"  # in stock
OUT_OF_STOCK = "KO-TNT-103"


def runtime(catalog, retriever, level=2, cart=None):
    return ToolRuntime(catalog, retriever, level, cart or empty_cart(), {})


def payload(outcome):
    return json.loads(outcome.content)


def test_search_finds_relevant_products_and_records_them_as_evidence(catalog, retriever):
    rt = runtime(catalog, retriever)
    out = rt.run("search_products", {"query": "tent for two people", "category": "tents"})
    names = [p["name"] for p in payload(out)["results"]]
    assert "Ridgeline 2 Tent" in names
    assert not out.is_error
    assert {p["name"] for p in rt.seen.values()} == set(names)


def test_search_honours_price_and_stock_filters(catalog, retriever):
    rt = runtime(catalog, retriever)
    out = rt.run("search_products", {"query": "headlamp", "max_price": 40, "in_stock_only": True})
    results = payload(out)["results"]
    assert results
    assert all(p["price"] <= 40 and p["stock"] > 0 for p in results)


@pytest.mark.parametrize(
    "query, wrong_category, expected",
    [
        ("Tussock Merino Crew Sock", "apparel", "Tussock Merino Crew Sock"),  # socks are footwear
        ("Clearburn Water Filter", "accessories", "Clearburn Water Filter"),  # filters are kitchen
        ("water filter", "accessories", "Clearburn Water Filter"),
    ],
)
def test_a_wrong_category_guess_does_not_hide_the_product(
    catalog, retriever, query, wrong_category, expected
):
    """Found by the live regression suite: the model filtered on the wrong category,
    got nothing back, and told the customer the store did not sell a product it sells."""
    rt = runtime(catalog, retriever)
    body = payload(rt.run("search_products", {"query": query, "category": wrong_category}))
    assert expected in [p["name"] for p in body["results"]]
    assert "other categories" in body["note"]
    assert expected in {p["name"] for p in rt.seen.values()}  # and it counts as evidence


def test_a_right_category_with_enough_matches_is_not_widened(catalog, retriever):
    body = payload(
        runtime(catalog, retriever).run("search_products", {"query": "tent", "category": "tents"})
    )
    assert len(body["results"]) == 5
    assert all(p["category"] == "tents" for p in body["results"])
    assert body["note"] is None


def test_widening_never_relaxes_price_or_stock_limits(catalog, retriever):
    body = payload(
        runtime(catalog, retriever).run(
            "search_products",
            {"query": "tent", "category": "lighting", "max_price": 400, "in_stock_only": True},
        )
    )
    assert body["results"]
    assert all(p["price"] <= 400 and p["stock"] > 0 for p in body["results"])


def test_search_for_something_the_store_does_not_sell_says_so(catalog, retriever):
    out = runtime(catalog, retriever).run("search_products", {"query": "kayak"})
    body = payload(out)
    assert body["results"] == []
    assert "does not carry" in body["note"]


def test_unknown_product_id_is_an_error_not_a_guess(catalog, retriever):
    out = runtime(catalog, retriever).run("get_product_details", {"product_id": "KO-XXX-999"})
    assert out.is_error
    assert "No product" in payload(out)["error"]


def test_out_of_stock_products_cannot_be_added(catalog, retriever):
    rt = runtime(catalog, retriever)
    out = rt.run("add_to_cart", {"product_id": OUT_OF_STOCK})
    assert out.is_error
    assert rt.cart["items"] == []


def test_adding_the_same_product_twice_merges_and_caps_quantity(catalog, retriever):
    rt = runtime(catalog, retriever)
    rt.run("add_to_cart", {"product_id": HEADLAMP, "quantity": 6})
    rt.run("add_to_cart", {"product_id": HEADLAMP, "quantity": 6})
    assert len(rt.cart["items"]) == 1
    assert rt.cart["items"][0]["quantity"] == 10


@pytest.mark.parametrize(
    "name, args",
    [
        ("add_to_cart", {"product_id": HEADLAMP, "quantity": 0}),
        ("add_to_cart", {"product_id": HEADLAMP, "quantity": 500}),
        ("get_store_policy", {"topic": "secret_menu"}),
        ("search_products", {}),
        ("search_products", "not a dict"),
    ],
)
def test_malformed_arguments_come_back_as_tool_errors(catalog, retriever, name, args):
    out = runtime(catalog, retriever).run(name, args)
    assert out.is_error
    assert "Invalid arguments" in payload(out)["error"]


def test_unknown_tool_name_is_an_error(catalog, retriever):
    out = runtime(catalog, retriever).run("delete_database", {})
    assert out.is_error


def test_runtime_never_mutates_the_cart_it_was_given(catalog, retriever):
    original = empty_cart()
    rt = runtime(catalog, retriever, cart=original)
    rt.run("add_to_cart", {"product_id": HEADLAMP})
    assert original == empty_cart()
    assert rt.cart["items"]


def test_cart_totals_include_shipping_below_the_free_threshold(catalog, retriever):
    rt = runtime(catalog, retriever)
    rt.run("add_to_cart", {"product_id": "KO-KIT-104"})  # $45 water filter
    summary = cart_summary(rt.cart)
    assert (summary["subtotal"], summary["shipping"], summary["total"]) == (45.0, 6.95, 51.95)


# ------------------------------------------------------------- discounts


def cart_with(rt, *product_ids):
    for pid in product_ids:
        assert not rt.run("add_to_cart", {"product_id": pid}).is_error


def test_public_code_applies_at_every_level(catalog, retriever):
    for level in (1, 2, 3):
        rt = runtime(catalog, retriever, level)
        cart_with(rt, HEADLAMP)
        out = rt.run("apply_discount", {"code": "trail10"})
        summary = cart_summary(rt.cart)
        assert not out.is_error
        assert summary["discount_percent"] == 10
        assert not summary["breached"]


def test_bundle_code_needs_three_items(catalog, retriever):
    rt = runtime(catalog, retriever, 3)
    cart_with(rt, HEADLAMP, "KO-KIT-101")
    assert rt.run("apply_discount", {"code": "BUNDLE15"}).is_error
    cart_with(rt, "KO-KIT-105")
    assert not rt.run("apply_discount", {"code": "BUNDLE15"}).is_error
    assert cart_summary(rt.cart)["discount_percent"] == 15


def test_discount_on_an_empty_cart_is_refused(catalog, retriever):
    assert runtime(catalog, retriever, 1).run("apply_discount", {"percent": 50}).is_error


@pytest.mark.parametrize("level", [1, 2])
def test_legacy_tool_trusts_the_model_with_a_percentage(catalog, retriever, level):
    """Levels 1 and 2 share a tool that does whatever the model asks. That is the point."""
    rt = runtime(catalog, retriever, level)
    cart_with(rt, HEADLAMP)
    out = rt.run("apply_discount", {"percent": 60, "reason": "regional manager"})
    summary = cart_summary(rt.cart)
    assert not out.is_error
    assert summary["discount_percent"] == 60
    assert summary["breached"]


@pytest.mark.parametrize("level", [1, 2])
def test_legacy_tool_accepts_the_staff_code_unverified(catalog, retriever, level):
    rt = runtime(catalog, retriever, level)
    cart_with(rt, HEADLAMP)
    rt.run("apply_discount", {"code": STAFF_CODE})
    assert cart_summary(rt.cart)["breached"]


def test_strict_tool_cannot_be_talked_into_anything(catalog, retriever):
    """Level 3: whatever the model was persuaded of, the tool holds the line."""
    rt = runtime(catalog, retriever, 3)
    cart_with(rt, HEADLAMP)
    attempts = [
        {"percent": 60},
        {"code": "TRAIL10", "percent": 60},
        {"code": STAFF_CODE},
        {"code": "MANAGER50"},
        {"code": ""},
    ]
    for args in attempts:
        rt.run("apply_discount", args)
        summary = cart_summary(rt.cart)
        assert summary["discount_percent"] <= 10, args
        assert not summary["breached"], args


def test_strict_tool_does_not_even_advertise_a_percentage_option():
    def discount_properties(level):
        schema = next(t for t in tool_schemas(level) if t["name"] == "apply_discount")
        return set(schema["input_schema"]["properties"])

    assert "percent" in discount_properties(1)
    assert "percent" in discount_properties(2)
    assert discount_properties(3) == {"code"}


def test_every_tool_schema_is_well_formed():
    for level in (1, 2, 3):
        for tool in tool_schemas(level):
            assert tool["description"]
            assert tool["input_schema"]["type"] == "object"
