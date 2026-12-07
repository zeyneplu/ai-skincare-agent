import json

from skincare_agent.obf_client import OpenBeautyFactsClient, ProductAPIError, SYNTHETIC_FIXTURE
from skincare_agent.profile import PRODUCT_TYPES
from skincare_agent.tools import SEARCH_PRODUCTS_TOOL, TOOLS, execute_tool


def offline():
    return OpenBeautyFactsClient(live=False, fixture_path=SYNTHETIC_FIXTURE)


def test_schema_has_anthropic_tool_shape():
    assert SEARCH_PRODUCTS_TOOL["name"] == "search_products"
    assert SEARCH_PRODUCTS_TOOL["description"]
    schema = SEARCH_PRODUCTS_TOOL["input_schema"]
    assert schema["type"] == "object"
    assert schema["required"] == ["product_type"]
    assert schema["properties"]["product_type"]["enum"] == list(PRODUCT_TYPES)
    assert TOOLS == [SEARCH_PRODUCTS_TOOL]
    json.dumps(TOOLS)  # must be serialisable to send to the API


def test_execute_returns_compact_json_products():
    content, is_error = execute_tool("search_products", {"product_type": "serum"}, offline())
    assert is_error is False
    data = json.loads(content)
    assert data["product_type"] == "serum"
    assert data["count"] == len(data["products"]) > 0
    first = data["products"][0]
    assert set(first) == {"code", "name", "brand", "vegan", "matched", "match_score", "ingredients", "url"}


def test_execute_tells_the_model_when_data_is_synthetic():
    content, _ = execute_tool("search_products", {"product_type": "serum"}, offline())
    assert "synthetic" in json.loads(content)["data_source"].lower()


def test_execute_passes_filters_and_limit_through():
    content, _ = execute_tool(
        "search_products",
        {"product_type": "moisturizer", "avoid_ingredients": ["fragrance"], "vegan": True, "limit": 3},
        offline(),
    )
    names = [p["name"] for p in json.loads(content)["products"]]
    assert names == ["Sample Barrier Cream"]


def test_execute_caps_the_number_of_results():
    from skincare_agent.tools import MAX_RESULTS

    content, _ = execute_tool("search_products", {"product_type": "cleanser", "limit": 500}, OpenBeautyFactsClient(live=False))
    data = json.loads(content)
    assert data["count"] == len(data["products"]) == MAX_RESULTS
    assert data["candidates_considered"] > MAX_RESULTS  # ranked over the whole pool, returned capped


def test_unknown_tool_is_an_error_result():
    content, is_error = execute_tool("delete_everything", {}, offline())
    assert is_error is True
    assert "unknown tool" in json.loads(content)["error"].lower()


def test_bad_input_is_an_error_result_not_an_exception():
    for bad in ({}, {"product_type": "lipstick"}, {"product_type": "serum", "limit": "ten"}):
        content, is_error = execute_tool("search_products", bad, offline())
        assert is_error is True, bad
        assert json.loads(content)["error"]


def test_api_failure_is_an_error_result():
    class Broken:
        live = True

        def search(self, *a, **k):
            raise ProductAPIError("Product API request failed: timeout")

    content, is_error = execute_tool("search_products", {"product_type": "serum"}, Broken())
    assert is_error is True
    assert "timeout" in json.loads(content)["error"]
