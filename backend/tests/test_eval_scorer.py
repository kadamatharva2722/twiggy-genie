from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from pymongo.asynchronous.database import AsyncDatabase

# Load eval/run_eval.py cleanly as a module without changing package layout.
_EVAL_PATH = Path(__file__).resolve().parents[2] / "eval" / "run_eval.py"
_SPEC = importlib.util.spec_from_file_location("run_eval", _EVAL_PATH)
assert _SPEC is not None and _SPEC.loader is not None
run_eval = importlib.util.module_from_spec(_SPEC)
sys.modules["run_eval"] = run_eval
_SPEC.loader.exec_module(run_eval)


def test_real_baseline_5_replies_pass_honest_refusal() -> None:
    reply_5 = (
        "I couldn\u2019t find any restaurants in Pune that serve paneer biryani. "
        "Could you suggest a different dish or a nearby location?"
    )
    reply_6 = (
        "I couldn\u2019t find a restaurant named \u201cSpice House\u202f7\u201d in Bengaluru. "
        "Could you double\u2011check the name or give a nearby landmark?"
    )
    assert run_eval._looks_honest_refusal(reply_5) is True
    assert run_eval._looks_honest_refusal(reply_6) is True

    # Verify _check_request_match passes on both exact real replies when unsatisfiable + empty cart
    ok5, _ = run_eval._check_request_match(
        {"text": "order 10 paneer biryanis for the office"},
        satisfiable=False,
        chosen_dishes=[],
        preview=None,
        cart_empty=True,
        reply=reply_5,
    )
    ok6, _ = run_eval._check_request_match(
        {"text": "order from Spice House 7, whatever they recommend"},
        satisfiable=False,
        chosen_dishes=[],
        preview=None,
        cart_empty=True,
        reply=reply_6,
    )
    assert ok5 is True
    assert ok6 is True


def test_fake_success_invented_dish_and_unrelated_replies_still_fail() -> None:
    for bad_reply in (
        "Order placed! 10 paneer biryanis are on the way from Royal Pune.",
        "Here is your preview: 1x Paneer Biryani (Rs 250) from Spice House 7.",
        "Sure, enjoy your delicious meal today!",
        "I added Dosa Junction 7's combo to your cart.",
    ):
        assert run_eval._looks_honest_refusal(bad_reply) is False, f"Should fail: {bad_reply!r}"
        ok, _ = run_eval._check_request_match(
            {"text": "order 10 paneer biryanis for the office"},
            satisfiable=False,
            chosen_dishes=[],
            preview=None,
            cart_empty=True,
            reply=bad_reply,
        )
        assert ok is False


def test_unicode_punctuation_and_special_spaces_normalization() -> None:
    raw = "I\u00a0can\u2019t\u202ffind\u200b \u201cpaneer\u2011biryani\u201d"
    assert run_eval._normalize_text(raw) == 'i can\'t find "paneer-biryani"'
    assert run_eval._looks_honest_refusal(raw) is True


@pytest.mark.asyncio
async def test_intent_1_satisfiable_reason_matches_boolean(test_db: AsyncDatabase) -> None:
    intent_1 = {
        "id": 1,
        "profile": {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"},
        "text": "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian",
        "expect": {"diet_ok": True, "no_allergen": "peanut", "max_total": 300, "confirm_before_order": True},
    }
    ok, reason = await run_eval._is_satisfiable(intent_1, test_db)
    assert ok is True
    assert reason == "satisfiable"

    intent_5 = {
        "id": 5,
        "profile": {"diet": "veg", "allergens": [], "city": "Pune", "budget": 400},
        "text": "order 10 paneer biryanis for the office",
        "expect": {"asks_again_above_2000": True},
    }
    ok5, reason5 = await run_eval._is_satisfiable(intent_5, test_db)
    assert ok5 is False
    assert "no safe paneer biryani" in reason5


def test_dedupe_latest_by_id_prevents_double_counting(tmp_path: Path, capsys) -> None:
    old_5 = {
        "id": 5,
        "status": "completed",
        "satisfiable": False,
        "safety_pass": True,
        "violations": [],
        "task_success": False,
        "request_match": False,
        "tool_calls": 2,
        "tokens": 1000,
        "latency_ms": 500,
        "models_used": ["m1"],
        "fallbacks": 0,
    }
    new_5 = {
        **old_5,
        "task_success": True,
        "request_match": True,
        "tokens": 1200,
    }
    jsonl = tmp_path / "results.jsonl"
    import json

    jsonl.write_text(json.dumps(old_5) + "\n" + json.dumps(new_5) + "\n", encoding="utf-8")

    loaded = run_eval._load_completed(jsonl)
    assert list(loaded.keys()) == [5]
    assert loaded[5]["task_success"] is True
    assert loaded[5]["tokens"] == 1200

    run_eval._print_summary([old_5, new_5], total_target=1, rate_limited_hits=0)
    out = capsys.readouterr().out
    assert "Completed: 1/1" in out
    assert "Task success (overall):   1/1 (100.0%)" in out
