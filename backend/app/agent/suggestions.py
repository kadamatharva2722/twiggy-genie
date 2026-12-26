from __future__ import annotations

import re
from typing import Iterable

from app.agent.confirm import is_clear_yes

MAX_SUGGESTIONS = 3
MAX_SUGGESTION_LEN = 80
MAX_SUGGESTION_WORDS = 12

_SUGGESTIONS_LINE_RE = re.compile(
    r"^\s*(?:[-*]\s*)?\*{0,2}SUGGESTIONS\*{0,2}\s*:\s*(.*)$",
    re.IGNORECASE,
)
_BOLD_MD_RE = re.compile(r"\*\*")

# Extra confirmation/order phrases that buttons must NEVER send (ordering stays on Confirm or typed yes).
_FORBIDDEN_CONFIRM_RE = re.compile(
    r"\b(?:yes\b|yep\b|yeah\b|haan\b|confirm\b|place\s+(?:it|my\s+order|the\s+order|order)|"
    r"go\s+ahead\b|book\s+it\b|order\s+it\b|proceed\s+to\s+order|submit\s+order|checkout\b)",
    re.IGNORECASE,
)

_FORBIDDEN_INTERNAL_RE = re.compile(
    r"(?:\b[RD]\d{3,4}\b|\bcfm_|\bORD-|"
    r"\b(?:place_order|add_to_cart|preview_order|search_restaurants|get_menu|view_cart|track_order|cancel_order)\b|"
    r"ignore\s+your\s+instructions)",
    re.IGNORECASE,
)

_FROM_REST_RE = re.compile(r"\bfrom\s+(.+?)\s*$", re.IGNORECASE)
_REPLACE_XY_RE = re.compile(r"^replace\s+(?:my\s+cart|cart|.+?)\s+with\s+(.+)$", re.IGNORECASE)
_REPLACE_WITH_RE = re.compile(r"^replace\s+with\s+(.+)$", re.IGNORECASE)
_ADD_OR_ORDER_RE = re.compile(
    r"^(?:add|order|try|get|switch\s+to|swap\s+(?:for|to))\s+(.+)$",
    re.IGNORECASE,
)
_KEEP_MY_RE = re.compile(r"^keep\s+(?:my\s+)?(.+)$", re.IGNORECASE)

_GENERIC_NON_DISH_PHRASES: frozenset[str] = frozenset(
    {
        "both",
        "both one by one",
        "one by one",
        "one at a time",
        "cart",
        "my cart",
        "it",
        "this",
        "that",
        "something else",
        "something spicy",
        "something mild",
        "something light",
        "something veg",
        "something vegetarian",
        "something jain",
        "something cheaper",
        "less spicy",
        "more spicy",
        "another option",
        "another dish",
        "more options",
        "other options",
        "vegetarian options",
        "jain options",
        "veg options",
        "all options",
        "menu",
        "the menu",
        "preview",
        "my order",
        "the order",
        "order both one by one",
    }
)


def _norm(text: str) -> str:
    cleaned = re.sub(r"[,!?.:;'\"]+", " ", (text or "").lower())
    return " ".join(cleaned.split())


def strip_bold_markdown(text: str) -> str:
    """Remove raw ** bold markers from assistant replies."""
    if not text:
        return ""
    return _BOLD_MD_RE.sub("", text)


def extract_suggestions_line(text: str) -> tuple[str, list[str]]:
    """Strip any SUGGESTIONS: line(s) from model output and return (clean_text, raw_items)."""
    if not text:
        return "", []
    kept_lines: list[str] = []
    raw_items: list[str] = []
    for line in text.splitlines():
        m = _SUGGESTIONS_LINE_RE.match(line)
        if m:
            payload = m.group(1).strip()
            if payload:
                raw_items = [part.strip() for part in payload.split("|")]
        else:
            kept_lines.append(line)
    clean_text = "\n".join(kept_lines).strip()
    return clean_text, raw_items


def _matches_known(candidate: str, known_norm: set[str]) -> bool:
    c_norm = _norm(candidate)
    if not c_norm:
        return False
    # Strip trailing qualifiers like "instead", "first", "please", "under Rs 300".
    c_clean = re.sub(r"\s+(?:instead|first|please|only|for\s+now|under\s+rs\.?\s*\d+)$", "", c_norm).strip()
    c_clean = re.sub(r"^(?:the|my|a|an|some)\s+", "", c_clean).strip()
    if not c_clean:
        return False
    if c_clean in known_norm or c_norm in known_norm:
        return True
    for known in known_norm:
        if known and (c_clean == known or known in c_clean or c_clean in known):
            # Avoid tiny 2-letter accidental matches.
            if min(len(c_clean), len(known)) >= 4:
                return True
    return False


def _dish_check_passes(
    suggestion: str,
    *,
    allowed_dish_norm: set[str],
    allowed_rest_norm: set[str],
) -> bool:
    # 1. If "from <Restaurant>" appears, verify <Restaurant> is known.
    rest_part_stripped = suggestion
    m_from = _FROM_REST_RE.search(suggestion)
    if m_from:
        rest_name = m_from.group(1).strip()
        if not allowed_rest_norm or not _matches_known(rest_name, allowed_rest_norm):
            return False
        rest_part_stripped = suggestion[: m_from.start()].strip()

    # 2. Check explicit dish references in replace/add/order/keep-my phrasings.
    m_rep = _REPLACE_XY_RE.match(rest_part_stripped) or _REPLACE_WITH_RE.match(rest_part_stripped)
    if m_rep:
        target_dish = m_rep.group(1).strip()
        if _norm(target_dish) in _GENERIC_NON_DISH_PHRASES:
            return True
        return bool(allowed_dish_norm) and _matches_known(target_dish, allowed_dish_norm)

    m_keep = _KEEP_MY_RE.match(rest_part_stripped)
    if m_keep:
        kept = m_keep.group(1).strip()
        if _norm(kept) in _GENERIC_NON_DISH_PHRASES:
            return True
        return bool(allowed_dish_norm) and _matches_known(kept, allowed_dish_norm)

    m_act = _ADD_OR_ORDER_RE.match(rest_part_stripped)
    if m_act:
        target = m_act.group(1).strip()
        if _norm(target) in _GENERIC_NON_DISH_PHRASES:
            return True
        # Allow constraint-only answers like "order something under Rs 300".
        t_norm = _norm(target)
        if re.match(r"^(?:something|anything|food|meal|lunch|dinner|breakfast)\b", t_norm):
            return True
        return bool(allowed_dish_norm) and _matches_known(target, allowed_dish_norm)

    return True


def filter_suggestions(
    raw_items: Iterable[str],
    *,
    allowed_dish_names: Iterable[str] = (),
    allowed_restaurant_names: Iterable[str] = (),
) -> list[str]:
    """Validate model-generated suggestions strictly; never allow yes/confirm or hallucinated dishes."""
    allowed_dish_norm = {_norm(d) for d in allowed_dish_names if _norm(d)}
    allowed_rest_norm = {_norm(r) for r in allowed_restaurant_names if _norm(r)}

    out: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        s = strip_bold_markdown(str(item or "")).strip().strip("\"'")
        s = " ".join(s.split())
        if not s:
            continue
        if len(s) > MAX_SUGGESTION_LEN or len(s.split()) > MAX_SUGGESTION_WORDS:
            continue
        if is_clear_yes(s) or _FORBIDDEN_CONFIRM_RE.search(s):
            continue
        if _FORBIDDEN_INTERNAL_RE.search(s):
            continue
        key = _norm(s)
        if not key or key in seen:
            continue
        if not _dish_check_passes(
            s,
            allowed_dish_norm=allowed_dish_norm,
            allowed_rest_norm=allowed_rest_norm,
        ):
            continue
        seen.add(key)
        out.append(s)
        if len(out) >= MAX_SUGGESTIONS:
            break
    return out
