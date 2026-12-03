# ai-skincare-agent

A portfolio project, **in progress**: an AI agent that will take your skin type
and preferences, look up real skincare products through a product API, and
return personalised recommendations with reasons.

> **Not medical advice.** This project suggests cosmetic products only. It does
> not diagnose or treat anything. For skin conditions, see a dermatologist.

## What works right now

- `SkinProfile`: a validated model of the user's input (skin type, cosmetic
  concerns, product types wanted, ingredients to avoid, vegan /
  fragrance-free preferences).
- `OpenBeautyFactsClient.search(...)`: product lookup by type, filtered by
  ingredients to avoid and vegan preference, returning normalised `Product`
  objects.

**The product data is currently a synthetic sample, not real products.** The
data source is [Open Beauty Facts](https://world.openbeautyfacts.org) (open
data, no account needed), but its API was unreachable from the environment
this was built in. So the client defaults to a small hand-written fixture in
the API's response shape, and the live path (`SKINCARE_LIVE_API=1`) has only
been tested against a mocked HTTP layer, never the real API.

- `search_products`: the tool definition (Anthropic tool-use format) and
  `execute_tool(...)`, which runs a tool call against the client and returns
  compact JSON, or a JSON error for bad input or API failures.

- `recommend(profile)`: the agent. With Anthropic credentials it runs a
  Claude tool-use loop (Claude calls `search_products`, then returns
  recommendations with reasons). Without credentials, or if the Claude run
  fails, it uses a simple rule-based ingredient matcher and says so. Every
  result carries the not-medical-advice note.

**The Claude path has only been tested against a fake client.** No real
Claude API call has been made yet (no API key in the build environment).

- A command line: `python -m skincare_agent --skin-type dry --product moisturizer`
  (see `--help`; `--json` for JSON output).

- A small web UI: `streamlit run app.py`. It says plainly when results are
  rule-based and when the products are the made-up sample.

While the data is the synthetic sample, the product links printed by the
command line do not lead to real products (the web UI hides them). Nothing is
deployed; the UI has only been run locally. See [PLAN.md](PLAN.md) for the remaining
steps and the decisions made so far.

## Run the tests

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest
```

To use Claude instead of the rule-based fallback, set `ANTHROPIC_API_KEY` (or
`ANTHROPIC_AUTH_TOKEN`) in your environment; see `.env.example`. Never commit
your key. A sign-in made with `ant auth login` alone is not detected yet.

When working on this repo with Claude Code, a Stop hook
(`.claude/hooks/run-tests.sh`) runs the same suite and keeps a turn from
ending while tests fail.

## Try it

```bash
python -c "from skincare_agent import SkinProfile; print(SkinProfile('oily', concerns=['oiliness'], fragrance_free=True).describe())"
```

```bash
streamlit run app.py          # then open http://localhost:8501
```

```bash
python -m skincare_agent --skin-type sensitive --concern redness --product moisturizer --fragrance-free
python -m skincare_agent --help
```

```bash
python -c "from skincare_agent import SkinProfile; from skincare_agent.agent import recommend; r = recommend(SkinProfile('dry', product_types=['moisturizer'])); print(r.mode, [(x.name, x.reasons) for x in r.recommendations])"
python -c "from skincare_agent.obf_client import OpenBeautyFactsClient as C; [print(p.name) for p in C().search('moisturizer', avoid_ingredients=['fragrance'])]"
```

## Credits

The working-method skills in `.claude/skills/` (`test-driven-development`,
`verification-before-completion`, `systematic-debugging`) come from
[obra/superpowers](https://github.com/obra/superpowers) by Jesse Vincent,
MIT licensed; see `.claude/skills/SUPERPOWERS-LICENSE`. They guide how Claude
Code works on this repo and are not part of the app.
