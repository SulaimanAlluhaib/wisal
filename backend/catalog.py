"""The bundle catalogue. ILLUSTRATIVE: names and prices are synthetic, not the operator's real price list.
Replace this one list with the real catalogue; nothing else hard-codes a bundle.

The agent may only ever offer a bundle from this list, with exactly these numbers. There are no discounts.
"""

from __future__ import annotations

SOUTH_ASIA = ["PK", "IN", "BD", "NP", "LK"]
ASIA_PLUS = SOUTH_ASIA + ["PH", "ID"]
ARAB = ["EG", "YE", "SD", "JO"]

UNLIMITED = 9999

BUNDLES: list[dict] = [
    {"id": "WEEK-15", "name": "Weekly 15", "price": 15, "days": 7, "data_gb": 2, "local_min": 50,
     "intl_min": 0, "intl_countries": [], "social": False},
    {"id": "FLEX-30", "name": "Flex 30", "price": 30, "days": 28, "data_gb": 5, "local_min": 150,
     "intl_min": 0, "intl_countries": [], "social": False},
    {"id": "FLEX-50", "name": "Flex 50", "price": 50, "days": 28, "data_gb": 15, "local_min": 400,
     "intl_min": 0, "intl_countries": [], "social": True},
    {"id": "HOME-40", "name": "Home Talk 40", "price": 40, "days": 28, "data_gb": 5, "local_min": 150,
     "intl_min": 300, "intl_countries": SOUTH_ASIA, "social": False},
    {"id": "HOME-60", "name": "Home Talk 60", "price": 60, "days": 28, "data_gb": 10, "local_min": 200,
     "intl_min": 500, "intl_countries": ASIA_PLUS, "social": True},
    {"id": "ARAB-45", "name": "Arab Talk 45", "price": 45, "days": 28, "data_gb": 6, "local_min": 150,
     "intl_min": 250, "intl_countries": ARAB, "social": False},
    {"id": "DATA-75", "name": "Data 75", "price": 75, "days": 28, "data_gb": 50, "local_min": 300,
     "intl_min": 0, "intl_countries": [], "social": True},
    {"id": "MAX-115", "name": "Max 115", "price": 115, "days": 28, "data_gb": UNLIMITED, "local_min": UNLIMITED,
     "intl_min": 100, "intl_countries": ASIA_PLUS + ARAB, "social": True},
]

BY_ID = {b["id"]: b for b in BUNDLES}

#: Out-of-bundle rates (SAR) used to price what a line pays on top of its bundle. Illustrative.
EXTRA_DATA_PER_GB = 5.0
EXTRA_LOCAL_PER_MIN = 0.25
EXTRA_INTL_PER_MIN = 0.35


def describe(bundle: dict) -> str:
    """One plain English line with every number the agent is allowed to say."""
    data = "unlimited data" if bundle["data_gb"] >= UNLIMITED else f"{bundle['data_gb']} GB data"
    local = "unlimited local minutes" if bundle["local_min"] >= UNLIMITED else f"{bundle['local_min']} local minutes"
    parts = [f"{bundle['price']} riyals for {bundle['days']} days", data, local]
    if bundle["intl_min"]:
        parts.append(f"{bundle['intl_min']} international minutes to {', '.join(bundle['intl_countries'])}")
    if bundle["social"]:
        parts.append("social apps don't use your data")
    return f"{bundle['name']}: " + ", ".join(parts)


# ------------------------------------------------------------------------------------------------ actions
#: Everything the server can pick for a line, beyond "this bundle". The voice model never chooses: the backend
#: picks one (backend/profile.py next_action) and the agent may only state it with exactly these numbers.
#: ILLUSTRATIVE, except Pause 30, which follows Virgin Mobile KSA's published terms: SAR 10 for 30 days, renewable
#: once more for SAR 10, at most 3 times a year, and the plan resumes after.
PAUSE = {"id": "pause", "name": "Pause 30", "price": 10, "days": 30, "renewals": 1, "renew_price": 10,
         "max_per_year": 3}

ACTIONS: list[dict] = [
    {**PAUSE, "kind": "pause",
     "text": ("Pause 30: keep your number for 30 days for 10 riyals; you can renew it once more for 10 riyals; "
              "at most 3 times a year; your plan resumes after"),
     "when": "Travelling, or short on money this month, and wants to keep the number."},
    {"id": "care", "name": "Refer to the care team", "kind": "care",
     "text": ("Our care team will contact you about this coverage or service problem; nothing is sold on this call"),
     "when": "A coverage or service problem. No sales."},
    {"id": "bundle", "name": "Better-fitting bundle", "kind": "bundle",
     "text": "A bundle from the catalogue above, at its normal price",
     "when": "The bundle does not fit, costs too much, or another one saves real money."},
    {"id": "none", "name": "Nothing to offer", "kind": "none",
     "text": "Nothing to offer: thank them, and record what they would want (unmet demand)",
     "when": "Forgot to recharge (a reminder is enough), or nothing in the catalogue helps."},
]
ACTION_BY_ID = {a["id"]: a for a in ACTIONS}
#: Actions the agent can put to the customer on a call (bundle offers go by their bundle id).
SPOKEN_ACTIONS = ("pause", "care")
