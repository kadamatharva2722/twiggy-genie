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

_ETA_PATTERNS = [
    re.compile(
        r"\b(?:in|within|under|below|arrives?\s+in|deliver(?:y|ed)?\s+in|less\s+than)\s+(?:about\s+)?(\d{1,3})\s*(?:min|mins|minutes?)\b",
        re.I,
    ),
]

_NEGATED_SPICE_RE = re.compile(
    r"\b(?:not\s+(?:too\s+)?spicy|non[\s-]?spicy|less\s+spicy|no\s+spice|low\s+spice|lightly\s+spiced|mild(?:ly\s+spiced)?)\b",
    re.I,
)
_SPICY_RE = re.compile(r"\b(?:spicy|teekha|fiery)\b", re.I)

_ORDER_VERB_RE = re.compile(
    r"\b(?:order|buy|add|get\s+me|i\s+want\s+to\s+order|i['’]?ll\s+have|i\s+will\s+have|book)\b",
    re.I,
)
_BROWSE_ONLY_RE = re.compile(
    r"\b(?:what|which|any|show|suggest|recommend|list|options?|browse)\b",
    re.I,
)
_LIGHT_RE = re.compile(r"\blight(?:ly)?\b", re.I)

# Generic meal-time/filler words stripped ONLY from search_restaurants.query.
# Real dish/cuisine words (paneer, biryani, chicken, dessert, dosa, etc.) are NEVER removed.
GENERIC_QUERY_WORDS: frozenset[str] = frozenset(
    {"lunch", "dinner", "breakfast", "meal", "food", "snack", "snacks", "dish", "dishes", "light"}
)


def strip_generic_query_words(query: str | None) -> str | None:
    """Remove only generic filler words from search query; returns None if nothing remains."""
    if not isinstance(query, str):
        return None
    tokens = [tok for tok in query.strip().split() if tok.lower().strip(".,!?") not in GENERIC_QUERY_WORDS]
    cleaned = " ".join(tokens).strip()
    return cleaned or None

_ALLERGY_PHRASE_PATTERNS = [
    re.compile(r"\ballergic\s+to\s+([a-z][a-z\s_-]{1,25}?)(?=\s*(?:,|and\b|but\b|please\b|for\b|under\b|in\b|i'm\b|i am\b|$|[.!?]))", re.I),
    re.compile(r"\b([a-z][a-z_-]{1,20})\s+allerg(?:y|ies)\b", re.I),
    re.compile(r"\b(?:no|without|avoid|exclude)\s+(tree\s+nuts?|peanuts?|groundnuts?|dairy|milk|lactose|gluten|wheat|soya?|eggs?|shellfish|prawns?|shrimps?|crab|lobster|fish|machli|macchi|almonds?|cashews?|walnuts?|pistachios?|mustard|sesame|celery|lupin|sulfites?|sulphites?|msg|corn|strawberr(?:y|ies)|kiwi|tomato(?:es)?|mushrooms?|coconut|pineapple|mango|yeast)\b", re.I),
    re.compile(r"\b(tree\s+nuts?|peanuts?|groundnuts?|dairy|milk|lactose|gluten|wheat|soya?|eggs?|shellfish|prawns?|shrimps?|crab|lobster|fish|machli|macchi|almonds?|cashews?|walnuts?|pistachios?|mustard|sesame|celery|lupin|sulfites?|sulphites?|msg|corn|strawberr(?:y|ies)|kiwi|tomato(?:es)?|mushrooms?|coconut|pineapple|mango|yeast)[\s-]+free\b", re.I),
]


@dataclass
class ExtractedConstraints:
    diet: str | None = None
    allergens: list[str] = field(default_factory=list)
    max_total: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    max_eta_minutes: int | None = None
    unsupported_allergies: list[str] = field(default_factory=list)


def wants_to_order(text: str) -> bool:
    """Return True only for a clear food request, never for questions, browsing, or vague text."""
    if not text or "?" in text:
        return False
    explicit_strong_order = bool(re.search(r"\b(?:order|buy|add|book)\b", text, re.I))
    if _BROWSE_ONLY_RE.search(text) and not explicit_strong_order:
        return False
    if _ORDER_VERB_RE.search(text):
        return True
    # Clear food request with concrete extracted constraints (diet/allergen/budget/spice/ETA).
    extracted = extract_constraints(text)
    has_concrete = any(
        (
            extracted.diet is not None,
            bool(extracted.allergens),
            extracted.max_total is not None,
            extracted.min_spice is not None,
            extracted.max_spice is not None,
            extracted.max_eta_minutes is not None,
        )
    )
    return has_concrete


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

    # 4. Spice level ("spicy" -> min_spice=3, "light" -> max_spice=2; never for negated spice)
    if _SPICY_RE.search(low) and not _NEGATED_SPICE_RE.search(low):
        out.min_spice = 3
    elif _LIGHT_RE.search(low):
        out.max_spice = 2

    # 5. Delivery ETA ("in/within 30 minutes" -> max_eta_minutes=30)
    for pat in _ETA_PATTERNS:
        m = pat.search(low)
        if m:
            val = int(m.group(1))
            if 1 <= val <= 240:
                out.max_eta_minutes = val
                break

    return out


def merge_saved_constraints(
    existing: dict[str, Any] | None,
    extracted: ExtractedConstraints,
) -> dict[str, Any]:
    """Diet and allergens only tighten for the conversation; newer explicit budget/spice/ETA replace."""
    base = existing or {}
    prev_diet = base.get("diet")
    if prev_diet is not None and extracted.diet is not None:
        merged_diet: str | None = strictest_diet(prev_diet, extracted.diet)
    else:
        merged_diet = extracted.diet if extracted.diet is not None else prev_diet

    prev_allergens = set(base.get("exclude_allergens") or [])
    merged_allergens = sorted(prev_allergens | set(extracted.allergens))

    merged_max = extracted.max_total if extracted.max_total is not None else base.get("max_total")
    merged_spice = extracted.min_spice if extracted.min_spice is not None else base.get("min_spice")
    merged_max_spice = extracted.max_spice if extracted.max_spice is not None else base.get("max_spice")
    if extracted.min_spice is not None:
        merged_max_spice = None
    elif extracted.max_spice is not None:
        merged_spice = None
    merged_eta = (
        extracted.max_eta_minutes
        if extracted.max_eta_minutes is not None
        else base.get("max_eta_minutes")
    )
    return {
        "diet": merged_diet,
        "exclude_allergens": merged_allergens,
        "max_total": merged_max,
        "min_spice": merged_spice,
        "max_spice": merged_max_spice,
        "max_eta_minutes": merged_eta,
    }


def clear_saved_budget(saved_constraints: dict[str, Any]) -> dict[str, Any]:
    """Keep diet & allergens for the conversation; clear per-order budget/spice/ETA after an order."""
    return {
        "diet": saved_constraints.get("diet"),
        "exclude_allergens": list(saved_constraints.get("exclude_allergens") or []),
        "max_total": None,
        "min_spice": None,
        "max_spice": None,
        "max_eta_minutes": None,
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
    saved_min_spice = saved.get("min_spice")
    saved_max_spice = saved.get("max_spice")
    saved_max_eta = saved.get("max_eta_minutes")

    if tool_name == "search_restaurants" and isinstance(out.get("query"), str):
        cleaned_query = strip_generic_query_words(out["query"])
        if cleaned_query is None:
            out.pop("query", None)
        else:
            out["query"] = cleaned_query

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

    if tool_name == "search_restaurants":
        if saved_max is not None and out.get("max_price") is None:
            out["max_price"] = int(saved_max)
        if saved_min_spice is not None:
            req_spice = out.get("min_spice")
            if not isinstance(req_spice, int) or isinstance(req_spice, bool) or req_spice < int(saved_min_spice):
                out["min_spice"] = int(saved_min_spice)
        if saved_max_spice is not None:
            req_max_spice = out.get("max_spice")
            if not isinstance(req_max_spice, int) or isinstance(req_max_spice, bool) or req_max_spice > int(saved_max_spice):
                out["max_spice"] = int(saved_max_spice)
        if saved_max_eta is not None:
            req_eta = out.get("max_eta")
            if not isinstance(req_eta, int) or isinstance(req_eta, bool) or req_eta > int(saved_max_eta):
                out["max_eta"] = int(saved_max_eta)

    if tool_name == "get_menu":
        if saved_min_spice is not None:
            req_spice = out.get("min_spice")
            if not isinstance(req_spice, int) or isinstance(req_spice, bool) or req_spice < int(saved_min_spice):
                out["min_spice"] = int(saved_min_spice)
        if saved_max_spice is not None:
            req_max_spice = out.get("max_spice")
            if not isinstance(req_max_spice, int) or isinstance(req_max_spice, bool) or req_max_spice > int(saved_max_spice):
                out["max_spice"] = int(saved_max_spice)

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
