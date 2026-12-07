"""Step 7: failure handling and honest links."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from skincare_agent import agent
from skincare_agent.agent import Recommendation, RecommendationResult, recommend
from skincare_agent.cli import main
from skincare_agent.obf_client import OpenBeautyFactsClient, ProductAPIError, SYNTHETIC_FIXTURE
from skincare_agent.profile import PRODUCT_TYPES, SkinProfile

APP = str(Path(__file__).resolve().parents[1] / "app.py")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "SKINCARE_LIVE_API", "SKINCARE_MODEL"):
        monkeypatch.delenv(var, raising=False)


def live_result(url):
    return RecommendationResult(
        (Recommendation("serum", "1", "Real Serum", "Brand", url, ("Reason.",)),),
        "Summary.", "claude", "Open Beauty Facts (live)",
    )


def test_sample_products_have_no_link():
    client = OpenBeautyFactsClient(live=False, fixture_path=SYNTHETIC_FIXTURE)
    for kind in PRODUCT_TYPES:
        assert all(p.url == "" for p in client.search(kind)), kind


def test_cli_prints_no_empty_link_line(capsys):
    main(["--skin-type", "dry"], recommend_fn=lambda profile: live_result(""))
    assert "  " not in capsys.readouterr().out.splitlines()


def test_rule_based_survives_product_api_failure():
    class Down:
        live = True

        def search(self, *a, **k):
            raise ProductAPIError("Product API request failed: timed out")

    result = recommend(SkinProfile("dry", product_types=["serum", "toner"]), product_client=Down())
    assert result.recommendations == ()
    assert sum("timed out" in w for w in result.warnings) == 2


def test_anthropic_client_gets_a_bounded_timeout(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    made = []

    def factory(**kwargs):
        made.append(kwargs)
        raise agent.AgentError("stop here")  # no network: we only check construction

    monkeypatch.setattr(agent.anthropic, "Anthropic", factory)
    result = recommend(SkinProfile("dry", product_types=["moisturizer"]), product_client=OpenBeautyFactsClient(live=False, fixture_path=SYNTHETIC_FIXTURE))
    assert made and 0 < made[0]["timeout"] <= 120
    assert result.mode == "rule-based"  # construction failure falls back too


def run_app():
    at = AppTest.from_file(APP, default_timeout=30)
    at.run()
    at.button[0].click().run()
    assert not at.exception, at.exception
    return at


def test_ui_shows_an_error_instead_of_a_traceback(monkeypatch):
    def broken(profile):
        raise RuntimeError("boom")

    monkeypatch.setattr(agent, "recommend", broken)
    at = run_app()
    assert at.error and "something went wrong" in at.error[0].value.lower()


def test_ui_hides_empty_links(monkeypatch):
    monkeypatch.setattr(agent, "recommend", lambda profile: live_result(""))
    at = run_app()
    assert not any("Product page" in m.value for m in at.markdown)


def test_ui_shows_real_links(monkeypatch):
    monkeypatch.setattr(agent, "recommend", lambda profile: live_result("https://world.openbeautyfacts.org/product/1"))
    at = run_app()
    assert any("https://world.openbeautyfacts.org/product/1" in m.value for m in at.markdown)
