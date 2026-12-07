import json
import urllib.parse

import pytest

from skincare_agent.obf_client import OpenBeautyFactsClient, ProductAPIError, live_search_url, SYNTHETIC_FIXTURE
from skincare_agent.products import Product

RAW = {
    "code": "0000000000017",
    "product_name": " Sample Cream ",
    "brands": "Fixture Brand,Other",
    "categories_tags": ["en:moisturizers"],
    "ingredients_text": "Aqua, Glycerin, Parfum",
    "labels_tags": ["en:vegan"],
    "url": "https://world.openbeautyfacts.org/product/0000000000017",
}


def test_product_from_obf_normalises():
    p = Product.from_obf(RAW)
    assert p.code == "0000000000017"
    assert p.name == "Sample Cream"
    assert p.brand == "Fixture Brand"
    assert p.ingredients == ("aqua", "glycerin", "parfum")
    assert p.vegan is True
    assert p.url.endswith("/0000000000017")


def test_product_from_obf_handles_missing_fields():
    assert Product.from_obf({"code": "1"}) is None  # no name: unusable
    p = Product.from_obf({"code": "1", "product_name": "X"})
    assert p.brand == "" and p.ingredients == () and p.vegan is False
    assert p.url == "https://world.openbeautyfacts.org/product/1"


def test_contains_ingredient_knows_fragrance_synonyms():
    p = Product.from_obf(RAW)
    assert p.contains("fragrance")  # listed as "parfum"
    assert p.contains("Glycerin")
    assert not p.contains("alcohol")


def test_to_dict_is_json_serialisable():
    d = Product.from_obf(RAW).to_dict()
    assert json.loads(json.dumps(d))["name"] == "Sample Cream"


# --- fixture (offline) mode ---

def test_fixture_search_returns_products_for_every_type():
    client = OpenBeautyFactsClient(live=False, fixture_path=SYNTHETIC_FIXTURE)
    for kind in ("cleanser", "moisturizer", "serum", "sunscreen", "toner"):
        found = client.search(kind)
        assert found, kind
        assert all(isinstance(p, Product) for p in found)


def test_search_filters_avoided_ingredients_and_vegan():
    client = OpenBeautyFactsClient(live=False, fixture_path=SYNTHETIC_FIXTURE)
    everything = client.search("moisturizer")
    no_fragrance = client.search("moisturizer", avoid_ingredients=["fragrance"])
    assert 0 < len(no_fragrance) < len(everything)
    assert not any(p.contains("fragrance") for p in no_fragrance)
    assert all(p.ingredients for p in no_fragrance)  # unknown ingredients can't be vouched for
    vegan = client.search("moisturizer", vegan=True)
    assert vegan and all(p.vegan for p in vegan)


def test_search_respects_limit_and_rejects_unknown_type():
    client = OpenBeautyFactsClient(live=False, fixture_path=SYNTHETIC_FIXTURE)
    assert len(client.search("moisturizer", limit=1)) == 1
    with pytest.raises(ValueError):
        client.search("lipstick")


def test_default_mode_is_offline_unless_env_set(monkeypatch):
    monkeypatch.delenv("SKINCARE_LIVE_API", raising=False)
    assert OpenBeautyFactsClient().live is False
    monkeypatch.setenv("SKINCARE_LIVE_API", "1")
    assert OpenBeautyFactsClient().live is True


# --- live mode, HTTP layer mocked ---

def test_live_search_builds_request_and_parses_response():
    calls = []

    def fake_get(url, headers, timeout):
        calls.append((url, headers, timeout))
        return json.dumps({"count": 2, "products": [RAW, {"code": "2"}]})

    client = OpenBeautyFactsClient(live=True, http_get=fake_get)
    found = client.search("moisturizer", limit=5)
    assert [p.name for p in found] == ["Sample Cream"]  # nameless product dropped
    url, headers, timeout = calls[0]
    parsed = urllib.parse.urlparse(url)
    q = urllib.parse.parse_qs(parsed.query)
    assert parsed.netloc == "world.openbeautyfacts.org"
    assert q["search_terms"] == ["face moisturizer"] and q["json"] == ["1"]
    assert "ingredients_text" in q["fields"][0]
    assert "User-Agent" in headers and timeout > 0


@pytest.mark.parametrize(
    "product_type, terms",
    [
        ("cleanser", "cleanser"),
        ("moisturizer", "face moisturizer"),
        ("serum", "face serum"),
        ("sunscreen", "sunscreen"),
        ("toner", "toner"),
    ],
)
def test_live_request_is_the_one_verified_against_the_real_api(product_type, terms):
    # Verified by hand against world.openbeautyfacts.org on 2026-12-07 (see PLAN.md).
    q = urllib.parse.parse_qs(urllib.parse.urlparse(live_search_url(product_type)).query)
    assert q["search_terms"] == [terms]
    assert (q["action"], q["json"], q["search_simple"], q["page_size"]) == (["process"], ["1"], ["1"], ["50"])
    # only products whose ingredient list has been entered
    assert (q["tagtype_0"], q["tag_contains_0"], q["tag_0"]) == (["states"], ["contains"], ["ingredients-completed"])
    assert q["fields"] == ["code,product_name,brands,categories_tags,ingredients_text,labels_tags,url"]


def test_live_search_uses_that_request():
    urls = []

    def fake_get(url, headers, timeout):
        urls.append(url)
        return json.dumps({"products": []})

    OpenBeautyFactsClient(live=True, http_get=fake_get).search("serum")
    assert urls == [live_search_url("serum")]


@pytest.mark.parametrize("failure", [OSError("boom"), "not json", json.dumps({"nope": 1})])
def test_live_errors_become_product_api_error(failure):
    def fake_get(url, headers, timeout):
        if isinstance(failure, Exception):
            raise failure
        return failure

    with pytest.raises(ProductAPIError):
        OpenBeautyFactsClient(live=True, http_get=fake_get).search("serum")
