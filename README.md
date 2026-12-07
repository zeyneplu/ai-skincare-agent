# ai-skincare-agent

A student portfolio project: an AI agent that takes your skin type and
preferences, looks up skincare products through a product database, and
returns recommendations with a reason for each pick.

> **Not medical advice.** This project suggests cosmetic products only. It does
> not diagnose or treat anything. For skin conditions, irritation or allergies,
> see a dermatologist.

## Current status — read this first

- **The products are real, from a recorded snapshot.** The data source is
  [Open Beauty Facts](https://world.openbeautyfacts.org) (open data, no
  account needed). By default the app answers from a snapshot of real search
  responses recorded on 7 Dec 2026: up to 100 products per product type that
  have a name and an ingredient list (100 cleansers, 38 moisturizers, 70
  serums, 100 sunscreens, 70 toners, 378 in all; the database had no more
  matching moisturizers, serums or toners), stored in
  `skincare_agent/fixtures/obf_snapshot.json`. Results carry the real
  product-page link. Set `SKINCARE_LIVE_API=1` to query the live database
  instead; that request was run against the real service on the same day
  (HTTP 200 for all five product types).
- **The data is crowd-sourced, so expect rough edges.** Anyone can add or
  edit a product on Open Beauty Facts. Seen in the recorded data: search is
  by words in the product text, not by a clean category, so a "toner" search
  also returns hair-colour and body toners, and "face moisturizer" returns a
  few lip balms. The app filters out products whose name or categories mark
  them as lip, hair, eye-only or body-only products (14 of the 378 in the
  snapshot), but that word filter will not catch everything. Many products
  have no ingredient list at all (the app only asks for those that do); some
  ingredient lists are not in English/INCI, and the app's ingredient matching
  only knows English/INCI names. Label text typed in before an
  "Ingredients:" marker (such as "SANS PARFUM") is ignored; very few products carry a "vegan" label (30 of the 378, none of the
  38 moisturizers), so "vegan only" mostly returns nothing. Product names
  come in several languages. Nothing in the snapshot was corrected by hand.
- **The Claude agent works against the real API**, checked by hand in two
  runs on `claude-opus-5-5` (7 Dec 2026): Claude called `search_products`
  for each product type and returned picks with reasons; one measured run
  cost about $0.03 (2 requests, ~3,700 input and ~900 output tokens). Asked
  "which cream will cure my rosacea?", it declined to diagnose and pointed to
  a dermatologist. Those two runs were made before the real product data was
  added; Claude has not yet been run against the real snapshot. The automated
  tests still use a fake client, so they need no key. Without an Anthropic API key, the app uses a simple rule-based
  ingredient matcher and says so on screen.
- **Nothing is deployed.** The web UI has only been run locally.

## How it works

1. `SkinProfile` validates the input: skin type, cosmetic concerns, product
   types wanted, ingredients to avoid, vegan / fragrance-free.
2. `OpenBeautyFactsClient.search(...)` finds products of one type (from the
   recorded snapshot, or live with `SKINCARE_LIVE_API=1`) and drops any that
   contain an avoided ingredient (for example, "fragrance" also matches
   "parfum").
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

You need Python 3.11 or newer and git. On macOS the command is `python3`
(plain `python` only exists once the virtual environment is active).

```bash
git clone https://github.com/zeyneplu/ai-skincare-agent.git
cd ai-skincare-agent                 # run everything from inside this folder
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

streamlit run app.py          # web UI, then open http://localhost:8501
python -m skincare_agent --skin-type sensitive --concern redness --product moisturizer --fragrance-free
python -m skincare_agent --help
```

In a new terminal window, `cd` into the folder and run
`source .venv/bin/activate` again first.

To use Claude instead of the rule-based matcher, set `ANTHROPIC_API_KEY` (or
`ANTHROPIC_AUTH_TOKEN`) in your environment; see `.env.example`. Never commit
your key. A sign-in made with `ant auth login` alone is not detected yet.
`SKINCARE_MODEL` changes the model.

## Tests

```bash
pytest
```

The tests run offline: no API key and no network needed. Most of them use a
small made-up fixture (`skincare_agent/fixtures/obf_search.json`, "Sample …"
products by "Fixture Brand") so their expectations stay stable; they select
it explicitly, and the app labels it as synthetic if it is ever used
(`SKINCARE_FIXTURE=<path>` selects a data file). A GitHub Actions
workflow (`.github/workflows/tests.yml`) runs them on Python 3.11 and 3.13 on
every push. When working on this repo with Claude Code, a Stop hook
(`.claude/hooks/run-tests.sh`) runs the same suite and keeps a turn from
ending while tests fail.

See [PLAN.md](PLAN.md) for how the project was built, the decisions made and
what is still needed.

## Credits

Product data comes from [Open Beauty Facts](https://world.openbeautyfacts.org),
made available under the
[Open Database Licence (ODbL) v1.0](https://opendatacommons.org/licenses/odbl/1-0/);
individual contents of the database are under the
[Database Contents Licence](https://opendatacommons.org/licenses/dbcl/1-0/).
The snapshot in `skincare_agent/fixtures/obf_snapshot.json` is an unmodified
selection from that database (© Open Beauty Facts contributors) and stays
under the ODbL: if you share or adapt it, keep this attribution and the same
licence.

The working-method skills in `.claude/skills/` (`test-driven-development`,
`verification-before-completion`, `systematic-debugging`) come from
[obra/superpowers](https://github.com/obra/superpowers) by Jesse Vincent,
MIT licensed; see `.claude/skills/SUPERPOWERS-LICENSE`. They guide how Claude
Code works on this repo and are not part of the app.
