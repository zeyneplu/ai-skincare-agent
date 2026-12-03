# ai-skincare-agent

A portfolio project, **in progress**: an AI agent that will take your skin type
and preferences, look up real skincare products through a product API, and
return personalised recommendations with reasons.

> **Not medical advice.** This project suggests cosmetic products only. It does
> not diagnose or treat anything. For skin conditions, see a dermatologist.

## What works right now

Only the first building block: `SkinProfile`, a validated model of the user's
input (skin type, cosmetic concerns, product types wanted, ingredients to
avoid, vegan / fragrance-free preferences).

There is no product lookup, no AI agent and no UI yet. See [PLAN.md](PLAN.md)
for the remaining steps and the decisions made so far.

## Run the tests

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest
```

## Try it

```bash
python -c "from skincare_agent import SkinProfile; print(SkinProfile('oily', concerns=['oiliness'], fragrance_free=True).describe())"
```
