"""Tools the agent can call, in Anthropic tool-use format, and their executor."""

from __future__ import annotations

import json

from .obf_client import ProductAPIError, describe_source
from .profile import CONCERNS, PRODUCT_TYPES, SKIN_TYPES
from .ranking import ProductSpace, normalise_preference, profile_weights

MAX_RESULTS = 10
POOL_SIZE = 500  # candidates ranked per search; only the best MAX_RESULTS are returned
MAX_INGREDIENTS = 20  # keep tool results small; the model rarely needs more

SEARCH_PRODUCTS_TOOL = {
    "name": "search_products",
    "description": (
        "Search a skincare product database (Open Beauty Facts) for products of one type and get "
        "back the candidates that best fit a profile. Pass skin_type and concerns, and optionally "
        "prefer_ingredients (specific ingredients you want, e.g. 'niacinamide'): candidates are "
        "ranked by how well their ingredient lists fit, with similar products and repeated brands "
        "spread out. Each result has brand, the first ingredients in label order, `matched` (which "
        "requested ingredient stems it contains), `match_score`, vegan label and a product page "
        "URL. Products containing an avoided ingredient are already removed, as are products with "
        "no known ingredient list when ingredients are avoided. Call it for each product type; "
        "call again with different prefer_ingredients to see other candidates. Without skin_type, "
        "concerns or prefer_ingredients the results are unranked (database order). "
        "`unmatched_preferences` lists preferences that were too generic to use or that no "
        "candidate contains."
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
            "skin_type": {"type": "string", "enum": list(SKIN_TYPES)},
            "concerns": {"type": "array", "items": {"type": "string", "enum": list(CONCERNS)}},
            "prefer_ingredients": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Ingredients to rank higher, e.g. 'niacinamide', 'vitamin c', 'ceramides'.",
            },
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
    skin_type = tool_input.get("skin_type")
    concerns = tool_input.get("concerns") or []
    prefer = tool_input.get("prefer_ingredients") or []
    if skin_type is not None and skin_type not in SKIN_TYPES:
        return _error(f"skin_type must be one of: {', '.join(SKIN_TYPES)}.")
    if not isinstance(concerns, list) or not all(c in CONCERNS for c in concerns):
        return _error(f"concerns must be a list drawn from: {', '.join(CONCERNS)}.")
    if not isinstance(prefer, list) or not all(isinstance(p, str) for p in prefer):
        return _error("prefer_ingredients must be a list of strings.")
    try:
        pool = client.search(
            tool_input["product_type"],
            avoid_ingredients=avoid,
            vegan=bool(tool_input.get("vegan", False)),
            limit=POOL_SIZE,
        )
    except (ValueError, ProductAPIError) as exc:
        return _error(str(exc))
    space = ProductSpace(pool)
    ranked = space.rank(profile_weights(skin_type, concerns, prefer), limit=min(max(limit, 1), MAX_RESULTS))
    unmatched = [p for p in prefer if not normalise_preference(p) or space.unmatched([normalise_preference(p)])]
    source = describe_source(client)
    if "synthetic" in source.lower():
        source = "SYNTHETIC sample data (not real products); say so if you mention these products"
    return (
        json.dumps(
            {
                "product_type": tool_input["product_type"].strip().lower(),
                "data_source": source,
                "candidates_considered": len(pool),
                "unmatched_preferences": unmatched,
                "count": len(ranked),
                "products": [
                    {
                        "code": r.product.code,
                        "name": r.product.name,
                        "brand": r.product.brand,
                        "vegan": r.product.vegan,
                        "matched": list(r.matched),
                        "match_score": r.score,
                        "ingredients": list(r.product.ingredients[:MAX_INGREDIENTS]),
                        "url": r.product.url,
                    }
                    for r in ranked
                ],
            }
        ),
        False,
    )
