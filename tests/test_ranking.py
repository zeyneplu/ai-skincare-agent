"""The recommender model: products x ingredients matrix, latent space, diversity."""

import json

from skincare_agent.agent import recommend
from skincare_agent.obf_client import OpenBeautyFactsClient, SYNTHETIC_FIXTURE
from skincare_agent.products import Product
from skincare_agent.profile import CONCERNS, PRODUCT_TYPES, SKIN_TYPES, SkinProfile
from skincare_agent.ranking import ProductSpace, profile_weights
from skincare_agent.tools import SEARCH_PRODUCTS_TOOL, execute_tool


def prod(code, ingredients, brand=""):
    return Product(code=code, name=f"P{code}", brand=brand, ingredients=tuple(i.lower() for i in ingredients))


def order(products, weights, **kw):
    return [r.product.code for r in ProductSpace(products).rank(weights, **kw)]


FILLER = ["aqua", "glycerin"]


def test_ranking_follows_the_query():
    products = [prod("nia", FILLER + ["niacinamide"]), prod("cer", FILLER + ["ceramide np"])]
    assert order(products, {"niacinamide": 1.0})[0] == "nia"
    assert order(products, {"ceramide": 1.0})[0] == "cer"


def test_rare_ingredient_counts_more_than_a_common_one():
    products = [prod(str(i), ["aqua", "glycerin", f"filler{i}"]) for i in range(6)] + [prod("rare", ["aqua", "ceramide np", "x"])]
    assert order(products, {"glycerin": 1.0, "ceramide": 1.0})[0] == "rare"


def test_ingredient_listed_earlier_counts_more():
    tail = [f"f{i}" for i in range(8)]
    products = [prod("late", tail + ["niacinamide"]), prod("early", ["niacinamide"] + tail)]
    assert order(products, {"niacinamide": 1.0})[0] == "early"


def test_matched_terms_and_scores_are_reported():
    ranked = ProductSpace([prod("a", FILLER + ["niacinamide", "zinc pca"]), prod("b", FILLER)]).rank(
        {"niacinamide": 2.0, "zinc": 1.0, "ceramide": 1.0}, latent=0.0)  # direct matches only
    assert ranked[0].product.code == "a"
    assert ranked[0].matched == ("niacinamide", "zinc")
    assert ranked[0].score > ranked[1].score == 0
    assert ranked[1].matched == ()


def test_near_duplicates_do_not_fill_the_top():
    same = FILLER + ["niacinamide", "zinc pca", "panthenol"]
    products = [prod("d1", same, "BrandA"), prod("d2", same, "BrandA"), prod("d3", same, "BrandA"),
                prod("other", ["aqua", "squalane", "tocopherol", "niacinamide", "dimethicone"], "BrandB")]
    # specificity off: this test isolates the diversity step
    assert "other" in order(products, {"niacinamide": 1.0}, limit=2, specificity=0.0)
    assert "other" not in order(products, {"niacinamide": 1.0}, limit=2, specificity=0.0, diversity=0.0)


def test_latent_space_finds_similar_formulations_without_the_exact_ingredient():
    barrier = ["cholesterol", "phytosphingosine", "sodium lauroyl lactylate"]
    products = [prod(f"b{i}", ["aqua", "ceramide np"] + barrier + [f"x{i}"]) for i in range(5)]
    products += [prod(f"a{i}", ["alcohol denat", "menthol", "witch hazel", f"y{i}"]) for i in range(5)]
    products += [prod("lookalike", ["aqua"] + barrier), prod("unrelated", ["alcohol denat", "menthol", "witch hazel"])]
    ranked = order(products, {"ceramide": 1.0}, limit=20, diversity=0.0)
    assert ranked.index("lookalike") < ranked.index("unrelated")
    no_latent = {r.product.code: r.score for r in ProductSpace(products).rank({"ceramide": 1.0}, limit=20, latent=0.0)}
    assert no_latent["lookalike"] == 0  # only the latent part can see it


def test_degenerate_inputs_do_not_crash():
    assert ProductSpace([]).rank({"niacinamide": 1.0}) == []
    products = [prod("none", []), prod("one", ["aqua"])]
    assert order(products, {"niacinamide": 1.0}) == ["none", "one"]  # nothing matches: original order
    assert order(products, {}) == ["none", "one"]


def test_water_aliases_share_one_column():
    products = [prod("a", ["aqua/water", "niacinamide"]), prod("b", ["water", "glycerin"]), prod("c", ["aqua (water)"])]
    assert ProductSpace(products).columns.count("water") == 1
    assert "aqua" not in ProductSpace(products).columns


def test_profile_weights_put_concerns_above_skin_type():
    w = profile_weights("dry", ["redness"], ["Bakuchiol"])
    assert w["centella"] > w["squalane"] > 0  # concern term vs skin-type-only term
    assert w["bakuchiol"] >= w["centella"]  # explicit preference counts at least as much
    assert profile_weights("oily") != profile_weights("dry")


# --- wired into the tool and the agent ---

def snapshot():
    return OpenBeautyFactsClient(live=False)


def tool_codes(**tool_input):
    content, is_error = execute_tool("search_products", tool_input, snapshot())
    assert not is_error, content
    return [p["code"] for p in json.loads(content)["products"]]


def test_tool_schema_takes_the_profile():
    props = SEARCH_PRODUCTS_TOOL["input_schema"]["properties"]
    assert props["skin_type"]["enum"] == list(SKIN_TYPES)
    assert props["concerns"]["items"]["enum"] == list(CONCERNS)
    assert props["prefer_ingredients"]["type"] == "array"


def test_tool_returns_different_candidates_for_different_profiles():
    oily = tool_codes(product_type="cleanser", skin_type="oily", concerns=["large pores"])
    dry = tool_codes(product_type="cleanser", skin_type="dry", concerns=["dryness"])
    plain = tool_codes(product_type="cleanser")
    assert oily[:3] != dry[:3]
    assert oily != plain and dry != plain


def test_tool_reports_why_each_product_ranked():
    content, _ = execute_tool("search_products", {"product_type": "serum", "prefer_ingredients": ["niacinamide"]}, snapshot())
    data = json.loads(content)
    top = data["products"][0]
    assert "niacinamide" in top["matched"] and top["match_score"] > 0
    assert data["candidates_considered"] >= data["count"]


def test_tool_does_not_let_one_brand_fill_the_list():
    content, _ = execute_tool("search_products", {"product_type": "cleanser", "skin_type": "dry"}, snapshot())
    brands = [p["brand"].casefold() for p in json.loads(content)["products"]]
    assert max(brands.count(b) for b in set(brands) if b) <= 3


def test_bad_profile_fields_are_an_error_result():
    for bad in ({"skin_type": "scaly"}, {"concerns": ["eczema"]}, {"prefer_ingredients": "niacinamide"}):
        content, is_error = execute_tool("search_products", {"product_type": "serum", **bad}, snapshot())
        assert is_error, bad


def test_rule_based_picks_vary_across_profiles(monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "SKINCARE_LIVE_API", "SKINCARE_FIXTURE"):
        monkeypatch.delenv(var, raising=False)
    picks = {t: set() for t in PRODUCT_TYPES}
    for skin_type in SKIN_TYPES:
        for concerns in [()] + [(c,) for c in CONCERNS]:
            result = recommend(SkinProfile(skin_type, concerns=concerns, product_types=PRODUCT_TYPES), product_client=snapshot())
            for r in result.recommendations:
                picks[r.product_type].add(r.code)
    counts = {t: len(c) for t, c in picks.items()}
    # Before the ranking model the same 40 profiles produced 19 distinct picks in total.
    assert sum(counts.values()) >= 24 and min(counts.values()) >= 3, counts


def test_rule_based_reasons_name_matched_ingredients():
    client = OpenBeautyFactsClient(live=False, fixture_path=SYNTHETIC_FIXTURE)
    rec = recommend(SkinProfile("dry", product_types=["moisturizer"]), product_client=client).recommendations[0]
    assert rec.name == "Sample Barrier Cream" and "ceramide" in rec.reasons[0]


def test_unsplit_label_text_cannot_earn_a_match_but_still_counts_for_avoiding():
    blob = "removes residues and leaves skin refreshed with a formula that contains niacinamide and salicylic acid and vitamin e"
    products = [prod("blob", [blob]), prod("real", ["aqua", "glycerin", "niacinamide"])]
    ranked = ProductSpace(products).rank({"niacinamide": 1.0, "salicylic": 1.0}, latent=0.0)
    assert [r.product.code for r in ranked] == ["real", "blob"]
    assert ranked[1].score == 0 and ranked[1].matched == ()
    assert products[0].contains("salicylic")  # the avoid filter stays conservative


def test_a_product_that_fits_every_profile_does_not_win_every_profile():
    everything = ["niacinamide", "salicylic acid", "ceramide np", "sodium hyaluronate", "panthenol",
                  "centella asiatica extract", "allantoin", "squalane", "zinc pca", "shea butter", "glycerin", "aqua"]
    tail = [f"t{i}" for i in range(12)]
    products = [prod("generalist", everything),
                prod("calming", ["aqua"] + tail[:8] + ["centella asiatica extract", "allantoin", "panthenol"]),
                prod("oil-control", ["aqua"] + tail[2:10] + ["salicylic acid", "zinc pca", "niacinamide"]),
                prod("barrier", ["aqua"] + tail[4:12] + ["ceramide np", "squalane", "shea butter"])]
    products += [prod(f"plain{i}", ["aqua", "glycerin", f"p{i}"]) for i in range(6)]
    space = ProductSpace(products)
    profiles = (("sensitive", ["redness"]), ("oily", ["oiliness"]), ("dry", ["dryness"]))

    def tops(**settings):
        return [space.rank(profile_weights(s, c), limit=1, **settings)[0].product.code for s, c in profiles]

    assert tops(specificity=0.0) == ["generalist"] * 3  # without the correction it wins everything
    assert tops() == ["calming", "oil-control", "barrier"]


def test_specificity_never_promotes_a_product_that_matches_nothing():
    products = [prod("match", ["aqua", "niacinamide"]), prod("none", ["aqua", "x"]), prod("none2", ["y", "z"])]
    ranked = ProductSpace(products).rank({"niacinamide": 1.0}, latent=0.0)
    assert ranked[0].product.code == "match" and [r.score for r in ranked[1:]] == [0, 0]
