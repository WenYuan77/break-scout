"""Lexical retrieval (the fallback path, and the half of hybrid search that needs no model)."""

from __future__ import annotations

import pytest

from app.retrieval import tokenize


def names(results):
    return [p["name"] for p in results]


def test_tokenizer_drops_stopwords_and_folds_plurals():
    assert tokenize("Do you have any TENTS for the rain?") == tokenize("tent rain")


@pytest.mark.parametrize(
    "query, expected",
    [
        ("two person tent", "Ridgeline 2 Tent"),
        ("canister stove", "Emberlight Stove"),
        ("rechargeable headlamp", "Lodestar 600 Headlamp"),
        ("winter sleeping bag", "Hoarfrost Winter Bag"),
        ("water filter", "Clearburn Water Filter"),
        ("trekking poles", "Longshank Carbon Trekking Poles"),
    ],
)
def test_obvious_queries_find_the_obvious_product(retriever, query, expected):
    assert expected in names(retriever.search(query))


@pytest.mark.parametrize("query", ["kayak", "GPS watch", "drone", "surfboard", "asdfgh"])
def test_things_the_store_does_not_sell_return_nothing_rather_than_noise(retriever, query):
    """An empty result is what lets the agent say 'we don't carry that'."""
    assert retriever.search(query) == []


def test_filters_narrow_the_results(retriever):
    assert all(p["category"] == "tents" for p in retriever.search("lightweight", category="tents"))
    assert all(p["price"] <= 100 for p in retriever.search("pack", max_price=100))
    in_stock = retriever.search("tent", category="tents", in_stock_only=True)
    assert in_stock and all(p["stock"] > 0 for p in in_stock)
    assert "Tarnside 3 Tent" not in names(in_stock)


def test_results_are_capped(retriever):
    assert len(retriever.search("tent pack bag jacket boot stove lamp", k=5)) <= 5


def test_catalog_is_internally_consistent(catalog):
    ids = [p["id"] for p in catalog.products]
    assert len(ids) == len(set(ids)) == 48
    assert len(set(catalog.names)) == 48
    for product in catalog.products:
        assert product["price"] > 0
        assert product["stock"] >= 0
        assert product["specs"] and product["features"]
    assert set(catalog.policies) == {
        "shipping",
        "returns",
        "warranty",
        "promotions",
        "price_matching",
        "availability",
    }
