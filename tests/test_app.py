from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from skincare_agent import agent
from skincare_agent.agent import DISCLAIMER, Recommendation, RecommendationResult
from skincare_agent.obf_client import SYNTHETIC_FIXTURE

APP = str(Path(__file__).resolve().parents[1] / "app.py")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "SKINCARE_LIVE_API"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("SKINCARE_FIXTURE", str(SYNTHETIC_FIXTURE))  # these tests expect the "Sample ..." products


def run():
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    return at


def all_text(at):
    parts = [e.value for kind in ("markdown", "info", "warning", "error", "caption", "subheader", "title")
             for e in getattr(at, kind)]
    return "\n".join(str(p) for p in parts)


def submit(at):
    at.button[0].click().run()
    assert not at.exception, at.exception
    return at


def test_first_load_shows_disclaimer_and_form_only():
    at = run()
    assert DISCLAIMER in all_text(at)
    assert at.selectbox[0].value == "dry"
    assert "Sample Barrier Cream" not in all_text(at)


def test_rule_based_on_sample_data_is_labelled_plainly():
    at = submit(run())
    warnings = " ".join(w.value for w in at.warning)
    assert "rule-based" in warnings.lower()
    assert "sample data" in warnings.lower() and "not real products" in warnings.lower()
    text = all_text(at)
    assert "Sample Barrier Cream" in text
    assert "openbeautyfacts.org/product" not in text  # fake barcodes: no misleading links
    assert DISCLAIMER in text


def test_claude_results_on_live_data_have_no_such_labels(monkeypatch):
    seen = []

    def fake_recommend(profile):
        seen.append(profile)
        return RecommendationResult(
            (Recommendation("moisturizer", "123", "Real Cream", "Real Brand",
                            "https://world.openbeautyfacts.org/product/123", ("Has ceramides.",)),),
            "Claude summary.", "claude", "Open Beauty Facts (live)",
        )

    monkeypatch.setattr(agent, "recommend", fake_recommend)
    at = run()
    at.multiselect[0].set_value(["redness"])
    at.text_input[0].set_value("Fragrance, alcohol , ")
    at.checkbox[1].check()  # vegan
    submit(at)
    assert [w.value for w in at.warning] == []
    text = all_text(at)
    assert "Real Cream" in text and "Claude summary." in text
    assert "https://world.openbeautyfacts.org/product/123" in text
    p = seen[0]
    assert p.concerns == ("redness",) and p.avoid_ingredients == ("fragrance", "alcohol") and p.vegan


def test_warnings_from_the_agent_are_shown(monkeypatch):
    monkeypatch.setattr(agent, "recommend", lambda profile: RecommendationResult(
        (), "Nothing fit.", "claude", "Open Beauty Facts (live)", ("No toner matched your filters.",)))
    at = submit(run())
    assert any("No toner matched" in w.value for w in at.warning)


def test_invalid_input_shows_an_error_not_a_crash():
    at = run()
    at.multiselect[1].set_value([])  # no product types
    submit(at)
    assert at.error and "at least one product type" in at.error[0].value


def test_snapshot_data_shows_real_links_and_no_sample_banner(monkeypatch):
    monkeypatch.delenv("SKINCARE_FIXTURE")
    at = submit(run())
    warnings = " ".join(w.value for w in at.warning).lower()
    assert "rule-based" in warnings
    assert "sample data" not in warnings and "made-up" not in warnings
    text = all_text(at)
    assert "https://world.openbeautyfacts.org/product/" in text
    assert "Open Beauty Facts snapshot (recorded " in text
