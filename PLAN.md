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

## Decisions

- **Stack**: Python 3.11+, Anthropic SDK (tool use), Streamlit, pytest —
  as suggested; no reason found to change it.
- **Product data source**: Open Beauty Facts (`world.openbeautyfacts.org`),
  an open database with a public read API that needs no account or key.
  Alternatives considered: `skincare-api.herokuapp.com` and
  `makeup-api.herokuapp.com` (free-tier Heroku hobby apps; unreliable/likely
  gone, and the second is makeup rather than skincare).
- **Network is blocked in the build environment** (checked 2026-12-03: the
  egress proxy returned 403 for all three hosts above). So no real response
  could be recorded. Step 2 will therefore ship a **hand-written fixture in
  the documented Open Beauty Facts response shape**, labelled as synthetic,
  and the client's live path will be unit-tested with a mocked HTTP layer
  only. It has not been exercised against the real API. See "Needs from owner".
- **Offline by default**: the client uses the fixture unless
  `SKINCARE_LIVE_API=1` is set, so tests and demos never depend on the network.
- **No medical advice**: the profile accepts cosmetic "concerns" (e.g.
  dryness, oiliness) only; the system prompt, CLI and UI will all carry a
  short note that this is not medical advice and to see a dermatologist for
  skin conditions.
- **Dependencies are added in the step that first uses them**, so
  `requirements.txt` never lists something the code does not import.

- **Live endpoint (step 2)**: full-text search via
  `/cgi/search.pl?search_terms=<type>&json=1` rather than the v2 category
  search, because it does not depend on guessing the exact category taxonomy
  tags. Written from memory of the public docs; **unverified** until someone
  runs it with network access. HTTP uses stdlib `urllib` (no extra dependency)
  behind an injectable function so tests can mock it.
- **Constraint filtering happens in the client**: "fragrance" also matches
  parfum/perfume/aroma; when the user avoids any ingredient, products with no
  ingredient list are dropped, since they cannot be vouched for.
- **Fixture products are obviously fake** ("Sample ...", "Fixture Brand",
  sequential barcodes) so nobody mistakes them for real product data.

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
  is the synthetic sample. Product links are hidden for sample data, since
  they would point at fake barcodes. The disclaimer is shown above the form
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

## Known issues

- Fixed in step 7: sample products used to carry openbeautyfacts.org links
  built from fake barcodes. The client now blanks the link for sample data,
  so the CLI, JSON output, tool results and UI show none.
- Not yet verified against a real service: the live Open Beauty Facts
  request (see "Needs from owner").

## Needs from owner

- `ANTHROPIC_API_KEY`: supplied once for verification (done, see Decisions).
  Anyone running the app with Claude needs their own key in the environment.
- A run on a machine with open network access (or allowing
  `world.openbeautyfacts.org` in this environment) to verify the live
  Open Beauty Facts path and replace the synthetic fixture with a truly
  recorded response.
