"""Step 8: the offline default is a real Open Beauty Facts snapshot."""

import json
import re

import pytest

from skincare_agent.agent import recommend
from skincare_agent.obf_client import SNAPSHOT, SYNTHETIC_FIXTURE, OpenBeautyFactsClient, live_search_url
from skincare_agent.profile import PRODUCT_TYPES, SkinProfile
from skincare_agent.tools import execute_tool

USED_FIELDS = {"code", "product_name", "brands", "categories_tags", "ingredients_text", "labels_tags", "url"}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "SKINCARE_LIVE_API", "SKINCARE_FIXTURE"):
        monkeypatch.delenv(var, raising=False)


def snapshot():
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def test_snapshot_file_says_what_it_is():
    data = snapshot()
    assert "REAL" in data["_note"] and "ODbL" in data["_note"] and "Open Beauty Facts" in data["_note"]
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", data["recorded"]) and data["recorded"] in data["_note"]
    assert set(data["requests"]) == set(PRODUCT_TYPES)
    for kind, urls in data["requests"].items():  # every page fetched, in order
        assert 1 <= len(urls) <= 4, kind
        assert urls == [live_search_url(kind, page=n) for n in range(1, len(urls) + 1)], kind
    assert SNAPSHOT.stat().st_size < 600_000


def test_live_search_url_pages():
    first = live_search_url("toner")
    assert live_search_url("toner", page=1) == first and "page=" not in first  # live mode: page 1 only
    assert live_search_url("toner", page=3) == first + "&page=3"


def test_snapshot_is_larger_than_the_first_page():
    sizes = {kind: len(r["products"]) for kind, r in snapshot()["responses"].items()}
    assert sum(sizes.values()) > 300, sizes


def test_snapshot_products_are_trimmed_and_usable():
    for kind, response in snapshot()["responses"].items():
        products = response["products"]
        assert 30 <= len(products) <= 100, kind
        assert len({p["code"] for p in products}) == len(products), kind
        for p in products:
            assert set(p) <= USED_FIELDS, (kind, set(p) - USED_FIELDS)
            assert p["product_name"].strip() and p["ingredients_text"].strip(), (kind, p["code"])
            assert p["url"].startswith("https://world.openbeautyfacts.org/product/" + p["code"])
            assert not p["product_name"].startswith("Sample ")


def test_offline_default_is_the_real_snapshot_with_real_links():
    client = OpenBeautyFactsClient()
    assert client.live is False
    recorded = snapshot()["recorded"]
    assert client.data_source == f"Open Beauty Facts snapshot (recorded {recorded})"
    assert "synthetic" not in client.data_source.lower()
    for kind in PRODUCT_TYPES:
        found = client.search(kind, limit=100)
        assert len(found) >= 25, kind
        assert all(p.url.startswith("https://world.openbeautyfacts.org/product/" + p.code) for p in found)
        assert all(p.ingredients for p in found)


def test_synthetic_fixture_is_only_used_when_asked_for(monkeypatch):
    client = OpenBeautyFactsClient(fixture_path=SYNTHETIC_FIXTURE)
    assert "synthetic" in client.data_source.lower()
    found = client.search("moisturizer")
    assert found and all(p.name.startswith("Sample ") and p.url == "" for p in found)
    monkeypatch.setenv("SKINCARE_FIXTURE", str(SYNTHETIC_FIXTURE))
    assert "synthetic" in OpenBeautyFactsClient().data_source.lower()


def test_live_data_source():
    assert OpenBeautyFactsClient(live=True, http_get=lambda *a: "{}").data_source == "Open Beauty Facts (live)"


def test_tool_result_names_the_snapshot_not_synthetic_data():
    content, is_error = execute_tool("search_products", {"product_type": "toner"}, OpenBeautyFactsClient())
    data = json.loads(content)
    assert is_error is False
    assert data["data_source"] == OpenBeautyFactsClient().data_source
    assert data["products"] and all(p["url"] for p in data["products"])


def test_rule_based_recommendation_on_real_snapshot():
    result = recommend(SkinProfile("dry", product_types=["cleanser", "moisturizer"]))
    assert result.data_source == OpenBeautyFactsClient().data_source
    assert len(result.recommendations) == 2
    for rec in result.recommendations:
        assert rec.url.startswith("https://world.openbeautyfacts.org/product/")
        assert not rec.name.startswith("Sample ")
