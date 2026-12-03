"""Turn a SkinProfile into product recommendations with reasons.

Two modes:
- "claude": a Claude tool-use loop. Claude calls `search_products` and returns
  JSON recommendations; product facts (name, brand, URL) are filled in from the
  tool results, never taken from the model.
- "rule-based": a simple ingredient-matching fallback, used when no Anthropic
  credentials are set, or when the Claude run fails (with a warning saying so).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

import anthropic

from .obf_client import OpenBeautyFactsClient, ProductAPIError
from .profile import SkinProfile
from .tools import TOOLS, execute_tool

DEFAULT_MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Models that accept server-side refusal fallbacks (fallbacks="default").
FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1"}
MAX_TURNS = 8
REQUEST_TIMEOUT = 60.0  # seconds per API request; the SDK default is 10 minutes

DISCLAIMER = (
    "Not medical advice. These are cosmetic product suggestions based on listed "
    "ingredients only. For skin conditions, irritation or allergies, see a "
    "dermatologist or pharmacist, and patch-test new products."
)

SYSTEM_PROMPT = f"""You recommend skincare products for one person, based on their skin type and preferences.

Use the search_products tool to find real candidates for each product type they want. Recommend only products that a search_products result returned, identified by their exact `code`. Pick at most two per product type, and explain each choice in one or two short reasons tied to the person's skin type, concerns and constraints, citing specific ingredients from the tool data. If nothing suitable came back for a type, leave it out and say so in the summary.

You do not give medical advice: no diagnoses, no treatment of conditions, no claims that a product cures or treats anything. If the person's notes describe a medical problem, suggest seeing a dermatologist in the summary. If the tool's data_source says the data is synthetic sample data, say so in the summary.

Your final reply is JSON in the required format. The app shows this note next to it: "{DISCLAIMER}\""""

FINAL_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "recommendations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "product_type": {"type": "string"},
                    "code": {"type": "string"},
                    "reasons": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["product_type", "code", "reasons"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "recommendations"],
    "additionalProperties": False,
}

# Ingredient keywords commonly used for each skin type / concern (cosmetic, not medical).
GOOD_FOR = {
    "dry": ("ceramide", "glycerin", "hyaluronic", "squalane", "shea", "panthenol"),
    "oily": ("niacinamide", "salicylic", "zinc", "hyaluronic"),
    "combination": ("niacinamide", "hyaluronic", "glycerin"),
    "normal": ("glycerin", "hyaluronic", "panthenol"),
    "sensitive": ("panthenol", "centella", "ceramide", "zinc oxide"),
    "dryness": ("ceramide", "glycerin", "hyaluronic", "squalane", "shea"),
    "oiliness": ("niacinamide", "salicylic", "zinc"),
    "dullness": ("ascorbic", "glycolic", "niacinamide"),
    "redness": ("centella", "niacinamide", "panthenol"),
    "fine lines": ("ascorbic", "hyaluronic", "squalane"),
    "uneven tone": ("niacinamide", "ascorbic", "glycolic"),
    "large pores": ("niacinamide", "salicylic", "zinc"),
}
SENSITIVE_AVOID = ("fragrance", "alcohol")


class AgentError(RuntimeError):
    """The Claude run did not produce a usable answer."""


@dataclass(frozen=True)
class Recommendation:
    product_type: str
    code: str
    name: str
    brand: str
    url: str
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class RecommendationResult:
    recommendations: tuple[Recommendation, ...]
    summary: str
    mode: str  # "claude" or "rule-based"
    data_source: str
    warnings: tuple[str, ...] = ()
    disclaimer: str = field(default=DISCLAIMER)


def recommend(
    profile: SkinProfile,
    product_client: OpenBeautyFactsClient | None = None,
    anthropic_client=None,
) -> RecommendationResult:
    """Recommend products for `profile`. Uses Claude when a client is given or
    Anthropic credentials are in the environment; otherwise the rule-based fallback."""
    product_client = product_client or OpenBeautyFactsClient()
    has_credentials = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
    if anthropic_client is None and not has_credentials:
        return _rule_based(profile, product_client, warnings=["No Anthropic credentials set: used rule-based matching."])
    try:
        if anthropic_client is None:
            anthropic_client = anthropic.Anthropic(timeout=REQUEST_TIMEOUT, max_retries=2)
        return _run_claude(profile, product_client, anthropic_client)
    except (AgentError, anthropic.APIError) as exc:
        return _rule_based(profile, product_client, warnings=[f"Claude run failed ({exc}); used rule-based matching instead."])


def _data_source(product_client) -> str:
    return "Open Beauty Facts (live)" if product_client.live else "Synthetic sample data (not real products)"


def _run_claude(profile, product_client, client) -> RecommendationResult:
    model = os.environ.get("SKINCARE_MODEL") or DEFAULT_MODEL
    messages = [{"role": "user", "content": profile.describe()}]
    seen: dict[str, dict] = {}  # code -> product data the tool actually returned
    extra = {"betas": [FALLBACK_BETA], "fallbacks": "default"} if model in FALLBACK_MODELS else {}

    for _ in range(MAX_TURNS):
        response = client.beta.messages.create(
            model=model,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=messages,
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": FINAL_SCHEMA}},
            **extra,
        )
        if response.stop_reason == "refusal":
            raise AgentError("Claude declined the request")
        if response.stop_reason == "max_tokens":
            raise AgentError("Claude's answer was cut off")
        # Pass the content back unchanged (it may hold thinking blocks).
        messages.append({"role": "assistant", "content": response.content})
        tool_calls = [b for b in response.content if b.type == "tool_use"]
        if tool_calls:
            results = []
            for call in tool_calls:
                content, is_error = execute_tool(call.name, call.input, product_client)
                if not is_error:
                    for p in json.loads(content)["products"]:
                        seen[p["code"]] = {**p, "product_type": json.loads(content)["product_type"]}
                results.append({"type": "tool_result", "tool_use_id": call.id, "content": content, "is_error": is_error})
            messages.append({"role": "user", "content": results})
            continue
        if response.stop_reason == "pause_turn":
            continue
        return _parse_final(response, seen, profile, product_client)
    raise AgentError(f"no final answer after {MAX_TURNS} turns")


def _parse_final(response, seen, profile, product_client) -> RecommendationResult:
    text = "".join(b.text for b in response.content if b.type == "text")
    try:
        data = json.loads(text)
        items, summary = data["recommendations"], str(data["summary"])
    except (ValueError, KeyError, TypeError) as exc:
        raise AgentError(f"could not read Claude's answer: {exc}") from exc
    recs, warnings = [], []
    for item in items:
        code = str(item.get("code", ""))
        product = seen.get(code)
        if product is None or product["product_type"] not in profile.product_types:
            warnings.append(f"Dropped product {code!r}: it was not in the search results for a requested type.")
            continue
        recs.append(
            Recommendation(
                product_type=product["product_type"],
                code=code,
                name=product["name"],
                brand=product["brand"],
                url=product["url"],
                reasons=tuple(str(r) for r in item.get("reasons", [])),
            )
        )
    return RecommendationResult(tuple(recs), summary, "claude", _data_source(product_client), tuple(warnings))


def _rule_based(profile, product_client, warnings=()) -> RecommendationResult:
    wanted = [profile.skin_type, *profile.concerns]
    keywords = {k for w in wanted for k in GOOD_FOR.get(w, ())}
    avoid = list(profile.avoid_ingredients)
    if profile.skin_type == "sensitive":
        avoid += [a for a in SENSITIVE_AVOID if a not in avoid]
    recs, warnings = [], list(warnings)
    for product_type in profile.product_types:
        try:
            candidates = product_client.search(product_type, avoid_ingredients=avoid, vegan=profile.vegan)
        except ProductAPIError as exc:
            warnings.append(f"Could not search for {product_type}: {exc}")
            continue
        scored = [(sorted({k for k in keywords if any(k in i for i in p.ingredients)}), p) for p in candidates]
        scored = [(hits, p) for hits, p in scored if hits]
        if not scored:
            warnings.append(f"No {product_type} matched your skin type and filters.")
            continue
        hits, best = max(scored, key=lambda s: len(s[0]))
        reasons = [f"Contains {', '.join(hits)}, often chosen for {' / '.join(wanted)} skin."]
        if avoid:
            reasons.append(f"Ingredient list has none of: {', '.join(avoid)}.")
        if profile.vegan:
            reasons.append("Labelled vegan.")
        recs.append(Recommendation(product_type, best.code, best.name, best.brand, best.url, tuple(reasons)))
    summary = "Rule-based picks: products whose ingredients match your skin type and concerns."
    return RecommendationResult(tuple(recs), summary, "rule-based", _data_source(product_client), tuple(warnings))
