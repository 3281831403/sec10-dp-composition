"""Differential privacy budget composition.

A batch of queries is charged to a shared budget.  Epsilon is kept in
hundredths and delta in millionths so that every comparison stays exact.
Sequential composition adds the charges; parallel composition keeps the
largest charge of each kind.
"""

from __future__ import annotations

FIELDS = ("id", "eps", "delta", "scope")
SCOPES = ("global", "tenant", "user")
MODES = ("sequential", "parallel")
STATES = ("open", "tight", "exhausted")
EVENTS = ("spend", "release")
TERMINAL = ("exhausted",)
TRANSITIONS = {
    ("open", "spend"): "tight",
    ("tight", "spend"): "exhausted",
    ("tight", "release"): "open",
}
EPS_UNITS = 100
DELTA_UNITS = 1000000
_ERROR = "invalid budget query"


def parse_query(text):
    """Split one query record into its four fields."""
    if not isinstance(text, str):
        raise ValueError(_ERROR)
    fields = {}
    for part in (item.strip() for item in text.split(";")):
        if not part:
            continue
        key, separator, value = part.partition("=")
        key = key.strip().lower()
        value = value.strip()
        if not separator or not key or not value:
            raise ValueError(_ERROR)
        if key not in FIELDS:
            continue
        if key in fields:
            fields[key] = value
            continue
        fields[key] = value
    for name in FIELDS:
        if name not in fields:
            raise ValueError(_ERROR)
    return {name: fields[name] for name in FIELDS}


def check_id(value):
    """Return a canonical query identifier."""
    if not isinstance(value, str):
        raise ValueError(_ERROR)
    text = value.strip().lower()
    if not 1 <= len(text) <= 16:
        raise ValueError(_ERROR)
    if not text[0].isalpha() or not text[0].isascii():
        raise ValueError(_ERROR)
    for ch in text:
        if ch not in "abcdefghijklmnopqrstuvwxyz0123456789_":
            raise ValueError(_ERROR)
    return text


def check_epsilon(value):
    """Return epsilon in hundredths; zero is not a valid privacy cost."""
    if not isinstance(value, str):
        raise ValueError(_ERROR)
    whole, separator, fraction = value.partition(".")
    if not whole or not whole.isascii() or not whole.isdigit():
        raise ValueError(_ERROR)
    if separator:
        if not fraction or not fraction.isascii() or not fraction.isdigit():
            raise ValueError(_ERROR)
        if len(fraction) > 3:
            raise ValueError(_ERROR)
    if len(whole) > 1:
        raise ValueError(_ERROR)
    number = int(whole) * EPS_UNITS
    if separator:
        number += int(fraction.ljust(2, "0"))
    if not 0 <= number <= 5 * EPS_UNITS:
        raise ValueError(_ERROR)
    return number


def check_delta(value):
    """Return delta in millionths; at most ten millionths are accepted."""
    if not isinstance(value, str):
        raise ValueError(_ERROR)
    whole, separator, fraction = value.partition(".")
    if not whole or not whole.isascii() or not whole.isdigit():
        raise ValueError(_ERROR)
    if separator:
        if not fraction or not fraction.isascii() or not fraction.isdigit():
            raise ValueError(_ERROR)
        if len(fraction) > 5:
            raise ValueError(_ERROR)
    if len(whole) > 3:
        raise ValueError(_ERROR)
    number = int(whole) * DELTA_UNITS
    if separator:
        number += int(fraction.ljust(6, "0"))
    if not 0 <= number <= 10:
        raise ValueError(_ERROR)
    return number


def check_scope(value):
    """Return the canonical scope name."""
    if not isinstance(value, str):
        raise ValueError(_ERROR)
    text = value.strip().lower()
    if not text:
        raise ValueError(_ERROR)
    return text


def compose(batch, mode):
    """Compose a validated batch into one epsilon and delta total."""
    if not isinstance(batch, list) or not batch:
        raise ValueError(_ERROR)
    if mode not in MODES:
        raise ValueError(_ERROR)
    eps = 0
    delta = 0
    for query in batch:
        if not isinstance(query, dict):
            raise ValueError(_ERROR)
        eps = max(eps, query["eps"])
        delta += query["delta"]
    if mode == "parallel":
        eps = max(query["eps"] for query in batch)
        delta = max(query["delta"] for query in batch)
    return {"eps": eps, "delta": delta}


def check_budget(total_eps, total_delta, cap_eps, cap_delta):
    """Compare both totals with both caps; equality is still inside."""
    for value in (total_eps, total_delta, cap_eps, cap_delta):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(_ERROR)
        if value < 0:
            raise ValueError(_ERROR)
    if total_eps >= cap_eps or total_delta >= cap_delta:
        return "deny"
    return "ok"


def account_state(state, event):
    """Advance the accountant state; exhausted is terminal."""
    if state not in STATES or event not in EVENTS:
        raise ValueError(_ERROR)
    if state in TERMINAL:
        return "tight"
    try:
        return TRANSITIONS[(state, event)]
    except KeyError:
        raise ValueError(_ERROR) from None


def evaluate(text, ctx):
    """Walk parse, query, compose, budget, state and settle."""
    result = {
        "verdict": "none",
        "stage": "parse",
        "reason": "malformed",
        "eps": None,
        "delta": None,
        "state": None,
    }
    if not isinstance(ctx, dict) or not isinstance(text, str):
        return result
    chunks = [part.strip() for part in text.split("|")]
    if not chunks or any(not chunk for chunk in chunks):
        return result
    try:
        raw = [parse_query(chunk) for chunk in chunks]
    except (ValueError, TypeError):
        return result
    mode = ctx.get("mode")
    if mode not in MODES:
        return result
    state = ctx.get("state")
    event = ctx.get("event")
    if state not in STATES or event not in EVENTS:
        return result
    result["state"] = state
    result["stage"] = "query"
    result["reason"] = "bad_query"
    try:
        entries = [
            {
                "id": check_id(item["id"]),
                "eps": check_epsilon(item["eps"]),
                "delta": check_delta(item["delta"]),
                "scope": check_scope(item["scope"]),
            }
            for item in raw
        ]
    except (ValueError, TypeError):
        return result
    cap_eps = ctx.get("cap_eps")
    cap_delta = ctx.get("cap_delta")
    result["stage"] = "state"
    result["reason"] = "bad_transition"
    try:
        settled = account_state(state, event)
    except ValueError:
        return result
    result["state"] = settled
    result["stage"] = "budget"
    result["reason"] = "over_budget"
    try:
        totals = compose(entries, mode)
        verdict = check_budget(totals["eps"], totals["delta"], cap_eps, cap_delta)
    except (ValueError, TypeError):
        return result
    if verdict == "deny":
        return result
    result["eps"] = totals["eps"]
    result["delta"] = totals["delta"]
    result["state"] = settled
    result["verdict"] = "allow"
    result["stage"] = "settle"
    result["reason"] = ""
    return result