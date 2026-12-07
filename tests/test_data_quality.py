"""Real crowd-sourced data is messy: keep off-type products and label text out."""

import pytest

from skincare_agent.obf_client import OpenBeautyFactsClient, is_relevant
from skincare_agent.products import Product


def product(name, categories=(), ingredients="Aqua, Glycerin"):
    return Product.from_obf(
        {"code": "1", "product_name": name, "categories_tags": list(categories), "ingredients_text": ingredients}
    )


@pytest.mark.parametrize(
    "name, categories",
    [
        ("Vanilla Bean Lip Balm", ["en:face", "en:lip-balms", "en:Moisturizers"]),
        ("Mizellen Augen Make-Up Entferner Pads", ["en:face", "en:cleansers", "en:eye-makeup-remover"]),
        ("18-in-1 Lavender Pure-Castile Soap", ["en:Face and Body Cleansers"]),
        ("Knock, Melt-in Body Toner Pistachio", ["en:Body toner"]),
        ("Ultra Sheer Body Mist Sunscreen", ["en:suncare", "en:sunscreen"]),
        ("Purple Hair Toner", []),
        ("INSTANT RECOVERY EYE CREAM", ["en:face", "en:facial-creams"]),
    ],
)
def test_off_type_products_are_not_relevant(name, categories):
    assert not is_relevant(product(name, categories))


@pytest.mark.parametrize(
    "name, categories",
    [
        ("Hydrating Cleanser", ["en:face", "en:cleansers"]),
        ("NIVEA Soft Moisturizing Cream", ["en:body", "en:face", "en:body-creams", "en:hand-creams"]),
        ("Age Renew Retinol Overnight Body & Face Lotion", ["en:body & face lotion"]),
        ("TXA Booster Shot Face and Eye Moisturizer", []),
        ("Skin Conditioner Toner", ["en:Skinvare"]),
        ("Rice Toner", []),
    ],
)
def test_face_products_stay_relevant(name, categories):
    assert is_relevant(product(name, categories))


def test_snapshot_search_leaves_out_lip_products():
    names = [p.name.lower() for p in OpenBeautyFactsClient(live=False).search("moisturizer", limit=50)]
    assert names and not any("lip" in n.split() or "dudak" in n for n in names)


def test_label_text_before_the_ingredient_list_is_ignored():
    p = product("Blemish control cleanser", ingredients=(
        "| SANS PARFUM NON COMEDOGENE | NON-DESSÉCHANT 2051506 66 - INGREDIENTS: AQUA/WATER, GLYCERIN, NIACINAMIDE"))
    assert p.ingredients == ("aqua/water", "glycerin", "niacinamide")
    assert not p.contains("fragrance")  # "SANS PARFUM" is a label claim, not an ingredient


def test_active_ingredients_listed_before_a_marker_are_kept():
    p = product("Facial Moisturizer SPF", ingredients=(
        "Avobenzone 2.8%, Homosalate 9.5%\n\nInactive ingredients: Water, Glycerin"))
    assert p.ingredients == ("avobenzone 2.8%", "homosalate 9.5%", "water", "glycerin")


def test_active_and_other_ingredient_sections_are_joined():
    p = product("Face Moisturizer", ingredients=(
        "ACTIVE INGREDIENTS: Octinoxate 7.50%, Avobenzone 2.20%. OTHER INGREDIENTS: Water, Cyclomethicone"))
    assert p.ingredients == ("octinoxate 7.50%", "avobenzone 2.20%", "water", "cyclomethicone")


def test_dash_separated_ingredient_lists_are_split():
    p = product("Revitalift Cleanser", ingredients="AQUA / WATER - SODIUM LAURETH SULFATE - COCO-BETAINE - GLYCERIN - SALICYLIC ACID")
    assert p.ingredients == ("aqua / water", "sodium laureth sulfate", "coco-betaine", "glycerin", "salicylic acid")


def test_bullet_and_pipe_separated_lists_are_split():
    assert product("X", ingredients="Aqua • Glycerin · Niacinamide | Panthenol").ingredients == (
        "aqua", "glycerin", "niacinamide", "panthenol")


def test_full_stop_separated_lists_are_split_without_breaking_names():
    p = product("Toner", ingredients="Aqua. Niacinamide. Sodium Hyaluronate. 1.2-Hexanediol, C.I. 77891.")
    assert p.ingredients == ("aqua", "niacinamide", "sodium hyaluronate", "1.2-hexanediol", "c.i. 77891")
