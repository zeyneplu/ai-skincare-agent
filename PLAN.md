# PLAN

Goal: an AI agent that takes a user's skin type and preferences, looks up real
skincare products through a product API (as a Claude tool), and returns
personalised recommendations with reasons, behind a small Streamlit UI.
It gives product suggestions only, never medical advice.

## Steps

Each step is a small increment that runs and is tested on its own.

- [x] 1. Scaffold: Python package, dependencies, `.gitignore`, `.env.example`,
      and a validated `SkinProfile` input model with unit tests.
- [x] 2. Product data: `Product` model and an Open Beauty Facts client
      (search by category, normalise the response), with an offline fixture
      mode. Tests run against the fixture, no network needed.
- [x] 2a. Test gate (added at the coordinator's request): a Claude Code Stop
      hook (`.claude/settings.json` -> `.claude/hooks/run-tests.sh`) runs
      `pytest` and blocks the end of a turn (exit 2) while tests fail.
- [x] 2b. Working-method skills: three Superpowers skills vendored under
      `.claude/skills/` (pushed by the coordinating session, commit 5e0bc37);
      credited in the README. Used from step 3 on.
- [x] 3. Tool layer: the `search_products` tool schema and an executor that
      maps tool input to the client and returns compact JSON. Tests.
- [x] 4. Agent: Anthropic SDK tool-use loop that turns a `SkinProfile` into
      recommendations with reasons. Injectable client so tests use a fake;
      a clearly-labelled rule-based fallback when `ANTHROPIC_API_KEY` is unset.
- [x] 5. CLI: `python -m skincare_agent` runs one profile end to end and
      prints the recommendations and the no-medical-advice note.
- [x] 6. Streamlit UI: form for the profile, results list with reasons,
      visible disclaimer. Tested with Streamlit's `AppTest`.
- [x] 7. Hardening: product-API failures and timeouts give warnings, not
      crashes; the Anthropic client has a 60 s request timeout; the UI shows
      an error message instead of a traceback; sample products carry no link;
      GitHub Actions runs the tests on Python 3.11 and 3.13; final README pass.
- [x] 8. Real product data: the live Open Beauty Facts request was run
      against the real service and fixed (search terms per product type, only
      products with an ingredient list); the offline default is now a recorded
      snapshot of real products with real links; the synthetic fixture is used
      by tests only; data-source labels say which of the three is in use;
      ODbL attribution in the README.
- [x] 9. Data quality on real data: relevance filter for off-type products
      and ingredient-list cleanup (label text before "Ingredients:"); README
      setup instructions fixed (clone step, `python3`).
- [x] 10. Ranking model: products x ingredients matrix (position and rarity
      weights), SVD latent space, profile as a query vector, diversity-aware
      selection; wired into the `search_products` tool and the no-Claude
      fallback; evaluation script; more robust ingredient-list parsing.

## Decisions

- **Stack**: Python 3.11+, Anthropic SDK (tool use), Streamlit, pytest —
  as suggested; no reason found to change it.
- **Product data source**: Open Beauty Facts (`world.openbeautyfacts.org`),
  an open database with a public read API that needs no account or key.
  Alternatives considered: `skincare-api.herokuapp.com` and
  `makeup-api.herokuapp.com` (free-tier Heroku hobby apps; unreliable/likely
  gone, and the second is makeup rather than skincare).
- **Network was blocked in the original build environment** (checked
  2026-12-03: the egress proxy returned 403). Steps 2 to 7 were therefore
  built on a hand-written, synthetic fixture. Step 8 was done from an
  environment that can reach the API; see "Real data (step 8)" below.
- **Offline by default**: the client uses a bundled data file unless
  `SKINCARE_LIVE_API=1` is set, so tests and demos never depend on the
  network. Since step 8 that file is the real snapshot.
- **No medical advice**: the profile accepts cosmetic "concerns" (e.g.
  dryness, oiliness) only; the system prompt, CLI and UI will all carry a
  short note that this is not medical advice and to see a dermatologist for
  skin conditions.
- **Dependencies are added in the step that first uses them**, so
  `requirements.txt` never lists something the code does not import.

- **Live endpoint (step 2, verified in step 8)**: full-text search via
  `/cgi/search.pl` rather than the v2 category search. HTTP uses stdlib
  `urllib` (no extra dependency) behind an injectable function so tests can
  mock it.
- **Constraint filtering happens in the client**: "fragrance" also matches
  parfum/perfume/aroma; when the user avoids any ingredient, products with no
  ingredient list are dropped, since they cannot be vouched for.
- **Synthetic fixture products are obviously fake** ("Sample ...", "Fixture
  Brand", sequential barcodes) so nobody mistakes them for real product data.

- **Test gate details**: the script exits 0 immediately when the hook input
  has `stop_hook_active: true`, so a failure it cannot fix does not loop; the
  suite is capped at 100 s (hook timeout 120 s). Shape checked against
  code.claude.com/docs/en/hooks. It only affects Claude Code sessions in this
  repo, not the app.

- **Superpowers skills**: `test-driven-development`,
  `verification-before-completion` and `systematic-debugging` from
  obra/superpowers (MIT) are method only. Where they conflict with the working
  rules (one step per turn, `build` only, no pull request, no questions to the
  owner), the working rules win. The build session could not reach the
  upstream repo, so the copy was not compared against upstream; it was scanned
  on arrival (markdown plus one bisect helper script, nothing unexpected).

- **Tool executor never raises** on bad model input or API failure: it
  returns `(content, is_error=True)` with a JSON error so the agent loop can
  pass it back as an error `tool_result`. Results are capped at 10 products and
  20 ingredients each to keep tokens low, and carry a `data_source` field that
  tells the model when the data is the synthetic sample.

- **Agent loop (step 4)**: a manual tool-use loop on the Messages API
  (`client.beta.messages.create`), not Managed Agents or the SDK's beta tool
  runner. Reason: the brief asks for the Anthropic SDK with tool use, the loop
  is short (one tool, max 8 turns), and an injectable client keeps every test
  offline. The final answer is JSON via `output_config.format`; product name,
  brand and URL are filled in from the tool results, and any product code
  the tool never returned is dropped with a warning.
- **Model**: `claude-opus-5-5` by default (effort `medium`), overridable with
  `SKINCARE_MODEL`. Server-side refusal fallbacks (`fallbacks="default"`) are
  on for models that support them. No forced `tool_choice` (this model
  rejects it); the system prompt tells Claude to use the tool.
- **When Claude is used**: only if `ANTHROPIC_API_KEY` or
  `ANTHROPIC_AUTH_TOKEN` is set (or a client is passed in). Otherwise, and
  whenever a Claude run fails (refusal, cut-off answer, unreadable JSON, API
  error, no answer in 8 turns), the app uses a clearly labelled rule-based
  ingredient matcher and says why in `warnings`. A credential from
  `ant auth login` alone is not detected yet.

- **CLI (step 5)**: stdlib `argparse`, no extra dependency. Repeatable
  flags (`--concern`, `--product`, `--avoid`); `--json` for machine output.
  Invalid input exits 2 with the error on stderr. The disclaimer is always
  the last thing printed.

- **UI (step 6)**: `app.py` at the repo root (`streamlit run app.py`). It
  calls `agent.recommend` through the module so tests can swap it. Two
  plain warning banners: one when results are rule-based, one when the data
  is the synthetic sample (now only if that file is selected on purpose).
  Product links are hidden for sample data, since they would point at fake
  barcodes; snapshot and live results show their real link. The disclaimer is shown above the form
  and again under the results. Tested with Streamlit's `AppTest`, and the
  real server was driven once in headless Chromium.

- **Hardening (step 7)**: the Anthropic client is built with
  `timeout=60` s and `max_retries=2` (SDK default is 10 minutes, too long for
  a web page); building it is inside the fallback guard too. The rule-based
  path catches product-API errors per product type. The UI catches any
  unexpected exception and shows a short message. CI runs on Python 3.11
  (oldest supported, also checked locally in a clean venv) and 3.13 with
  read-only permissions and no secrets.

- **Real Claude run (7 Dec 2026)**: the owner supplied an API key with a $2
  limit. Two real runs on `claude-opus-5-5` worked without code changes
  (about $0.07 spent in total). Measured for one run with three product
  types: 2 requests, 3,714 input + 921 output tokens, $0.033. The key was
  used from the environment only and is not stored in the repo.

- **Real data (step 8, 7 Dec 2026)**, all checked against
  `world.openbeautyfacts.org` with about one request per 1.2 s; every request
  returned HTTP 200, none was rate-limited:
  - The step-2 request (`/cgi/search.pl?search_terms=<type>&search_simple=1&
    action=process&json=1&page_size=50&fields=...`) worked as written. Of 50
    products per type, 45 to 49 had a name but only 20 (toner) to 33
    (moisturizer) also had an ingredient list.
  - Category search was tried and rejected: `/api/v2/search?categories_tags_en=`
    gave 2 products for `face-serums`, 2 for `facial-cleansers`, 0 for
    `toners`, 34 for `moisturizers` (mostly uncategorised body products);
    only `sunscreen` is well filled (641). `tagtype_0=categories` on the cgi
    endpoint gave the same 2 serums. Contributors mostly leave the category
    empty or write free text in their own language.
  - Chosen request: the same cgi full-text search plus
    `tagtype_0=states&tag_contains_0=contains&tag_0=ingredients-completed`,
    so every result has an ingredient list, with these search terms:
    cleanser → `cleanser`, moisturizer → `face moisturizer` (plain
    `moisturizer` brought body lotions, foot cream, shampoo and tinted
    make-up), serum → `face serum` (plain `serum` brought hair serums, saline
    solution and a tooth-whitening product), sunscreen → `sunscreen`, toner →
    `toner` (`face toner` and `facial toner` returned only 8 or 9 usable
    products, so the wider term was kept despite some hair toners).
    Results with name + ingredients out of those returned: cleanser 50/50,
    moisturizer 38/38, serum 50/50, sunscreen 48/50, toner 50/50.
  - Snapshot: `fixtures/obf_snapshot.json` holds, per type, up to 100
    products with a name and ingredients, in the order the search returned
    them, without repeated barcodes, trimmed to the seven fields the client
    reads, plus the recording date and every request URL used. Selected and
    trimmed only; no value was changed. First recorded with 30 per type;
    re-recorded later the same day with more pages (`page=2`, `page=3` on the
    same request, at most 4 pages) because a pool of 30 gave the same few
    recommendations every time. Result: cleanser 100 (2 pages, 298 matches
    in the database), moisturizer 38 (1 page, all 38 matches), serum 70
    (2 pages, all 70), sunscreen 100 (3 pages, 279 matches), toner 70
    (2 pages, all 70); 378 products, about 350 KB. All 10 requests returned
    HTTP 200. Live mode still fetches page 1 only. A file
    with a `recorded` date counts as real data; one without (the synthetic
    fixture) is labelled synthetic and gets no links.
  - Tests keep the synthetic fixture, chosen explicitly with the client's
    `fixture_path` argument, or the `SKINCARE_FIXTURE` environment variable
    for the two tests that start the app or the CLI as a whole. That variable
    was added for this purpose (default chosen without asking the owner).
  - Sorting by popularity was not tried: the default order already put
    widely sold products first.

- **Ranking model (step 10)**: the owner reported that recommendations were
  always the same products. Cause, measured: the tool returned the first 10
  products in database order regardless of profile, and the fallback picked
  2 distinct cleansers across 40 profiles. Fix: a content-based model in
  `ranking.py` (see README "How it works"). Collaborative filtering was not
  an option: there is no user rating data. Settings chosen from
  `scripts/evaluate_ranking.py` on the enlarged snapshot (378 products):
  diversity 0.5 (largest brand share of a top 10: 26% -> 11%, fit unchanged);
  latent weight 0.3 (held-out recovery 0.65 vs 0.50 chance; small effect on
  variety/fit); latent dimensions capped at half the pool (on the first, small
  snapshot recovery fell to chance at full rank); specificity 1.0, i.e.
  subtract each product's mean score over all 40 reference profiles. That
  last one was added after the larger pool showed one 40-ingredient
  "everything" serum winning 34 of 40 profiles: distinct top picks per type
  5.6 -> 9.4 for fit 94% -> 91%; at 1.5 fit falls to 74%, so 1.0 it is.
  Spaces are cached per product pool and the selection step is vectorised. `numpy` is
  the only new dependency. Parsing fixes found along the way: lists separated
  by " - ", bullets, pipes or full stops; entries over 60 characters are
  treated as label text (they can exclude a product, never earn a match).
  A code review of the change found ten issues; all are fixed with tests
  (`tests/test_review_fixes.py`). One of them (fallback inspecting only the
  top 5) could not be reproduced and was fixed as a precaution.

## Known issues

- Fixed in step 7: sample products used to carry openbeautyfacts.org links
  built from fake barcodes. The client now blanks the link for sample data,
  so the CLI, JSON output, tool results and UI show none.
- Real-data limits seen in step 8 (the data is crowd-sourced):
  - Search is by words, not by a reliable category. The first 30 results per type
    already showed it: the toners include a hair-colour toner and a body
    toner, the moisturizers three lip products and a body-and-face lotion,
    the cleansers a castile body soap and eye make-up remover pads. Since step 9 a word filter on
    name and categories drops lip, hair, eye-only and body-only products
    (14 of the 378 snapshot products: 3 cleansers, 3 moisturizers, 1 serum,
    2 sunscreens, 5 toners; the 9 among the first 150 were inspected and none
    was dropped wrongly, the later 5 were not inspected); it cannot catch
    every case. The same product can also appear under several barcodes.
  - Ingredient matching only knows English/INCI names. Some lists are in
    another language, so a match can be missed. Since step 9, label text
    before an "Ingredients:" marker (for example "SANS PARFUM NON COMEDOGENE
    ... INGREDIENTS: AQUA") is ignored unless it looks like a list itself
    (active ingredients); a "free from" claim placed elsewhere in the field
    could still be read as an ingredient.
  - The ingredient splitter cuts at every comma, so "1,2-Hexanediol" becomes
    two pieces. Harmless for the current keyword matching.
  - Few products carry the `en:vegan` label (9 of 100 cleansers, 0 of 38
    moisturizers, 5 of 70 serums, 10 of 100 sunscreens, 6 of 70 toners), so "vegan only" often finds
    nothing even where vegan products exist.
  - The snapshot is a fixed copy from 7 Dec 2026; products change on the
    site. Live mode asks for one page of 50 results and does not page, so it
    sees fewer products than the snapshot. Moisturizers remain the smallest
    pool: the verified search term only matches 38 products with ingredients.
  - The rule-based matcher picks the product with the most keyword hits, so
    it leans towards products with long ingredient lists (CeraVe for dry
    skin in all three default types).
- Not checked: a Claude run on the real data (no API key was used in step 8),
  and the Streamlit page in a real browser with real data (covered by
  `AppTest` only).

- Ranking limits: the model's ingredient-to-concern table is hand-written;
  substring stems can still credit look-alike ingredients (only the urea
  preservatives are excluded); moisturizers have only 35 usable products, so
  variety there stays low (6 distinct top picks across 40 profiles); there
  are no negative signals yet (e.g. demoting strong acids for sensitive skin); nothing measures whether real users like the
  picks.

## Needs from owner

- `ANTHROPIC_API_KEY`: supplied once for verification (done, see Decisions).
  Anyone running the app with Claude needs their own key in the environment.
- Nothing further for the product data: the live path was verified and the
  real snapshot recorded in step 8.
