"""Product lookup against Open Beauty Facts (https://world.openbeautyfacts.org).

Two modes:
- offline (default): answers from the bundled fixture, which is SYNTHETIC
  (hand-written in the API's response shape; see PLAN.md).
- live (SKINCARE_LIVE_API=1): calls the public search endpoint. No key needed.
"""

from __future__ import annotations

import json
import os
from dataclasses import replace
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Iterable

from .products import Product
from .profile import PRODUCT_TYPES

SEARCH_URL = "https://world.openbeautyfacts.org/cgi/search.pl"
FIELDS = "code,product_name,brands,categories_tags,ingredients_text,labels_tags,url"
FIXTURE = Path(__file__).parent / "fixtures" / "obf_search.json"
USER_AGENT = "ai-skincare-agent/0.1 (student portfolio project)"

HttpGet = Callable[[str, dict, float], str]


class ProductAPIError(RuntimeError):
    """The product API could not be reached or returned something unusable."""


def _urllib_get(url: str, headers: dict, timeout: float) -> str:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


class OpenBeautyFactsClient:
    def __init__(self, live: bool | None = None, http_get: HttpGet | None = None, timeout: float = 10.0):
        self.live = os.environ.get("SKINCARE_LIVE_API") == "1" if live is None else live
        self._http_get = http_get or _urllib_get
        self.timeout = timeout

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
            if p is None or (vegan and not p.vegan):
                continue
            if avoid and (not p.ingredients or any(p.contains(a) for a in avoid)):
                continue
            if not self.live:
                p = replace(p, url="")  # sample barcodes are fake: a link would mislead
            out.append(p)
        return out[: max(limit, 0)]

    def _fetch_fixture(self, product_type: str) -> dict:
        return json.loads(FIXTURE.read_text(encoding="utf-8"))["responses"][product_type]

    def _fetch_live(self, product_type: str) -> dict:
        query = urllib.parse.urlencode(
            {
                "search_terms": product_type,
                "search_simple": 1,
                "action": "process",
                "json": 1,
                "page_size": 50,
                "fields": FIELDS,
            }
        )
        try:
            body = self._http_get(f"{SEARCH_URL}?{query}", {"User-Agent": USER_AGENT}, self.timeout)
            return json.loads(body)
        except (OSError, ValueError) as exc:
            raise ProductAPIError(f"Product API request failed: {exc}") from exc
