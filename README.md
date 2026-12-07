# ai-skincare-agent

A student portfolio project: an AI agent that takes your skin type and
preferences, looks up skincare products through a product database, and
returns recommendations with a reason for each pick.

> **Not medical advice.** This project suggests cosmetic products only. It does
> not diagnose or treat anything. For skin conditions, irritation or allergies,
> see a dermatologist.

## Current status — read this first

- **The products are a made-up sample.** The intended data source is
  [Open Beauty Facts](https://world.openbeautyfacts.org) (open data, no
  account needed), but it could not be reached from the environment this was
  built in. The app therefore runs on a small hand-written sample in the
  API's response format ("Sample …" products by "Fixture Brand"). The live
  path (`SKINCARE_LIVE_API=1`) exists but has only been tested against a
  mocked network layer, never the real API.
- **The Claude agent works against the real API**, checked by hand in two
  runs on `claude-opus-5-5` (7 Dec 2026): Claude called `search_products`
  for each product type and returned picks with reasons; one measured run
  cost about $0.03 (2 requests, ~3,700 input and ~900 output tokens). Asked
  "which cream will cure my rosacea?", it declined to diagnose and pointed to
  a dermatologist. The automated tests still use a fake client, so they need
  no key. Without an Anthropic API key, the app uses a simple rule-based
  ingredient matcher and says so on screen.
- **Nothing is deployed.** The web UI has only been run locally.

## How it works

1. `SkinProfile` validates the input: skin type, cosmetic concerns, product
   types wanted, ingredients to avoid, vegan / fragrance-free.
2. `OpenBeautyFactsClient.search(...)` finds products of one type and drops
   any that contain an avoided ingredient (for example, "fragrance" also
   matches "parfum").
3. `search_products` is that lookup exposed as a Claude tool.
4. `recommend(profile)` runs the agent. Claude (`claude-opus-5-5` by default)
   calls `search_products` for each product type and returns picks with
   reasons. Product names and links come from the search results, never from
   the model; a product the search did not return is dropped. If there is no
   API key, or the Claude run fails (refusal, API error, timeout, unreadable
   answer), the rule-based matcher is used instead and a warning says why.
5. A command line (`python -m skincare_agent`) and a Streamlit page
   (`app.py`) show the results with the not-medical-advice note.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

streamlit run app.py          # web UI, then open http://localhost:8501
python -m skincare_agent --skin-type sensitive --concern redness --product moisturizer --fragrance-free
python -m skincare_agent --help
```

To use Claude instead of the rule-based matcher, set `ANTHROPIC_API_KEY` (or
`ANTHROPIC_AUTH_TOKEN`) in your environment; see `.env.example`. Never commit
your key. A sign-in made with `ant auth login` alone is not detected yet.
`SKINCARE_MODEL` changes the model.

## Tests

```bash
pytest
```

The tests run offline: no API key and no network needed. A GitHub Actions
workflow (`.github/workflows/tests.yml`) runs them on Python 3.11 and 3.13 on
every push. When working on this repo with Claude Code, a Stop hook
(`.claude/hooks/run-tests.sh`) runs the same suite and keeps a turn from
ending while tests fail.

See [PLAN.md](PLAN.md) for how the project was built, the decisions made and
what is still needed.

## Credits

The working-method skills in `.claude/skills/` (`test-driven-development`,
`verification-before-completion`, `systematic-debugging`) come from
[obra/superpowers](https://github.com/obra/superpowers) by Jesse Vincent,
MIT licensed; see `.claude/skills/SUPERPOWERS-LICENSE`. They guide how Claude
Code works on this repo and are not part of the app.
