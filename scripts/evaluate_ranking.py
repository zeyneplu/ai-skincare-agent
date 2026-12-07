"""Offline evaluation of the ranking model on the bundled product snapshot.

There are no user ratings, so "accuracy" cannot be measured. This reports what can be:
  variety   - distinct top picks across 40 profiles (5 skin types x none/each concern)
  fit       - share of top-3 results containing an ingredient tied to the profile's concern
  brands    - largest share one brand takes of a top-10
The rows add one setting at a time; "specificity" subtracts each product's average
score over all profiles, so a product that suits everyone a little stops winning everywhere.
  held-out  - latent space check: hide a wanted ingredient from a product that has it;
              where does the latent score still rank it among products without it?
              (0.50 = chance, higher = the latent space carries real formulation signal)

Run:  python scripts/evaluate_ranking.py
"""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skincare_agent.obf_client import OpenBeautyFactsClient  # noqa: E402
from skincare_agent.profile import CONCERNS, PRODUCT_TYPES, SKIN_TYPES  # noqa: E402
from skincare_agent.ranking import GOOD_FOR, ProductSpace, profile_weights, space_for  # noqa: E402

PROFILES = [(s, c) for s in SKIN_TYPES for c in [()] + [(x,) for x in CONCERNS]]


def has_any(product, stems) -> bool:
    return any(stem in ing for stem in stems for ing in product.ingredients)


def evaluate(pools, rank_fn) -> dict:
    top1, fit, brand_share = {t: set() for t in pools}, [], []
    for skin_type, concerns in PROFILES:
        for product_type, pool in pools.items():
            top = rank_fn(pool, skin_type, concerns)
            if not top:
                continue
            top1[product_type].add(top[0].code)
            if concerns:
                stems = GOOD_FOR[concerns[0]]
                fit.append(np.mean([has_any(p, stems) for p in top[:3]]))
            brands = [p.brand.casefold() for p in top[:10] if p.brand]
            if brands:
                brand_share.append(max(brands.count(b) for b in set(brands)) / len(top[:10]))
    return {
        "variety": sum(len(v) for v in top1.values()) / len(top1),
        "fit": float(np.mean(fit)),
        "brands": float(np.mean(brand_share)),
    }


def held_out(pools, k: int) -> tuple[float, int]:
    """Mean percentile of a product among non-matching products after hiding the queried ingredient."""
    percentiles, used = [], 0
    stems = sorted({s for group in GOOD_FOR.values() for s in group})
    for pool in pools.values():
        for stem in stems:
            holders = [i for i, p in enumerate(pool) if has_any(p, [stem])]
            if not 3 <= len(holders) <= len(pool) - 3:
                continue
            for i in holders:
                hidden = replace(pool[i], ingredients=tuple(x for x in pool[i].ingredients if stem not in x))
                space = ProductSpace(pool[:i] + [hidden] + pool[i + 1:], k=k)
                used = max(used, space.components.shape[0])
                q = space.components @ space.query_vector({stem: 1.0})
                if not q.any():
                    continue
                latent = space.latent @ (q / np.linalg.norm(q))
                others = [j for j in range(len(pool)) if j not in holders]
                percentiles.append(float(np.mean([latent[i] > latent[j] for j in others])))
    return (float(np.mean(percentiles)) if percentiles else float("nan")), used


def main() -> None:
    client = OpenBeautyFactsClient(live=False)
    pools = {t: client.search(t, limit=1000) for t in PRODUCT_TYPES}
    print(f"data: {client.data_source}; products per type: { {t: len(p) for t, p in pools.items()} }")
    print(f"{len(PROFILES)} profiles x {len(pools)} product types\n")
    print(f"{'configuration':<34}{'variety':>8}{'fit':>7}{'brands':>8}")
    def model(**settings):
        return lambda pool, s, c: [r.product for r in space_for(pool).rank(profile_weights(s, c), limit=10, **settings)]

    rows = [
        ("first-N (no model, old behaviour)", lambda pool, s, c: pool[:10]),
        ("model, no corrections", model(specificity=0.0, diversity=0.0, latent=0.0)),
        ("+ latent space 0.3", model(specificity=0.0, diversity=0.0)),
        ("+ diversity 0.5", model(specificity=0.0)),
        ("+ specificity 0.5", model(specificity=0.5)),
        ("+ specificity 1.0  (default)", model()),
        ("+ specificity 1.5", model(specificity=1.5)),
    ]
    for name, fn in rows:
        m = evaluate(pools, fn)
        print(f"{name:<34}{m['variety']:>8.1f}{m['fit']:>7.2f}{m['brands']:>8.2f}")
    print("\nheld-out ingredient recovery (0.50 = chance):")
    for k in (4, 8, 16, 32):
        score, used = held_out(pools, k)
        note = "" if used == k else f"  (capped at {used}: at most half the products in a pool)"
        print(f"  latent dimensions k={k:<3} {score:.2f}{note}")


if __name__ == "__main__":
    main()
