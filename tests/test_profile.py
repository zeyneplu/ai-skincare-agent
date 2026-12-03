import pytest

from skincare_agent import ProfileError, SkinProfile


def test_normalises_input():
    p = SkinProfile(" Oily ", concerns=["Oiliness", "oiliness", ""], product_types=["Serum"])
    assert p.skin_type == "oily"
    assert p.concerns == ("oiliness",)
    assert p.product_types == ("serum",)


def test_defaults():
    p = SkinProfile("dry")
    assert p.product_types == ("cleanser", "moisturizer", "sunscreen")
    assert p.avoid_ingredients == ()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"skin_type": "scaly"},
        {"skin_type": "dry", "concerns": ["eczema"]},  # medical condition: rejected
        {"skin_type": "dry", "product_types": ["lipstick"]},
        {"skin_type": "dry", "product_types": []},
    ],
)
def test_rejects_invalid(kwargs):
    with pytest.raises(ProfileError):
        SkinProfile(**kwargs)


def test_fragrance_free_adds_avoid_once():
    p = SkinProfile("sensitive", avoid_ingredients=["Fragrance", "alcohol"], fragrance_free=True)
    assert p.avoid_ingredients == ("fragrance", "alcohol")
    assert SkinProfile("sensitive", fragrance_free=True).avoid_ingredients == ("fragrance",)


def test_describe():
    text = SkinProfile("combination", concerns=["redness"], vegan=True, notes=" budget under 20 ").describe()
    assert "Skin type: combination" in text
    assert "Concerns: redness" in text
    assert "Vegan only: yes" in text
    assert "Notes: budget under 20" in text
