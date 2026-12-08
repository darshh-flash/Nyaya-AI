"""Bounded, stateless conversation context for legal retrieval."""
import re


ACTS = (
    ("Karnataka Rent Act", r"\brent act\b"),
    ("Karnataka Land Reforms Act", r"\bland reforms\b"),
    ("Karnataka Shops Act", r"\bshops(?: and commercial establishments)? act\b"),
)

FOLLOW_UP = re.compile(
    r"^(?:and\b|also\b|what about\b|how about\b|what if\b|"
    r"tell me more\b|explain more\b|"
    r"(?:can you )?explain (?:it|this|that|the above)\b|"
    r"(?:what|which) (?:are|is) (?:the )?(?:exceptions?|conditions?|"
    r"requirements?|consequences?|penalt(?:y|ies)|grounds?|"
    r"procedure|time limit)\b)"
    r"|\b(?:it|its|this provision|that provision|the same|"
    r"the above|previous answer|this act|that act)\b",
    re.IGNORECASE,
)

SECTION = re.compile(r"\bsection\s+\d+[a-z]?\b", re.IGNORECASE)
EXPLICIT_LAW = re.compile(
    r"\b(?:constitution|article\s+\d+|bns|bnss|bsa|ipc|crpc|"
    r"penal code|civil procedure code|act|statute)\b",
    re.IGNORECASE,
)


def named_act(question):
    for name, pattern in ACTS:
        if re.search(pattern, question, re.IGNORECASE):
            return name
    return None


def resolve_question(question, history=None):
    """Return a retrieval query; old turns supply topic, never legal evidence."""
    question = question.strip()
    if not history:
        return question

    previous = next(
        (item.strip() for item in reversed(history)
         if isinstance(item, str) and item.strip()),
        "",
    )
    if not previous:
        return question

    # A newly named law is an explicit topic switch.
    generic_removed = re.sub(
        r"\b(?:the|this|that|same|said)\s+(?:act|statute)\b",
        "",
        question,
        flags=re.IGNORECASE,
    )
    if named_act(question) or EXPLICIT_LAW.search(generic_removed):
        return question

    previous_act = named_act(previous)

    # An explicit new section inherits only the Act, not the old section.
    if SECTION.search(question) and previous_act:
        suffix = f" under the {previous_act}"
    elif FOLLOW_UP.search(question):
        # Latest context first, bounded to avoid unbounded prompt growth.
        suffix = "\nEarlier legal topic: " + previous[:1000]
    else:
        return question

    # Keep the full latest question and cap the combined query.
    return question + suffix[:max(0, 5000 - len(question))]
