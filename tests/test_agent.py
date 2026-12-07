import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from skincare_agent.agent import DEFAULT_MODEL, DISCLAIMER, recommend
from skincare_agent.obf_client import OpenBeautyFactsClient, SYNTHETIC_FIXTURE
from skincare_agent.profile import SkinProfile
from skincare_agent.tools import TOOLS

BARRIER_CREAM = "0000000000004"  # fixture code for "Sample Barrier Cream"


@pytest.fixture(autouse=True)
def no_keys(monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "SKINCARE_MODEL", "SKINCARE_LIVE_API"):
        monkeypatch.delenv(var, raising=False)


def products():
    return OpenBeautyFactsClient(live=False, fixture_path=SYNTHETIC_FIXTURE)


def tool_use(id, product_type, **extra):
    return SimpleNamespace(type="tool_use", id=id, name="search_products", input={"product_type": product_type, **extra})


def text(obj):
    return SimpleNamespace(type="text", text=json.dumps(obj))


def response(stop_reason, *content):
    return SimpleNamespace(stop_reason=stop_reason, content=list(content))


class FakeClaude:
    """Stands in for anthropic.Anthropic: replays scripted responses, records requests."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        # snapshot the messages list: the agent keeps appending to the same list
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        nxt = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


# --- rule-based fallback (no credentials) ---

def test_without_credentials_uses_rule_based_fallback():
    result = recommend(SkinProfile("dry"), product_client=products())
    assert result.mode == "rule-based"
    assert result.disclaimer == DISCLAIMER and "not medical advice" in DISCLAIMER.lower()
    assert [r.product_type for r in result.recommendations] == ["cleanser", "moisturizer", "sunscreen"]
    assert "synthetic" in result.data_source.lower()


def test_rule_based_matches_ingredients_to_skin_type():
    result = recommend(SkinProfile("dry", product_types=["moisturizer"]), product_client=products())
    rec = result.recommendations[0]
    assert rec.name == "Sample Barrier Cream"
    assert any("ceramide" in reason for reason in rec.reasons)


def test_rule_based_respects_avoid_list_and_warns_when_nothing_fits():
    profile = SkinProfile("sensitive", product_types=["sunscreen", "toner"], avoid_ingredients=["glycerin", "parfum"])
    result = recommend(profile, product_client=products())
    assert [r.product_type for r in result.recommendations] == []
    assert any("sunscreen" in w for w in result.warnings)


# --- Claude tool-use loop (fake client) ---

def happy_fake():
    return FakeClaude(
        response("tool_use", tool_use("tu_1", "moisturizer", avoid_ingredients=["fragrance"])),
        response(
            "end_turn",
            text({"summary": "One gentle option.", "recommendations": [
                {"product_type": "moisturizer", "code": BARRIER_CREAM, "reasons": ["Has ceramides for dry skin."]}
            ]}),
        ),
    )


def test_claude_loop_runs_tool_and_returns_recommendations():
    fake = happy_fake()
    result = recommend(SkinProfile("dry", product_types=["moisturizer"]), product_client=products(), anthropic_client=fake)
    assert result.mode == "claude"
    assert result.summary == "One gentle option."
    rec = result.recommendations[0]
    assert (rec.code, rec.name, rec.reasons) == (BARRIER_CREAM, "Sample Barrier Cream", ("Has ceramides for dry skin.",))
    assert rec.url == ""  # filled from tool data (sample products have no link), not from the model
    tool_results = fake.requests[1]["messages"][-1]["content"]
    assert tool_results[0]["type"] == "tool_result" and tool_results[0]["tool_use_id"] == "tu_1"
    assert tool_results[0]["is_error"] is False
    assert "Sample Barrier Cream" in tool_results[0]["content"]


def test_claude_request_shape():
    fake = happy_fake()
    recommend(SkinProfile("dry", product_types=["moisturizer"]), product_client=products(), anthropic_client=fake)
    req = fake.requests[0]
    assert req["model"] == DEFAULT_MODEL == "claude-opus-5-5"
    assert req["tools"] == TOOLS
    assert "tool_choice" not in req  # forced tool use is rejected by this model
    assert "thinking" not in req
    assert req["output_config"]["format"]["type"] == "json_schema"
    assert req["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in req["betas"]
    assert "medical advice" in req["system"].lower()
    assert "Skin type: dry" in req["messages"][0]["content"]


def test_assistant_content_is_passed_back_unchanged():
    fake = happy_fake()
    recommend(SkinProfile("dry", product_types=["moisturizer"]), product_client=products(), anthropic_client=fake)
    assistant_turn = fake.requests[1]["messages"][1]
    assert assistant_turn["role"] == "assistant"
    assert assistant_turn["content"][0].id == "tu_1"


def test_model_can_be_overridden_by_env(monkeypatch):
    monkeypatch.setenv("SKINCARE_MODEL", "claude-sonnet-5-5")
    fake = happy_fake()
    recommend(SkinProfile("dry", product_types=["moisturizer"]), product_client=products(), anthropic_client=fake)
    assert fake.requests[0]["model"] == "claude-sonnet-5-5"


def test_products_not_returned_by_the_tool_are_dropped():
    fake = FakeClaude(
        response("tool_use", tool_use("tu_1", "moisturizer")),
        response("end_turn", text({"summary": "s", "recommendations": [
            {"product_type": "moisturizer", "code": BARRIER_CREAM, "reasons": ["ok"]},
            {"product_type": "moisturizer", "code": "9999999999999", "reasons": ["made up"]},
        ]})),
    )
    result = recommend(SkinProfile("dry", product_types=["moisturizer"]), product_client=products(), anthropic_client=fake)
    assert [r.code for r in result.recommendations] == [BARRIER_CREAM]
    assert any("9999999999999" in w for w in result.warnings)


@pytest.mark.parametrize(
    "failure",
    [
        response("refusal"),
        response("max_tokens", text({"partial": True})),
        response("tool_use", tool_use("tu_x", "serum")),  # never finishes: loop limit
        response("end_turn", SimpleNamespace(type="text", text="not json")),
        anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")),
    ],
    ids=["refusal", "max_tokens", "loop_limit", "bad_json", "api_error"],
)
def test_claude_failures_fall_back_to_rules_with_a_warning(failure):
    fake = FakeClaude(failure)
    result = recommend(SkinProfile("dry", product_types=["moisturizer"]), product_client=products(), anthropic_client=fake)
    assert result.mode == "rule-based"
    assert result.recommendations[0].name == "Sample Barrier Cream"
    assert any("claude" in w.lower() for w in result.warnings)


def test_fallbacks_only_sent_for_models_that_support_them(monkeypatch):
    monkeypatch.setenv("SKINCARE_MODEL", "claude-haiku-5-5")
    fake = happy_fake()
    recommend(SkinProfile("dry", product_types=["moisturizer"]), product_client=products(), anthropic_client=fake)
    assert "fallbacks" not in fake.requests[0] and "betas" not in fake.requests[0]
