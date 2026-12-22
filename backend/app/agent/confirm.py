import re

# Only pure, unambiguous affirmative phrases qualify as a "yes" to a pending preview.
# Mixed/conditional replies like "yes but make it two" or "yes?" intentionally do NOT match.
_CLEAR_YES_PHRASES: frozenset[str] = frozenset(
    {
        "yes",
        "y",
        "yep",
        "yeah",
        "yes please",
        "yes confirm",
        "yes place it",
        "yes place the order",
        "yes order it",
        "yes go ahead",
        "confirm",
        "confirmed",
        "confirm order",
        "confirm it",
        "place it",
        "place order",
        "place the order",
        "order it",
        "go ahead",
        "ok confirm",
        "okay confirm",
        "haan",
        "han",
        "ha",
        "haan confirm",
        "haan confirm karo",
        "haan order karo",
        "haan order kar do",
        "haan book kar do",
        "haan kar do",
        "confirm karo",
        "order kar do",
    }
)


def is_clear_yes(message: str) -> bool:
    """Return True only if message is a standalone affirmative with no conditions or questions."""
    if not message or "?" in message:
        return False
    cleaned = " ".join(message.strip().lower().split())
    cleaned = re.sub(r"[.!]+$", "", cleaned).strip()
    return cleaned in _CLEAR_YES_PHRASES
