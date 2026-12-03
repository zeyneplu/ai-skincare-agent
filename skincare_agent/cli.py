"""Command line: python -m skincare_agent --skin-type dry --product moisturizer"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict

from .profile import CONCERNS, PRODUCT_TYPES, SKIN_TYPES, ProfileError, SkinProfile


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m skincare_agent",
        description="Skincare product suggestions for your skin type. Not medical advice.",
    )
    p.add_argument("--skin-type", required=True, help=f"one of: {', '.join(SKIN_TYPES)}")
    p.add_argument("--concern", action="append", default=[], help=f"repeatable; one of: {', '.join(CONCERNS)}")
    p.add_argument("--product", action="append", default=[], help=f"repeatable; one of: {', '.join(PRODUCT_TYPES)}")
    p.add_argument("--avoid", action="append", default=[], help="ingredient to avoid (repeatable)")
    p.add_argument("--fragrance-free", action="store_true")
    p.add_argument("--vegan", action="store_true")
    p.add_argument("--notes", default="")
    p.add_argument("--json", action="store_true", help="print the result as JSON")
    return p


def _format(result) -> str:
    lines = [f"Mode: {result.mode} | Data: {result.data_source}", ""]
    if not result.recommendations:
        lines.append("No recommendations.")
    for r in result.recommendations:
        lines.append(f"[{r.product_type}] {r.name}" + (f" ({r.brand})" if r.brand else ""))
        lines += [f"  - {reason}" for reason in r.reasons]
        if r.url:
            lines.append(f"  {r.url}")
    lines += ["", result.summary]
    if result.warnings:
        lines += ["", "Warnings:"] + [f"  ! {w}" for w in result.warnings]
    lines += ["", result.disclaimer]
    return "\n".join(lines)


def main(argv=None, recommend_fn=None) -> int:
    args = _parser().parse_args(argv)
    kwargs = dict(
        concerns=args.concern,
        avoid_ingredients=args.avoid,
        fragrance_free=args.fragrance_free,
        vegan=args.vegan,
        notes=args.notes,
    )
    if args.product:
        kwargs["product_types"] = args.product
    try:
        profile = SkinProfile(args.skin_type, **kwargs)
    except ProfileError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if recommend_fn is None:
        from .agent import recommend as recommend_fn
    result = recommend_fn(profile)
    print(json.dumps(asdict(result), indent=2) if args.json else _format(result))
    return 0
