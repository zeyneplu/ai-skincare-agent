"""Product lookup against Open Beauty Facts (https://world.openbeautyfacts.org).

Two modes:
- offline (default): answers from a bundled snapshot of REAL search responses,
  recorded from the live API (fixtures/obf_snapshot.json, ODbL).
- live (SKINCARE_LIVE_API=1): calls the public search endpoint. No key needed.

The tests use a small SYNTHETIC fixture instead (fixtures/obf_search.json,
made-up "Sample ..." products), via `fixture_path` or SKINCARE_FIXTURE.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import replace
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Iterable

from .products import Product
from .profile import PRODUCT_TYPES

SEARCH_URL = "https://world.openbeautyfacts.org/cgi/search.pl"
FIELDS = "code,product_name,brands,categories_tags,ingredients_text,labels_tags,url"
SNAPSHOT = Path(__file__).parent / "fixtures" / "obf_snapshot.json"  # real, recorded
SYNTHETIC_FIXTURE = Path(__file__).parent / "fixtures" / "obf_search.json"  # made up, for tests
LIVE_SOURCE = "Open Beauty Facts (live)"
SYNTHETIC_SOURCE = "Synthetic sample data (not real products)"
USER_AGENT = "ai-skincare-agent/0.1 (student portfolio project)"

# Full-text search terms per product type, chosen by running them against the
# real API on 2026-12-07 (PLAN.md, step 8). The category taxonomy is too thinly
# filled in to search by category tag.
SEARCH_TERMS = {
    "cleanser": "cleanser",
    "moisturizer": "face moisturizer",
    "serum": "face serum",
    "sunscreen": "sunscreen",
    "toner": "toner",
}

HttpGet = Callable[[str, dict, float], str]


class ProductAPIError(RuntimeError):
    """The product API could not be reached or returned something unusable."""


def _urllib_get(url: str, headers: dict, timeout: float) -> str:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


# Words that mark a product as not a face-care product of the searched type.
# The search is by words, not category, so it also returns lip balms, hair
# toners, make-up removers and body-only products (seen in the real data).
OFF_TYPE_WORDS = {"lip", "lips", "hair", "shampoo", "soap", "remover", "scalp", "nail", "foot", "deodorant"}
FACE_WORDS = {"face", "facial"}


def is_relevant(product) -> bool:
    """False for products that are clearly not face care, judged by name and categories."""
    name_words = set(re.findall(r"[a-z]+", product.name.lower()))
    words = name_words | set(re.findall(r"[a-z]+", " ".join(product.categories).lower()))
    if words & OFF_TYPE_WORDS:
        return False
    if name_words & {"eye", "eyes"} and not name_words & FACE_WORDS:
        return False
    if "body" in words and not words & FACE_WORDS:
        return False
    return True


def describe_source(client) -> str:
    """`client.data_source`, with a fallback for stand-in clients that only have `.live`."""
    try:
        return client.data_source
    except ProductAPIError:
        return "Product data unavailable"
    except AttributeError:
        return LIVE_SOURCE if getattr(client, "live", False) else SYNTHETIC_SOURCE


def live_search_url(product_type: str, page: int = 1) -> str:
    """The search request for one product type, limited to products whose
    ingredient list has been entered. Live mode uses page 1 only; later pages
    were used to record the snapshot."""
    query = urllib.parse.urlencode(
        {
            "search_terms": SEARCH_TERMS[product_type],
            "search_simple": 1,
            "action": "process",
            "json": 1,
            "page_size": 50,
            "tagtype_0": "states",
            "tag_contains_0": "contains",
            "tag_0": "ingredients-completed",
            "fields": FIELDS,
        }
    )
    return f"{SEARCH_URL}?{query}" + (f"&page={page}" if page > 1 else "")


class OpenBeautyFactsClient:
    def __init__(
        self,
        live: bool | None = None,
        http_get: HttpGet | None = None,
        timeout: float = 10.0,
        fixture_path: str | Path | None = None,
    ):
        self.live = os.environ.get("SKINCARE_LIVE_API") == "1" if live is None else live
        self._http_get = http_get or _urllib_get
        self.timeout = timeout
        self.fixture_path = Path(fixture_path or os.environ.get("SKINCARE_FIXTURE") or SNAPSHOT)
        self._offline_data: dict | None = None

    def _offline(self) -> dict:
        if self._offline_data is None:
            try:
                data = json.loads(self.fixture_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise ProductAPIError(f"Could not read product data file {self.fixture_path}: {exc}") from exc
            if not isinstance(data, dict) or not isinstance(data.get("responses"), dict):
                raise ProductAPIError(f"Product data file {self.fixture_path} has no 'responses'.")
            self._offline_data = data
        return self._offline_data

    @property
    def synthetic(self) -> bool:
        """True when answers come from made-up data: an offline file with no recording date."""
        return not self.live and not self._offline().get("recorded")

    @property
    def data_source(self) -> str:
        """Where the products come from, in words shown to users and to Claude."""
        if self.live:
            return LIVE_SOURCE
        if self.synthetic:
            return SYNTHETIC_SOURCE
        return f"Open Beauty Facts snapshot (recorded {self._offline()['recorded']})"

    def search(
        self,
        product_type: str,
        avoid_ingredients: Iterable[str] = (),
        vegan: bool = False,
        limit: int = 10,
    ) -> list[Product]:
        """Products of one type, minus any that break the user's constraints.

        When ingredients must be avoided, products with no ingredient list are
        dropped too: we cannot vouch for them.
        """
        product_type = product_type.strip().lower()
        if product_type not in PRODUCT_TYPES:
            raise ValueError(f"Unknown product type {product_type!r}. Choose from: {', '.join(PRODUCT_TYPES)}")
        avoid = [a for a in avoid_ingredients if a.strip()]
        payload = self._fetch_live(product_type) if self.live else self._fetch_fixture(product_type)
        items = payload.get("products") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise ProductAPIError("Product API response had no 'products' list.")
        out = []
        for raw in items:
            p = Product.from_obf(raw) if isinstance(raw, dict) else None
            if p is None or not is_relevant(p) or (vegan and not p.vegan):
                continue
            if avoid and (not p.ingredients or any(p.contains(a) for a in avoid)):
                continue
            if self.synthetic:
                p = replace(p, url="")  # made-up barcodes: a link would mislead
            out.append(p)
        return out[: max(limit, 0)]

    def _fetch_fixture(self, product_type: str) -> dict:
        return self._offline()["responses"].get(product_type)

    def _fetch_live(self, product_type: str) -> dict:
        try:
            body = self._http_get(live_search_url(product_type), {"User-Agent": USER_AGENT}, self.timeout)
            return json.loads(body)
        except (OSError, ValueError) as exc:
            raise ProductAPIError(f"Product API request failed: {exc}") from exc
