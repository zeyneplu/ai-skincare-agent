"""Regression tests for the code-review findings on the ranking model."""

import json

import numpy as np

from skincare_agent import ranking
from skincare_agent.agent import recommend
from skincare_agent.obf_client import OpenBeautyFactsClient
from skincare_agent.products import Product
from skincare_agent.profile import SkinProfile
from skincare_agent.ranking import ProductSpace, profile_weights
from skincare_agent.tools import SEARCH_PRODUCTS_TOOL, execute_tool


def prod(code, ingredients, brand="", name=None):
    return Product(code=code, name=name or f"P{code}", brand=brand, ingredients=tuple(i.lower() for i in ingredients))


class Pool:
    """Stand-in product client returning a fixed pool."""

    live = True

    def __init__(self, products):
        self.products = products

    def search(self, product_type, avoid_ingredients=(), vegan=False, limit=10):
        return self.products[:limit]


def rule_based(products, skin_type="dry", concerns=()):
    profile = SkinProfile(skin_type, concerns=concerns, product_types=["serum"])
    return recommend(profile, product_client=Pool(products))


def test_rule_based_finds_a_match_ranked_below_latent_only_products(monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    barrier = ["cholesterol", "phytosphingosine", "sodium lauroyl lactylate"]
    # Many products share a formulation with the single matching one; only the last has ceramide,
    # and it is listed last in a long list (weak direct score).
    products = [prod(f"l{i}", ["aqua"] + barrier + [f"x{i}"]) for i in range(8)]
    products.append(prod("match", ["aqua"] + barrier + [f"f{i}" for i in range(25)] + ["ceramide np"]))
    result = rule_based(products, skin_type="sensitive")
    assert [r.code for r in result.recommendations] == ["match"]
    assert not any("No serum matched" in w for w in result.warnings)


def test_rule_based_reason_never_prints_unsplit_label_text(monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    blob = "removes residues and leaves skin refreshed with a formula that contains ceramide np and vitamin e and more"
    result = rule_based([prod("a", [blob, "aqua", "ceramide np"]), prod("b", ["aqua", "x"])])
    reason = result.recommendations[0].reasons[0]
    assert "ceramide np" in reason and "removes residues" not in reason


def test_short_or_generic_preferences_are_ignored():
    w = profile_weights(None, (), ["e", "c", "oil", "acid", "Niacinamide"])
    assert set(w) == {"niacinamide"}


def test_preferences_are_normalised_before_matching():
    w = profile_weights(None, (), ["Niacinamide 10%", "Salicylic Acid (BHA)", "vitamin c serum", "Hyaluronic acid"])
    assert set(w) == {"niacinamide", "salicylic", "ascorb", "hyaluron"}


def test_urea_preservatives_do_not_count_as_urea():
    products = [prod("preserved", ["aqua", "glycerin", "imidazolidinyl urea"]), prod("real", ["aqua", "glycerin", "urea"]),
                prod("other", ["aqua", "diazolidinyl urea"])]
    ranked = ProductSpace(products).rank({"urea": 1.0}, latent=0.0)
    assert ranked[0].product.code == "real"
    assert [r.matched for r in ranked[1:]] == [(), ()] and all(r.score == 0 for r in ranked[1:])


def test_tool_reports_preferences_that_matched_nothing():
    client = OpenBeautyFactsClient(live=False)
    content, is_error = execute_tool(
        "search_products", {"product_type": "serum", "prefer_ingredients": ["niacinamide", "unobtainium", "e"]}, client)
    data = json.loads(content)
    assert not is_error
    assert data["unmatched_preferences"] == ["unobtainium", "e"]


def test_tool_description_says_unprofiled_search_is_unranked():
    assert "unranked" in SEARCH_PRODUCTS_TOOL["description"]


def test_actives_before_a_marker_are_kept_whatever_the_separator():
    p = Product.from_obf({"code": "1", "product_name": "Sunscreen",
                          "ingredients_text": "Avobenzone 3% - Octocrylene 10% Inactive ingredients: Water, Glycerin"})
    assert p.contains("octocrylene") and p.contains("avobenzone") and p.contains("glycerin")


def test_short_abbreviations_are_not_split_at_the_full_stop():
    p = Product.from_obf({"code": "1", "product_name": "X",
                          "ingredients_text": "Aqua, St. John's Wort Extract. Sodium PCA. Glycerin"})
    assert p.ingredients == ("aqua", "st. john's wort extract", "sodium pca", "glycerin")


def test_svd_failure_falls_back_to_direct_matching(monkeypatch):
    def boom(*a, **k):
        raise np.linalg.LinAlgError("SVD did not converge")

    monkeypatch.setattr(ranking.np.linalg, "svd", boom)
    products = [prod(str(i), ["aqua", f"x{i}"]) for i in range(6)] + [prod("nia", ["aqua", "niacinamide"])]
    assert ProductSpace(products).rank({"niacinamide": 1.0})[0].product.code == "nia"
