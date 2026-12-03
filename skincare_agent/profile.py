"""The user's input: skin type and preferences, validated and normalised."""

from __future__ import annotations

from dataclasses import dataclass, field

SKIN_TYPES = ("dry", "oily", "combination", "normal", "sensitive")

# Cosmetic concerns only. Medical conditions are deliberately not accepted:
# this app does not give medical advice.
CONCERNS = ("dryness", "oiliness", "dullness", "redness", "fine lines", "uneven tone", "large pores")

PRODUCT_TYPES = ("cleanser", "moisturizer", "serum", "sunscreen", "toner")


class ProfileError(ValueError):
    """Raised when profile input is invalid."""


def _clean(values, allowed: tuple[str, ...] | None, label: str) -> tuple[str, ...]:
    out: list[str] = []
    for v in values or ():
        v = str(v).strip().lower()
        if not v:
            continue
        if allowed is not None and v not in allowed:
            raise ProfileError(f"Unknown {label} {v!r}. Choose from: {', '.join(allowed)}")
        if v not in out:
            out.append(v)
    return tuple(out)


@dataclass(frozen=True)
class SkinProfile:
    skin_type: str
    concerns: tuple[str, ...] = ()
    product_types: tuple[str, ...] = ("cleanser", "moisturizer", "sunscreen")
    avoid_ingredients: tuple[str, ...] = ()  # free text, e.g. "fragrance", "alcohol"
    fragrance_free: bool = False
    vegan: bool = False
    notes: str = field(default="")

    def __post_init__(self):
        skin_type = str(self.skin_type).strip().lower()
        if skin_type not in SKIN_TYPES:
            raise ProfileError(f"Unknown skin type {self.skin_type!r}. Choose from: {', '.join(SKIN_TYPES)}")
        product_types = _clean(self.product_types, PRODUCT_TYPES, "product type")
        if not product_types:
            raise ProfileError("Pick at least one product type.")
        avoid = _clean(self.avoid_ingredients, None, "ingredient")
        if self.fragrance_free and "fragrance" not in avoid:
            avoid += ("fragrance",)
        object.__setattr__(self, "skin_type", skin_type)
        object.__setattr__(self, "concerns", _clean(self.concerns, CONCERNS, "concern"))
        object.__setattr__(self, "product_types", product_types)
        object.__setattr__(self, "avoid_ingredients", avoid)
        object.__setattr__(self, "notes", str(self.notes).strip()[:500])

    def describe(self) -> str:
        """Plain-text summary, used later as the agent's user message."""
        lines = [
            f"Skin type: {self.skin_type}",
            f"Concerns: {', '.join(self.concerns) or 'none given'}",
            f"Looking for: {', '.join(self.product_types)}",
            f"Avoid ingredients: {', '.join(self.avoid_ingredients) or 'none'}",
            f"Vegan only: {'yes' if self.vegan else 'no'}",
        ]
        if self.notes:
            lines.append(f"Notes: {self.notes}")
        return "\n".join(lines)
