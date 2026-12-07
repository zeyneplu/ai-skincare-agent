import json
import os
import subprocess
import sys
from pathlib import Path

from skincare_agent.agent import DISCLAIMER, Recommendation, RecommendationResult
from skincare_agent.cli import main
from skincare_agent.obf_client import SYNTHETIC_FIXTURE

ROOT = Path(__file__).resolve().parents[1]


def canned(profile_box):
    def fake_recommend(profile):
        profile_box.append(profile)
        return RecommendationResult(
            recommendations=(
                Recommendation("serum", "42", "Test Serum", "Brand X", "https://example.org/42", ("Has niacinamide.",)),
            ),
            summary="One pick.",
            mode="claude",
            data_source="Synthetic sample data (not real products)",
            warnings=("Dropped product '9'.",),
        )
    return fake_recommend


def test_arguments_become_a_profile(capsys):
    box = []
    code = main(
        ["--skin-type", "Oily", "--concern", "oiliness", "--product", "serum", "--product", "toner",
         "--avoid", "alcohol", "--fragrance-free", "--vegan", "--notes", "budget"],
        recommend_fn=canned(box),
    )
    assert code == 0
    p = box[0]
    assert (p.skin_type, p.concerns, p.product_types) == ("oily", ("oiliness",), ("serum", "toner"))
    assert p.avoid_ingredients == ("alcohol", "fragrance") and p.vegan and p.notes == "budget"


def test_default_product_types_come_from_the_profile(capsys):
    box = []
    main(["--skin-type", "dry"], recommend_fn=canned(box))
    assert box[0].product_types == ("cleanser", "moisturizer", "sunscreen")


def test_text_output_shows_recommendations_warnings_and_disclaimer(capsys):
    main(["--skin-type", "dry"], recommend_fn=canned([]))
    out = capsys.readouterr().out
    for expected in ("Test Serum", "Brand X", "https://example.org/42", "Has niacinamide.", "One pick.",
                     "Dropped product '9'.", "claude", "Synthetic sample data", DISCLAIMER):
        assert expected in out, expected
    assert out.rstrip().endswith(DISCLAIMER)


def test_json_output(capsys):
    main(["--skin-type", "dry", "--json"], recommend_fn=canned([]))
    data = json.loads(capsys.readouterr().out)
    assert data["recommendations"][0]["name"] == "Test Serum"
    assert data["disclaimer"] == DISCLAIMER and data["mode"] == "claude"


def test_invalid_profile_exits_2_with_message(capsys):
    code = main(["--skin-type", "dry", "--concern", "eczema"], recommend_fn=canned([]))
    captured = capsys.readouterr()
    assert code == 2
    assert "eczema" in captured.err and captured.out == ""


def test_python_dash_m_end_to_end_offline():
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "SKINCARE_LIVE_API")}
    env["SKINCARE_FIXTURE"] = str(SYNTHETIC_FIXTURE)
    proc = subprocess.run(
        [sys.executable, "-m", "skincare_agent", "--skin-type", "dry", "--product", "moisturizer"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Sample Barrier Cream" in proc.stdout
    assert "rule-based" in proc.stdout
    assert DISCLAIMER in proc.stdout
