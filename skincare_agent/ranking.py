"""The recommender model: a content-based ranking over a products x ingredients matrix.

Rows are products, columns are ingredients. Each cell is weighted by
- position: ingredients are listed in descending concentration, so earlier counts more;
- rarity (IDF): an ingredient most products share (water, glycerin) says little.

A truncated SVD of that matrix gives a small latent space in which products
with similar formulations lie close together. The user's profile becomes a
vector over the same ingredient columns, so the score of a product is

    (1 - latent) * cosine in ingredient space      (has what was asked for)
    + latent     * cosine in the latent space      (formulated like products that do)

The final list is chosen with maximal marginal relevance: each next pick is
traded off against its similarity to the picks already made (and a same-brand
penalty), so near-duplicates do not fill the top.

There are no user ratings to learn from, so this is not collaborative
filtering: the only thing "trained" is the latent space, fitted on the product
data itself each time a ProductSpace is built (milliseconds for a few hundred
products).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from .profile import CONCERNS, SKIN_TYPES

# Ingredient-name stems commonly associated with each skin type / concern
# (cosmetic, not medical). Matched as substrings of ingredient names.
GOOD_FOR = {
    "dry": ("ceramide", "glycerin", "hyaluron", "squalane", "shea", "panthenol"),
    "oily": ("niacinamide", "salicylic", "zinc", "hyaluron"),
    "combination": ("niacinamide", "hyaluron", "glycerin"),
    "normal": ("glycerin", "hyaluron", "panthenol"),
    "sensitive": ("panthenol", "centella", "ceramide", "allantoin", "zinc oxide"),
    "dryness": ("ceramide", "hyaluron", "squalane", "shea", "urea"),
    "oiliness": ("niacinamide", "salicylic", "zinc"),
    "dullness": ("ascorb", "glycolic", "niacinamide", "lactic"),
    "redness": ("centella", "niacinamide", "panthenol", "allantoin"),
    "fine lines": ("retin", "ascorb", "hyaluron", "peptide", "squalane"),
    "uneven tone": ("niacinamide", "ascorb", "glycolic", "arbutin"),
    "large pores": ("niacinamide", "salicylic", "zinc"),
}
SKIN_TYPE_WEIGHT = 1.0
CONCERN_WEIGHT = 2.0
PREFERENCE_WEIGHT = 2.5

# Everyday names -> the stem found in ingredient lists.
QUERY_ALIASES = {
    "hyaluronic acid": "hyaluron",
    "hyaluronic": "hyaluron",
    "vitamin c": "ascorb",
    "ascorbic acid": "ascorb",
    "ascorbic": "ascorb",
    "vitamin e": "tocopher",
    "vitamin b5": "panthenol",
    "vitamin b3": "niacinamide",
    "retinol": "retin",
    "retinoid": "retin",
    "bha": "salicylic",
    "salicylic acid": "salicylic",
    "aha": "glycolic",
    "glycolic acid": "glycolic",
    "lactic acid": "lactic",
    "cica": "centella",
    "peptides": "peptide",
    "ceramides": "ceramide",
}

# Different spellings of one ingredient -> one column.
COLUMN_ALIASES = {"aqua": "water", "eau": "water", "parfum": "fragrance", "perfume": "fragrance"}

SAME_BRAND_SIMILARITY = 0.6
MIN_POSITION_WEIGHT = 0.3
MAX_NAME_LENGTH = 60  # longer entries are unsplit label text, not an ingredient name
MIN_TERM_LENGTH = 3
# Words too generic to say anything about a product when asked for as a preference.
GENERIC_TERMS = {"acid", "oil", "extract", "water", "sodium", "alcohol", "vitamin", "serum", "cream"}
# Ingredients that contain a stem but are something else (preservatives, here).
NOT_A_MATCH = {"urea": ("imidazolidinyl urea", "diazolidinyl urea")}


def profile_weights(skin_type=None, concerns=(), prefer_ingredients=()) -> dict[str, float]:
    """The query: ingredient stems the profile points to, with how much each matters."""
    weights: dict[str, float] = {}

    def add(term: str, weight: float) -> None:
        term = QUERY_ALIASES.get(term, term)
        if term:
            weights[term] = max(weights.get(term, 0.0), weight)

    for term in GOOD_FOR.get(skin_type or "", ()):
        add(term, SKIN_TYPE_WEIGHT)
    for concern in concerns:
        for term in GOOD_FOR.get(concern, ()):
            add(term, CONCERN_WEIGHT)
    for term in prefer_ingredients:
        add(normalise_preference(term), PREFERENCE_WEIGHT)
    return weights


def normalise_preference(term) -> str:
    """A free-text preference as a matchable stem; "" if it is too short or generic to use.

    "Niacinamide 10%" -> "niacinamide", "Salicylic Acid (BHA)" -> "salicylic", "vitamin c serum" -> "ascorb".
    """
    term = re.sub(r"\([^)]*\)|\d+([.,]\d+)?\s*%", " ", str(term).lower())
    term = re.sub(r"\s+", " ", term).strip(" .*:-")
    for alias in sorted(QUERY_ALIASES, key=len, reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", term):
            return QUERY_ALIASES[alias]
    if len(term) < MIN_TERM_LENGTH or term in GENERIC_TERMS:
        return ""
    return term


def stem_matches(stem: str, name: str) -> bool:
    """True if ingredient `name` counts as containing `stem`."""
    return stem in name and name not in NOT_A_MATCH.get(stem, ())


def _column_names(ingredient: str) -> list[str]:
    """Column name(s) for one label entry: "Aqua/Water (Eau) 5%" -> ["water"]."""
    names = []
    if len(ingredient) > MAX_NAME_LENGTH:
        return names
    for part in re.split(r"[/()\[\]]", ingredient.lower()):
        part = re.sub(r"\d+([.,]\d+)?\s*%", "", part).strip(" .*:-")
        part = COLUMN_ALIASES.get(part, part)
        if len(part) > 1 and part not in names:
            names.append(part)
    return names


def _unit_rows(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return np.divide(matrix, norms, out=np.zeros_like(matrix), where=norms > 0)


@dataclass(frozen=True)
class Ranked:
    product: object
    score: float
    matched: tuple[str, ...]  # query terms found in the product's ingredient list


class ProductSpace:
    """Products embedded as rows of a weighted ingredient matrix, plus its latent space."""

    def __init__(self, products, k: int = 16):
        self.products = list(products)
        self._baselines: dict[float, np.ndarray] = {}
        rows = [[name for ing in p.ingredients for name in _column_names(ing)] for p in self.products]
        self.columns = sorted({name for row in rows for name in row})
        index = {name: j for j, name in enumerate(self.columns)}
        n, m = len(self.products), len(self.columns)

        tf = np.zeros((n, m))
        for i, row in enumerate(rows):
            for pos, name in enumerate(row):
                weight = 1.0 - (1.0 - MIN_POSITION_WEIGHT) * pos / max(len(row) - 1, 1)
                tf[i, index[name]] = max(tf[i, index[name]], weight)
        df = (tf > 0).sum(axis=0) if n else np.zeros(m)
        self.idf = np.log((1 + n) / (1 + df)) + 1.0
        self.matrix = _unit_rows(tf * self.idf)  # products x ingredients

        # Latent space: truncated SVD of the matrix ("fit" on the catalogue itself).
        # Keep it a real compression: at full rank the latent space only memorises
        # the matrix (the evaluation script shows held-out recovery falling to chance).
        k = max(0, min(k, n // 2, m))
        if k:
            try:
                u, s, vt = np.linalg.svd(self.matrix, full_matrices=False)
            except np.linalg.LinAlgError:
                k = 0  # no latent space: direct matching still works
        if k:
            self.components = vt[:k]  # latent dimensions x ingredients
            self.latent = _unit_rows(u[:, :k] * s[:k])  # products x latent dimensions
        else:
            self.components = np.zeros((0, m))
            self.latent = np.zeros((n, 0))

    def query_vector(self, weights: dict[str, float]) -> np.ndarray:
        q = np.zeros(len(self.columns))
        for j, name in enumerate(self.columns):
            hits = [w for term, w in weights.items() if stem_matches(term, name)]
            if hits:
                q[j] = max(hits) * self.idf[j]
        return q

    def scores(self, weights: dict[str, float], latent: float = 0.3) -> np.ndarray:
        q = self.query_vector(weights)
        if not q.any():
            return np.zeros(len(self.products))
        direct = self.matrix @ (q / np.linalg.norm(q))
        q_latent = self.components @ q
        norm = np.linalg.norm(q_latent)
        similar = self.latent @ (q_latent / norm) if norm > 0 else np.zeros(len(self.products))
        combined = (1.0 - latent) * direct + latent * np.clip(similar, 0.0, None)
        return np.where(combined > 1e-9, combined, 0.0)

    def baseline(self, latent: float = 0.3) -> np.ndarray:
        """Each product's average score over every skin type x concern profile.

        A product with a long list of popular actives fits every profile a little
        and would win all of them; this is its "fits anyone" level, which `rank`
        subtracts so that what counts is fitting this profile in particular.
        """
        if latent not in self._baselines:
            profiles = [(s, c) for s in SKIN_TYPES for c in [()] + [(x,) for x in CONCERNS]]
            rows = [self.scores(profile_weights(s, c), latent) for s, c in profiles]
            self._baselines[latent] = np.mean(rows, axis=0) if len(self.products) else np.zeros(0)
        return self._baselines[latent]

    def rank(
        self,
        weights: dict[str, float],
        limit: int = 10,
        diversity: float = 0.5,
        latent: float = 0.3,
        specificity: float = 1.0,
    ) -> list[Ranked]:
        """Best `limit` products for the query, most relevant first, near-duplicates spread out.

        Order is by score minus `specificity` x the product's baseline (see `baseline`).
        Products that score zero keep their original order after the scored ones.
        """
        scores = self.scores(weights, latent)
        adjusted = scores - specificity * self.baseline(latent) if specificity else scores
        scored = scores > 0
        # Relevance on a 0..1 scale for the selection step. Shift only when the
        # correction pushed something below zero, so the weakest match keeps some weight.
        low = min(float(adjusted[scored].min()), 0.0) if scored.any() else 0.0
        span = float(adjusted[scored].max()) - low if scored.any() else 0.0
        relevance = np.where(scored, (adjusted - low) / span if span > 0 else 1.0, 0.0)
        # Maximal marginal relevance: trade each next pick's relevance against its
        # similarity to the picks already made (same brand counts as fairly similar).
        brands = np.array([p.brand.strip().casefold() for p in self.products], dtype=object)
        candidates = np.flatnonzero(scored)
        candidates = candidates[np.argsort(-relevance[candidates], kind="stable")]
        overlap = np.zeros(len(self.products))
        available = np.zeros(len(self.products), dtype=bool)
        available[candidates] = True
        chosen: list[int] = []
        while available.any() and len(chosen) < limit:
            value = np.where(available, (1.0 - diversity) * relevance - diversity * overlap, -np.inf)
            best = int(candidates[np.argmax(value[candidates])])  # ties: the more relevant one
            chosen.append(best)
            available[best] = False
            similarity = self.matrix @ self.matrix[best]
            if brands[best]:
                similarity = np.where(brands == brands[best], np.maximum(similarity, SAME_BRAND_SIMILARITY), similarity)
            overlap = np.maximum(overlap, similarity)
        chosen += [i for i in range(len(self.products)) if scores[i] <= 0][: max(limit - len(chosen), 0)]
        return [Ranked(self.products[i], round(float(scores[i]), 4), self._matched(i, weights)) for i in chosen]

    def _matched(self, i: int, weights: dict[str, float]) -> tuple[str, ...]:
        names = [name for ing in self.products[i].ingredients for name in _column_names(ing)]
        found = [t for t in weights if any(stem_matches(t, name) for name in names)]
        return tuple(sorted(found, key=lambda t: (-weights[t], t)))

    def unmatched(self, stems) -> list[str]:
        """The stems that no product in this space contains."""
        return [s for s in stems if not any(stem_matches(s, name) for name in self.columns)]


def label_names(product, stems) -> list[str]:
    """The product's own ingredient names (as printed) that match the stems, without duplicates."""
    found = []
    for stem in stems:
        for ing in product.ingredients:
            if len(ing) <= MAX_NAME_LENGTH and any(stem_matches(stem, name) for name in _column_names(ing)):
                if ing not in found:
                    found.append(ing)
                break
    return found


@lru_cache(maxsize=32)
def _space(products: tuple) -> ProductSpace:
    return ProductSpace(products)


def space_for(products) -> ProductSpace:
    """The ProductSpace for this exact list of products, built once and reused
    (the matrix and its SVD do not change while the pool is the same)."""
    return _space(tuple(products))


__all__ = ["GOOD_FOR", "ProductSpace", "Ranked", "label_names", "normalise_preference", "profile_weights", "space_for"]
