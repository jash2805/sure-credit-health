"""The three headline numbers from the deck, asserted against the engine.

647 -> 717, 517 -> 752, 670 -> 795. If the model changes, these fail first.
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import engine  # noqa: E402

HEADLINE = {
    "thin_file": (647, 717),        # Nisha Kapoor, SF-1043
    "over_leveraged": (517, 752),   # Aarav Shetty, SF-1041
    "card_heavy": (670, 795),       # Rahul Mehta, SF-1047
}


def test_demo_profiles_match_the_deck():
    profiles = engine.demo_profiles()
    for key, (today, in90) in HEADLINE.items():
        result = engine.compute(profiles[key])
        assert result["score"] == today, key
        assert result["plan"]["in90"] == in90, key


def test_portfolio_customers_match_the_deck():
    data = engine.load_portfolio(str(ROOT / "portfolio.json"))
    by_id = {c["id"]: c for c in data["customers"]}
    expected = {"SF-1043": (647, 717), "SF-1041": (517, 752), "SF-1047": (670, 795)}
    for cid, (today, in90) in expected.items():
        result = engine.compute(by_id[cid]["profile"])
        assert result["score"] == today, cid
        assert result["plan"]["in90"] == in90, cid


def test_bands_and_ranges_are_consistent():
    data = json.loads((ROOT / "portfolio.json").read_text())
    for c in data["customers"]:
        result = engine.compute(engine.with_emi(c["profile"]))
        assert result["band"][0] <= result["score"] <= result["band"][1]
        assert result["drag_total"] == sum(f["points_lost"] for f in result["factors"])
        assert result["plan"]["in90"] >= result["score"]
