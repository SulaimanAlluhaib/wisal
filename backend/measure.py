"""Did calling help? The comparison-group method, on a mature cohort of past missed-recharge lines.

Every line that missed a recharge was assigned at random: most to "contacted" (Wisal calls), some to the
comparison group (never called). Outcome: a paid recharge within 60 days. EVERY assigned line counts, answered or
not (intention to treat): dropping the ones who did not pick up would flatter the result.

The cohort in this demo is SYNTHETIC, with an effect planted to show the method. It is not a result.

The interval for the difference of two rates is Newcombe's hybrid score interval (method 10 in Newcombe 1998),
built from a Wilson score interval per arm. Written here so it can be read and checked; no stats library.
"""

from __future__ import annotations

import math
import random

#: Estimated AI cost per call minute (voice model + listener + telephony), SAR. An estimate, labelled as such.
AI_COST_SAR_PER_MIN = 0.75
#: Minutes in a typical call, for the cost line (the deck uses 3 x 0.75 = SAR 2.25 per call).
CALL_MINUTES = 3
#: What one saved prepaid customer is worth to the operator, SAR: 4 paid months x SAR 35 x 50% margin (team model).
SAVE_VALUE_SAR = 70
#: Uplift in recharge rate, in points, at which the call cost is covered: 2.25 / 70 = 3.2. Derived here so it cannot
#: drift from the deck (it was a hand-typed 2.5 from an older per-line price that left out the call cost).
#: Calls only: setup, the monthly fee and the 15% share are not in it.
BREAK_EVEN_PP = round(100 * CALL_MINUTES * AI_COST_SAR_PER_MIN / SAVE_VALUE_SAR, 1)
Z95 = 1.959964

#: The planted cohort: sizes and true rates. Synthetic.
COHORT_N = 720
COHORT_HOLDOUT_SHARE = 1 / 6
PLANTED = {"holdout": 0.52, "contacted": 0.57}
ANSWER_RATE = 0.62
#: The cohort's own random seed, fixed so the panel reproduces (its draw lands close to the planted rates).
COHORT_SEED = 190
OUTCOME_DAYS = 60


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for a proportion k/n."""
    if n == 0:
        return 0.0, 1.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def newcombe(k1: int, n1: int, k2: int, n2: int, z: float = Z95) -> tuple[float, float, float]:
    """Difference p1 - p2 with Newcombe's hybrid score interval: (difference, low, high)."""
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = wilson(k1, n1, z)
    l2, u2 = wilson(k2, n2, z)
    d = p1 - p2
    low = d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2)
    high = d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)
    return d, low, high


def build_cohort(seed: int) -> list[dict]:
    """The mature synthetic cohort: random assignment, then an outcome drawn from the planted rates."""
    rng = random.Random(seed)
    out = []
    for i in range(1, COHORT_N + 1):
        arm = "holdout" if rng.random() < COHORT_HOLDOUT_SHARE else "contacted"
        out.append({"id": f"M-{i:04d}", "arm": arm,
                    "answered": arm == "contacted" and rng.random() < ANSWER_RATE,
                    "paid": rng.random() < PLANTED[arm]})
    return out


def summary(cohort: list[dict]) -> dict:
    """Both rates, the difference in points with its 95% interval, n per arm, and the break-even line."""
    arms = {}
    for arm in ("contacted", "holdout"):
        rows = [r for r in cohort if r["arm"] == arm]
        k = sum(1 for r in rows if r["paid"])
        lo, hi = wilson(k, len(rows))
        arms[arm] = {"n": len(rows), "paid": k, "rate": round(k / len(rows), 4) if rows else None,
                     "low": round(lo, 4), "high": round(hi, 4),
                     "answered": sum(1 for r in rows if r["answered"])}
    c, h = arms["contacted"], arms["holdout"]
    d, lo, hi = newcombe(c["paid"], c["n"], h["paid"], h["n"]) if c["n"] and h["n"] else (0.0, 0.0, 0.0)
    pp = lambda x: round(100 * x, 1)  # noqa: E731
    if pp(lo) > BREAK_EVEN_PP:
        verdict = "above_break_even"
    elif pp(lo) > 0:
        verdict = "positive_not_yet_break_even"
    elif pp(hi) < 0:
        verdict = "harmful"
    else:
        verdict = "not_yet_clear"
    return {"arms": arms, "diff_pp": pp(d), "low_pp": pp(lo), "high_pp": pp(hi), "break_even_pp": BREAK_EVEN_PP,
            "verdict": verdict, "outcome": f"paid recharge within {OUTCOME_DAYS} days", "synthetic": True,
            "planted": {k: round(100 * v) for k, v in PLANTED.items()}, "method": "Newcombe hybrid score (Wilson per arm), 95%"}
