"""A skincare product, normalised from an Open Beauty Facts record."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

PRODUCT_URL = "https://world.openbeautyfacts.org/product/{code}"

# Ingredient-list names that a plain-English "avoid" term should also match.
SYNONYMS = {
    "fragrance": ("fragrance", "parfum", "perfume", "aroma"),
    "alcohol": ("alcohol denat", "denatured alcohol", "ethanol", "sd alcohol"),
}


# Between ingredients: comma, semicolon, bullet, pipe, " - ", or a full stop
# followed by a space (but not the one inside "C.I. 77891", nor after a one- or
# two-letter abbreviation such as "St. John's wort").
_SEPARATORS = re.compile(
    r"[,;•·|]|\s-\s|(?<![A-Za-z]\.[A-Za-z])(?<!\b[A-Za-z])(?<!\b[A-Za-z]{2})\.\s+(?=[A-Za-z0-9])"
)

# "Ingredients:", "Active ingredients:", "Other ingredients:" ... as printed on labels.
_MARKER = re.compile(r"(?:(?:in)?active|other)?\s*ingr[eé]dients?\s*:", re.IGNORECASE)


def _ingredient_list(text: str) -> str:
    """Drop label text typed in around the ingredient list (crowd-sourced data).

    Text before the first "Ingredients:" marker is kept only if it looks like a
    list itself (has a comma or percentages), e.g. active ingredients; marketing claims such as
    "SANS PARFUM" are dropped so they cannot be mistaken for ingredients.
    """
    first = _MARKER.search(text)
    prefix = text[: first.start()] if first else ""
    if first and "," not in prefix and "%" not in prefix:
        text = text[first.start():]
    return _MARKER.sub(", ", text)


@dataclass(frozen=True)
class Product:
    code: str
    name: str
    brand: str = ""
    categories: tuple[str, ...] = ()
    ingredients: tuple[str, ...] = ()  # lower-cased, in label order; empty = unknown
    vegan: bool = False
    url: str = ""

    @classmethod
    def from_obf(cls, raw: dict) -> "Product | None":
        """Build from one item of an OBF search response; None if unusable."""
        code = str(raw.get("code") or "").strip()
        name = str(raw.get("product_name") or "").strip()
        if not code or not name:
            return None
        text = _ingredient_list(str(raw.get("ingredients_text") or ""))
        ingredients = tuple(
            i for i in (re.sub(r"\s+", " ", part).strip(" .*").lower() for part in _SEPARATORS.split(text)) if i
        )
        return cls(
            code=code,
            name=name,
            brand=str(raw.get("brands") or "").split(",")[0].strip(),
            categories=tuple(str(c).split(":")[-1] for c in raw.get("categories_tags") or ()),
            ingredients=ingredients,
            vegan="en:vegan" in (raw.get("labels_tags") or ()),
            url=str(raw.get("url") or PRODUCT_URL.format(code=code)),
        )

    def contains(self, ingredient: str) -> bool:
        term = ingredient.strip().lower()
        needles = SYNONYMS.get(term, (term,))
        return any(n in i for n in needles for i in self.ingredients)

    def to_dict(self) -> dict:
        return asdict(self)
