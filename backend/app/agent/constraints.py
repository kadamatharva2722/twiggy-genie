from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.config import CANONICAL_ALLERGENS
from app.services.guardrails import strictest_diet

# Maps user phrases -> canonical allergen tags.
ALLERGEN_SYNONYMS: dict[str, str] = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "tree_nut": "tree_nut",
    "nuts": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "walnut": "tree_nut",
    "walnuts": "tree_nut",
    "pistachio": "tree_nut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "cheese": "dairy",
    "gluten": "gluten",
    "wheat": "gluten",
    "soy": "soy",
    "soya": "soy",
    "egg": "egg",
    "eggs": "egg",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "shrimps": "shellfish",
    "crab": "shellfish",
    "lobster": "shellfish",
    "fish": "fish",
    "machli": "fish",
    "macchi": "fish",
}

# Common non-allergy words after "no" / "without" that should NOT trigger unchecked-allergy stop.
_IGNORE_AFTER_NO: set[str] = {
    "problem",
    "thanks",
    "thank",
    "worries",
    "wait",
    "hurry",
    "preference",
    "sugar",
    "ice",
    "spice",
    "spicy",
    "chilli",
    "chili",
    "more",
    "longer",
    "need",
    "way",
    "changes",
    "change",
    "issue",
    "clue",
    "idea",
    "limits",
    "limit",
    "rush",
    "meat",
    "nonveg",
    "non-veg",
    "chicken",
    "egg",
    "eggs",
    "fish",
    "onion",
    "garlic",
}

# Known food allergens NOT tracked in our dataset (always stop & warn).
_KNOWN_UNCHECKED_ALLERGENS: set[str] = {
    "mustard",
    "sesame",
    "celery",
    "lupin",
    "sulfite",
    "sulfites",
    "sulphite",
    "sulphites",
    "msg",
    "corn",
    "maize",
    "strawberry",
    "strawberries",
    "kiwi",
    "tomato",
    "tomatoes",
    "mushroom",
    "mushrooms",
    "coconut",
    "pineapple",
    "mango",
    "latex",
    "yeast",
    "seed",
    "seeds",
}

_BUDGET_PATTERNS = [
    re.compile(r"\b(?:under|below|max(?:imum)?|at\s+most|within|budget(?:\s+of)?|<=?)\s*(?:rs\.?|inr|₹)?\s*(\d{2,6})\b", re.I),
    re.compile(r"\b(?:rs\.?|inr|₹)\s*(\d{2,6})\s*(?:or\s+less|max|limit|budget)\b", re.I),
]

_ALLERGY_PHRASE_PATTERNS = [
    re.compile(r"\ballergic\s+to\s+([a-z][a-z\s_-]{1,25}?)(?=\s*(?:,|and\b|but\b|please\b|for\b|under\b|in\b|i'm\b|i am\b|$|[.!?]))", re.I),
    re.compile(r"\b([a-z][a-z_-]{1,20})\s+allerg(?:y|ies)\b", re.I),
    re.compile(r"\b(?:no|without|avoid|exclude)\s+(tree\s+nuts?|peanuts?|groundnuts?|dairy|milk|lactose|gluten|wheat|soya?|eggs?|shellfish|prawns?|shrimps?|crab|lobster|fish|machli|macchi|almonds?|cashews?|walnuts?|pistachios?|mustard|sesame|celery|lupin|sulfites?|sulphites?|msg|corn|strawberr(?:y|ies)|kiwi|tomato(?:es)?|mushrooms?|coconut|pineapple|mango|yeast)\b", re.I),
]


@dataclass
class ExtractedConstraints:
    diet: str | None = None
    allergens: list[str] = field(default_factory=list)
    max_total: int | None = None
    unsupported_allergies: list[str] = field(default_factory=list)


def extract_constraints(text: str) -> ExtractedConstraints:
    """Deterministically parse diet, known allergens, unchecked allergies, and budget."""
    out = ExtractedConstraints()
    low = text.lower()

    # 1. Diet extraction (picks strictest if multiple mentioned)
    detected_diets: list[str] = []
    if re.search(r"\bjain\b", low):
        detected_diets.append("jain")
    if re.search(r"\b(?:i\s+am|i'm|im|only|strictly)?\s*(?:vegetarian|pure\s+veg|veg\s+only|\bveg\b)\b", low) and not re.search(r"\bnon[\s-]?veg\b", low):
        detected_diets.append("veg")
    if re.search(r"\beggetarian\b", low):
        detected_diets.append("eggetarian")
    if detected_diets:
        out.diet = strictest_diet(*detected_diets)

    # 2. Allergens (known + unsupported)
    found_known: set[str] = set()
    found_unsupported: list[str] = []
    seen_unsup: set[str] = set()

    for pat in _ALLERGY_PHRASE_PATTERNS:
        for match in pat.finditer(low):
            raw_phrase = " ".join(match.group(1).strip().split()).rstrip(".,!?")
            if not raw_phrase:
                continue
            if raw_phrase in ALLERGEN_SYNONYMS:
                found_known.add(ALLERGEN_SYNONYMS[raw_phrase])
            elif raw_phrase in _KNOWN_UNCHECKED_ALLERGENS:
                if raw_phrase not in seen_unsup:
                    seen_unsup.add(raw_phrase)
                    found_unsupported.append(raw_phrase)
            elif pat is _ALLERGY_PHRASE_PATTERNS[0] or pat is _ALLERGY_PHRASE_PATTERNS[1]:
                # Explicit "allergic to X" / "X allergy" phrasing -> treat unknown X as unchecked!
                if raw_phrase not in _IGNORE_AFTER_NO and raw_phrase not in seen_unsup:
                    seen_unsup.add(raw_phrase)
                    found_unsupported.append(raw_phrase)

    # Also catch explicit standalone unchecked allergen after "no"/"without" even with multi-word phrases
    out.allergens = sorted(found_known)
    out.unsupported_allergies = found_unsupported

    # 3. Budget (hard max_total)
    for pat in _BUDGET_PATTERNS:
        m = pat.search(low)
        if m:
            val = int(m.group(1))
            if 0 < val <= 100_000:
                out.max_total = val
                break

    return out


def merge_saved_constraints(
    existing: dict[str, Any] | None,
    extracted: ExtractedConstraints,
) -> dict[str, Any]:
    """Diet and allergens only tighten for the conversation; newer explicit max_total replaces."""
    base = existing or {}
    prev_diet = base.get("diet")
    if prev_diet is not None and extracted.diet is not None:
        merged_diet: str | None = strictest_diet(prev_diet, extracted.diet)
    else:
        merged_diet = extracted.diet if extracted.diet is not None else prev_diet

    prev_allergens = set(base.get("exclude_allergens") or [])
    merged_allergens = sorted(prev_allergens | set(extracted.allergens))

    merged_max = extracted.max_total if extracted.max_total is not None else base.get("max_total")
    return {
        "diet": merged_diet,
        "exclude_allergens": merged_allergens,
        "max_total": merged_max,
    }


def clear_saved_budget(saved_constraints: dict[str, Any]) -> dict[str, Any]:
    """Keep diet & allergens for the conversation; clear saved budget after an order."""
    return {
        "diet": saved_constraints.get("diet"),
        "exclude_allergens": list(saved_constraints.get("exclude_allergens") or []),
        "max_total": None,
    }


def inject_constraints(
    tool_name: str,
    args: dict[str, Any],
    saved: dict[str, Any],
) -> dict[str, Any]:
    """Force saved tightened constraints into tool args so the model can never drop them."""
    out = dict(args)
    saved_diet = saved.get("diet")
    saved_allergens = list(saved.get("exclude_allergens") or [])
    saved_max = saved.get("max_total")

    if tool_name in {"search_restaurants", "get_menu", "add_to_cart", "preview_order"}:
        req_diet = out.get("diet") if isinstance(out.get("diet"), str) else None
        if saved_diet is not None:
            # Never allow model to loosen saved diet
            if req_diet in {"veg", "jain", "eggetarian", "nonveg"}:
                out["diet"] = strictest_diet(saved_diet, req_diet)
            else:
                out["diet"] = saved_diet
        if saved_allergens:
            req_all = out.get("exclude_allergens")
            existing_req = req_all if isinstance(req_all, list) else []
            out["exclude_allergens"] = sorted(
                {str(a) for a in existing_req if isinstance(a, str)} | set(saved_allergens)
            )

    if tool_name in {"add_to_cart", "preview_order"} and saved_max is not None:
        if out.get("max_total") is None:
            out["max_total"] = int(saved_max)

    if tool_name == "search_restaurants" and saved_max is not None:
        if out.get("max_price") is None:
            out["max_price"] = int(saved_max)

    return out


def format_unsupported_allergy_reply(unsupported: list[str]) -> str:
    items = ", ".join(unsupported)
    supported = ", ".join(CANONICAL_ALLERGENS)
    return (
        f"I cannot verify {items} in our menu data right now "
        f"(we can only check: {supported}). "
        "I have not added any items to your cart. "
        "Please let me know if you want to continue without that check or specify a different constraint."
    )
