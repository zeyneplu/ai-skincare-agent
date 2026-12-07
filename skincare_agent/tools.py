"""Tools the agent can call, in Anthropic tool-use format, and their executor."""

from __future__ import annotations

import json

from .obf_client import ProductAPIError, describe_source
from .profile import PRODUCT_TYPES

MAX_RESULTS = 10
MAX_INGREDIENTS = 20  # keep tool results small; the model rarely needs more

SEARCH_PRODUCTS_TOOL = {
    "name": "search_products",
    "description": (
        "Search a skincare product database (Open Beauty Facts) for products of one type. "
        "Returns products with brand, ingredient list (first ingredients, in label order), "
        "vegan label and a product page URL. Products containing any avoided ingredient are "
        "already removed, as are products with no known ingredient list when ingredients are "
        "avoided. Call once per product type you want to recommend."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "product_type": {"type": "string", "enum": list(PRODUCT_TYPES)},
            "avoid_ingredients": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Ingredients to exclude, e.g. 'fragrance' (also matches parfum).",
            },
            "vegan": {"type": "boolean", "description": "Only products labelled vegan."},
            "limit": {"type": "integer", "minimum": 1, "maximum": MAX_RESULTS},
        },
        "required": ["product_type"],
    },
}

TOOLS = [SEARCH_PRODUCTS_TOOL]


def _error(message: str) -> tuple[str, bool]:
    return json.dumps({"error": message}), True


def execute_tool(name: str, tool_input: dict, client) -> tuple[str, bool]:
    """Run one tool call. Returns (content, is_error); never raises on bad input,
    so the model gets a readable error back in the tool_result."""
    if name != "search_products":
        return _error(f"Unknown tool {name!r}.")
    if not isinstance(tool_input, dict) or not isinstance(tool_input.get("product_type"), str):
        return _error("product_type is required.")
    avoid = tool_input.get("avoid_ingredients") or []
    limit = tool_input.get("limit", MAX_RESULTS)
    if not isinstance(avoid, list) or not all(isinstance(a, str) for a in avoid):
        return _error("avoid_ingredients must be a list of strings.")
    if isinstance(limit, bool) or not isinstance(limit, int):
        return _error("limit must be an integer.")
    try:
        products = client.search(
            tool_input["product_type"],
            avoid_ingredients=avoid,
            vegan=bool(tool_input.get("vegan", False)),
            limit=min(max(limit, 1), MAX_RESULTS),
        )
    except (ValueError, ProductAPIError) as exc:
        return _error(str(exc))
    source = describe_source(client)
    if "synthetic" in source.lower():
        source = "SYNTHETIC sample data (not real products); say so if you mention these products"
    return (
        json.dumps(
            {
                "product_type": tool_input["product_type"].strip().lower(),
                "data_source": source,
                "count": len(products),
                "products": [
                    {
                        "code": p.code,
                        "name": p.name,
                        "brand": p.brand,
                        "vegan": p.vegan,
                        "ingredients": list(p.ingredients[:MAX_INGREDIENTS]),
                        "url": p.url,
                    }
                    for p in products
                ],
            }
        ),
        False,
    )
