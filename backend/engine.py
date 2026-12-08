"""The learning engine on top of the profile: weighted beliefs per line, groups of lines (strata), campaigns,
and experiments (A/B between call scripts, uplift per group, a bandit that moves calls toward what works).

Pure functions over plain dicts, like profile.py. Every constant has its reason next to it. The experiment cohort is
SYNTHETIC with planted effects, to show the method; it is not a result.
"""

from __future__ import annotations

import hashlib
import math
import random
import statistics
from collections import Counter, defaultdict
from datetime import date

from backend import measure

# ------------------------------------------------------------------------------------------------ constants
#: A statement loses half its weight in 90 days: about three monthly recharge cycles, after which a prepaid
#: customer's situation (travel, money, a new job) has often changed.
HALF_LIFE_DAYS = 90
#: The line's group counts as one call's worth of evidence. One clear answer then makes its reason the leading
#: one (about 55%) without making it certain; two fresh calls that agree reach about 70%.
PRIOR_CALLS = 1.0
#: A listener label below this confidence keeps its (lower) weight but is marked "needs confirmation".
LOW_CONFIDENCE = 0.6
#: Weekly or monthly recharger. The catalogue sells 7-day and 28-day bundles; 10 days sits between them.
WEEKLY_MAX_DAYS = 10
#: Groups with fewer lines than this are not shown (service.MIN_GROUP, the dashboard's privacy floor).
MIN_GROUP = 3
#: A losing script still gets at least this share of calls, so an arm that was unlucky early can come back.
EXPLORE_FLOOR = 0.10
#: Thompson sampling draws: enough that the probability of being best is stable to about 1 point.
BANDIT_DRAWS = 20000
#: Test plan: 5% false alarms (two-sided) and 80% power, the usual defaults for a field experiment.
Z_ALPHA, Z_POWER = 1.959964, 0.841621


def cadence(interval: int | None) -> str:
    return "weekly" if interval and interval <= WEEKLY_MAX_DAYS else "monthly"


def stratum_key(lang: str, interval: int | None) -> str:
    """A group of lines: the call language crossed with how often the line recharges. Never nationality."""
    return f"{lang}·{cadence(interval)}"


def _d(x: str | date) -> date:
    return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


# ------------------------------------------------------------------------------------------------ beliefs per line
FIELDS = ("quiet_reason", "likes", "dislikes", "wants")


def statements(calls: list[dict], today: date) -> list[dict]:
    """Everything customers said on counted calls, oldest first, each with its weight:
    weight = source (customer-stated = 1) x the listener's confidence x 0.5 ** (age / HALF_LIFE_DAYS)."""
    out = []
    for c in sorted(calls, key=lambda c: c["created"]):
        rec = c.get("record") or {}
        conf = rec.get("confidence") or {}
        age = max(0, (today - _d(c["created"])).days)
        decay = 0.5 ** (age / HALF_LIFE_DAYS)
        for field in FIELDS:
            vals = rec.get(field)
            if not vals:
                continue
            for v in (vals if isinstance(vals, list) else [vals]):
                cf = float(conf.get(field, 1.0))
                out.append({"call": c["id"], "when": c["created"][:10], "field": field, "value": v,
                            "confidence": round(cf, 2), "age_days": age, "decay": round(decay, 3),
                            "weight": round(cf * decay, 3), "check": cf < LOW_CONFIDENCE})
    return out


def beliefs(said: list[dict], prior: dict[str, float]) -> dict:
    """What we believe about one line, from its weighted statements and its group's mix of reasons.

    belief(reason) = (weight said for it + PRIOR_CALLS x group share) / (total weight said + PRIOR_CALLS).
    With no call, the belief is the group's mix. A later reason that differs from an earlier one is a conflict:
    shown, never overwritten.
    """
    w = Counter()
    for s in said:
        if s["field"] == "quiet_reason":
            w[s["value"]] += s["weight"]
    total = sum(w.values())
    keys = set(prior) | set(w)
    rows = [{"reason": k, "said": round(w[k], 3), "prior": round(prior.get(k, 0.0), 3),
             "belief": round((w[k] + PRIOR_CALLS * prior.get(k, 0.0)) / (total + PRIOR_CALLS), 3)} for k in keys]
    rows.sort(key=lambda r: -r["belief"])
    reasons = [s for s in said if s["field"] == "quiet_reason"]
    conflicts = [{"earlier": a["value"], "earlier_when": a["when"], "later": b["value"], "later_when": b["when"]}
                 for a, b in zip(reasons, reasons[1:]) if a["value"] != b["value"]]
    aspects: dict[str, dict] = defaultdict(lambda: {"likes": 0.0, "dislikes": 0.0})
    for s in said:
        if s["field"] in ("likes", "dislikes"):
            aspects[s["value"]][s["field"]] += s["weight"]
    feel = [{"aspect": k, "likes": round(v["likes"], 2), "dislikes": round(v["dislikes"], 2),
             "net": round((v["likes"] - v["dislikes"]) / (v["likes"] + v["dislikes"] + PRIOR_CALLS), 2)}
            for k, v in aspects.items()]
    wants = Counter()
    for s in said:
        if s["field"] == "wants":
            wants[s["value"]] += s["weight"]
    return {"reasons": rows[:6], "leading": rows[0]["reason"] if rows and total else None,
            "evidence_weight": round(total, 3), "from_group_only": total == 0, "conflicts": conflicts,
            "aspects": sorted(feel, key=lambda r: r["net"]),
            "wants": [{"want": k, "weight": round(v, 2)} for k, v in wants.most_common()],
            "needs_check": sum(1 for s in said if s["check"]), "statements": said}


# ------------------------------------------------------------------------------------------------ shrinkage
def shrink(raws: list[tuple[float, float]], overall: float) -> list[tuple[float, float]]:
    """Empirical-Bayes partial pooling. raws: (estimate, its sampling variance) per group.

    tau2, the real spread between groups, is the spread of the estimates minus the average noise (method of
    moments, floored so it never goes negative). Each group keeps the share tau2 / (tau2 + its own variance) of its
    own estimate and takes the rest from the overall figure: a small, noisy group leans on the overall, a large
    one on itself. Returns (shrunk estimate, weight on the group's own data).
    """
    if not raws:
        return []
    ests = [e for e, _ in raws]
    spread = statistics.pvariance(ests) if len(ests) > 1 else 0.0
    noise = statistics.fmean(v for _, v in raws)
    tau2 = max(spread - noise, 1e-6)
    out = []
    for e, v in raws:
        k = tau2 / (tau2 + v) if v > 0 else 1.0
        out.append((overall + k * (e - overall), k))
    return out


# ------------------------------------------------------------------------------------------------ experiment cohort
#: The synthetic field experiment: lines that missed a recharge, assigned at random to never-called (holdout) or one
#: of two call scripts. "reason_first" asks why, then the server's action; "offer_first" leads with the bundle.
ARMS = ("holdout", "reason_first", "offer_first")
ARM_SHARE = {"holdout": 1 / 6, "reason_first": 5 / 12, "offer_first": 5 / 12}
#: About a 3-month pilot across segments; sample_size() says a real test needs ~3,800 lines per arm to see break-even.
EXPERIMENT_N = 20000
EXPERIMENT_SEED = 41
#: Group mix and planted rates (paid recharge within 60 days). Weekly rechargers are planted to be hurt by a call,
#: as in the field result where contact pushed some customers out; this lets uplift targeting show its use.
GROUPS = {  # key: (share of lines, holdout rate, reason_first uplift in points, offer_first uplift in points)
    "ur·monthly": (0.22, 0.50, 9.0, 4.0), "bn·monthly": (0.17, 0.49, 8.0, 3.0), "hi·monthly": (0.12, 0.52, 6.0, 3.0),
    "ar·monthly": (0.18, 0.55, 3.0, 1.0), "tl·monthly": (0.08, 0.58, 5.0, 2.0), "en·monthly": (0.07, 0.60, 1.0, 0.0),
    "ar·weekly": (0.09, 0.62, -3.0, -5.0), "hi·weekly": (0.07, 0.60, -2.0, -4.0),
}
ANSWER = 0.62


def build_experiment(seed: int = EXPERIMENT_SEED, n: int = EXPERIMENT_N) -> list[dict]:
    rng = random.Random(seed)
    keys = list(GROUPS)
    out = []
    for i in range(1, n + 1):
        g = rng.choices(keys, [GROUPS[k][0] for k in keys])[0]
        u = rng.random()
        arm = "holdout" if u < ARM_SHARE["holdout"] else ("reason_first" if u < ARM_SHARE["holdout"] + ARM_SHARE["reason_first"]
                                                          else "offer_first")
        _, base, up_a, up_b = GROUPS[g]
        rate = base + {"holdout": 0.0, "reason_first": up_a / 100, "offer_first": up_b / 100}[arm]
        answered = arm != "holdout" and rng.random() < ANSWER
        minutes = round(max(1.0, rng.gauss(2.9 if arm == "reason_first" else 2.1, 0.7)), 1) if answered else 0.0
        out.append({"id": f"X-{i:05d}", "group": g, "arm": arm, "answered": answered, "minutes": minutes,
                    "paid": rng.random() < rate})
    return out


def _rate(rows: list[dict]) -> dict:
    n, k = len(rows), sum(1 for r in rows if r["paid"])
    lo, hi = measure.wilson(k, n)
    return {"n": n, "paid": k, "rate": round(k / n, 4) if n else None, "low": round(lo, 4), "high": round(hi, 4)}


def ab_test(cohort: list[dict]) -> dict:
    """Each script against the never-called group, with Newcombe's interval and the break-even line."""
    arms = {a: _rate([r for r in cohort if r["arm"] == a]) for a in ARMS}
    h = arms["holdout"]
    vs = {}
    for a in ARMS[1:]:
        x = arms[a]
        d, lo, hi = measure.newcombe(x["paid"], x["n"], h["paid"], h["n"])
        verdict = ("above_break_even" if 100 * lo > measure.BREAK_EVEN_PP else "positive_not_yet_break_even"
                   if lo > 0 else "harmful" if hi < 0 else "not_yet_clear")
        answered = [r for r in cohort if r["arm"] == a and r["answered"]]
        vs[a] = {"diff_pp": round(100 * d, 1), "low_pp": round(100 * lo, 1), "high_pp": round(100 * hi, 1),
                 "verdict": verdict, "answered": len(answered),
                 "median_minutes": statistics.median(r["minutes"] for r in answered) if answered else None}
    return {"arms": arms, "vs_holdout": vs, "break_even_pp": measure.BREAK_EVEN_PP,
            "outcome": f"paid recharge within {measure.OUTCOME_DAYS} days", "synthetic": True}


def uplift_by_group(cohort: list[dict], arm: str = "reason_first") -> list[dict]:
    """Uplift of one script over the never-called group, per group, raw and shrunk toward the overall uplift.

    Decision per group: call when the shrunk uplift clears break-even; don't call when it is below zero (the call
    pushes these customers away); otherwise keep testing.
    """
    groups = sorted({r["group"] for r in cohort})
    raws, rows = [], []
    for g in groups:
        a = [r for r in cohort if r["group"] == g and r["arm"] == arm]
        h = [r for r in cohort if r["group"] == g and r["arm"] == "holdout"]
        if len(a) < MIN_GROUP or len(h) < MIN_GROUP:
            continue
        pa, ph = sum(r["paid"] for r in a) / len(a), sum(r["paid"] for r in h) / len(h)
        var = pa * (1 - pa) / len(a) + ph * (1 - ph) / len(h)
        raws.append((pa - ph, var))
        rows.append({"group": g, "called": len(a), "holdout": len(h), "raw_pp": round(100 * (pa - ph), 1),
                     "se_pp": round(100 * math.sqrt(var), 1)})
    all_a = [r for r in cohort if r["arm"] == arm]
    all_h = [r for r in cohort if r["arm"] == "holdout"]
    overall = sum(r["paid"] for r in all_a) / len(all_a) - sum(r["paid"] for r in all_h) / len(all_h)
    for row, (est, k) in zip(rows, shrink(raws, overall)):
        row["shrunk_pp"] = round(100 * est, 1)
        row["own_weight"] = round(k, 2)
        row["decision"] = ("call" if 100 * est > measure.BREAK_EVEN_PP else "dont_call" if est < 0 else "keep_testing")
    return sorted(rows, key=lambda r: -r["shrunk_pp"])


def bandit(cohort: list[dict], seed: int = 7) -> dict:
    """Thompson sampling over the two scripts: each arm's recharge rate is a Beta(1 + paid, 1 + not paid); the
    share of draws in which an arm is best sets its next share of calls, after each arm gets EXPLORE_FLOOR. The
    never-called group keeps its fixed share so the effect stays measurable."""
    rng = random.Random(seed)
    post = {a: (1 + sum(r["paid"] for r in cohort if r["arm"] == a),
                1 + sum(not r["paid"] for r in cohort if r["arm"] == a)) for a in ARMS[1:]}
    wins = Counter()
    for _ in range(BANDIT_DRAWS):
        draws = {a: rng.betavariate(*ab) for a, ab in post.items()}
        wins[max(draws, key=draws.get)] += 1
    p_best = {a: wins[a] / BANDIT_DRAWS for a in post}
    # Each script gets the floor first; the rest is split by the chance of being best.
    rest = 1 - EXPLORE_FLOOR * len(p_best)
    floored = {a: EXPLORE_FLOOR + rest * p for a, p in p_best.items()}
    scale = 1 - ARM_SHARE["holdout"]
    return {"p_best": {a: round(p, 3) for a, p in p_best.items()},
            "next_share": {"holdout": round(ARM_SHARE["holdout"], 3), **{a: round(v * scale, 3) for a, v in floored.items()}},
            "explore_floor": EXPLORE_FLOOR, "draws": BANDIT_DRAWS}


def sample_size(p0: float, effect_pp: float) -> int:
    """Lines per arm to detect an effect of effect_pp points over a base rate p0 (two-sided 5%, power 80%)."""
    p1 = p0 + effect_pp / 100
    num = (Z_ALPHA + Z_POWER) ** 2 * (p0 * (1 - p0) + p1 * (1 - p1))
    return math.ceil(num / (effect_pp / 100) ** 2)


def experiment(cohort: list[dict]) -> dict:
    ab = ab_test(cohort)
    base = ab["arms"]["holdout"]["rate"] or 0.5
    return {"ab": ab, "uplift": uplift_by_group(cohort), "bandit": bandit(cohort),
            "sample_size": {"per_arm": sample_size(base, measure.BREAK_EVEN_PP), "base_rate": base,
                            "effect_pp": measure.BREAK_EVEN_PP,
                            "why": "lines per arm to see the break-even effect: 5% false alarms, 80% power"},
            "n": len(cohort), "synthetic": True, "planted": {k: {"holdout": v[1], "reason_first_pp": v[2],
                                                                 "offer_first_pp": v[3]} for k, v in GROUPS.items()}}


# ------------------------------------------------------------------------------------------------ strata
def strata(lines: list[dict], calls: list[dict], cohort: list[dict]) -> dict:
    """One row per group of lines: size, drift, what calls found (reasons, acceptance, call length) and, from the
    experiment, answer rate and uplift. Rates are shrunk toward the national figure (see shrink)."""
    by: dict[str, dict] = defaultdict(lambda: {"lines": 0, "drifting": 0, "calls": 0, "offered": 0, "accepted": 0,
                                               "reasons": Counter(), "minutes": [], "minutes_yes": []})
    key_of = {}
    for x in lines:
        k = stratum_key(x["lang"], x["rhythm"]["interval"])
        key_of[x["id"]] = k
        g = by[k]
        g["lines"] += 1
        g["drifting"] += x["rhythm"]["status"] in ("missed", "lapsed")
    for c in calls:
        k = key_of.get(c["line_id"])
        if not k:
            continue
        g = by[k]
        g["calls"] += 1
        rec = c.get("record") or {}
        if rec.get("quiet_reason"):
            g["reasons"][rec["quiet_reason"]] += 1
        if c.get("offer_id"):
            g["offered"] += 1
            g["accepted"] += c.get("offer_response") == "accepted"
        m = (rec.get("duration_s") or 0) / 60
        if m:
            g["minutes"].append(m)
            if c.get("offer_response") == "accepted":
                g["minutes_yes"].append(m)
    keep = {k: g for k, g in by.items() if g["lines"] >= MIN_GROUP}
    nat_reasons = Counter()
    for g in keep.values():
        nat_reasons.update(g["reasons"])
    nat_total = sum(nat_reasons.values()) or 1
    nat_accept = (sum(g["accepted"] for g in keep.values()) / max(1, sum(g["offered"] for g in keep.values())))
    acc_keys = [k for k, g in keep.items() if g["offered"]]
    acc_raw = [(keep[k]["accepted"] / keep[k]["offered"],
                max(1e-4, nat_accept * (1 - nat_accept) / keep[k]["offered"])) for k in acc_keys]
    acc_shrunk = dict(zip(acc_keys, shrink(acc_raw, nat_accept)))
    uplift = {r["group"]: r for r in uplift_by_group(cohort)}
    answered = {}
    for k in {r["group"] for r in cohort}:
        called = [r for r in cohort if r["group"] == k and r["arm"] != "holdout"]
        answered[k] = round(sum(r["answered"] for r in called) / len(called), 3) if called else None
    rows = []
    for k, g in keep.items():
        lang, cad = k.split("·")
        top = [{"reason": r, "n": n, "share": round(n / sum(g["reasons"].values()), 2)} for r, n in g["reasons"].most_common(3)]
        acc = acc_shrunk.get(k)
        rows.append({"group": k, "lang": lang, "cadence": cad, "lines": g["lines"], "drifting": g["drifting"],
                     "drift_share": round(g["drifting"] / g["lines"], 3), "calls": g["calls"], "top_reasons": top,
                     "accept_raw": round(g["accepted"] / g["offered"], 3) if g["offered"] else None,
                     "accept": round(acc[0], 3) if acc else None, "accept_own_weight": round(acc[1], 2) if acc else None,
                     "offered": g["offered"],
                     "median_minutes": round(statistics.median(g["minutes"]), 1) if g["minutes"] else None,
                     "median_minutes_yes": round(statistics.median(g["minutes_yes"]), 1) if g["minutes_yes"] else None,
                     "answer_rate": answered.get(k), "uplift": uplift.get(k)})
    rows.sort(key=lambda r: -r["lines"])
    return {"rows": rows, "hidden": len(by) - len(keep), "national": {
        "reasons": {r: round(n / nat_total, 3) for r, n in nat_reasons.items()}, "accept": round(nat_accept, 3)}}


def reason_prior(strata_out: dict, key: str) -> dict[str, float]:
    """A group's mix of reasons for going quiet, shrunk toward the national mix by its number of reasons heard
    (a group with few answers looks like the nation; one with many looks like itself)."""
    nat = strata_out["national"]["reasons"]
    row = next((r for r in strata_out["rows"] if r["group"] == key), None)
    if not row or not row["top_reasons"]:
        return nat
    n = sum(t["n"] for t in row["top_reasons"])
    own = {t["reason"]: t["n"] / n for t in row["top_reasons"]}
    k = n / (n + 10)  # 10 answers: the group and the nation weigh equally (same reading as PRIOR_CALLS, at group scale)
    keys = set(nat) | set(own)
    return {r: round(k * own.get(r, 0) + (1 - k) * nat.get(r, 0), 3) for r in keys}


# ------------------------------------------------------------------------------------------------ campaigns
def arm_for(line_id: str, campaign: str, shares: dict[str, float]) -> str:
    """Stable random assignment: the same line in the same campaign always lands in the same arm."""
    u = int(hashlib.sha256(f"{campaign}:{line_id}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    acc = 0.0
    for arm, s in shares.items():
        acc += s
        if u < acc:
            return arm
    return list(shares)[-1]


def campaign_plan(views: list[dict], rule: dict, uplift_rows: list[dict], shares: dict[str, float]) -> dict:
    """Who a campaign would call. rule: {"status": [...], "langs": [...], "cadence": "weekly"|"monthly"|None,
    "use_uplift": bool}. Every matched line still passes the contact decision; lines in the comparison group are
    the holdout; the rest are split between scripts by `shares` (the bandit's next shares)."""
    name = rule.get("name") or "campaign"
    matched = [v for v in views
               if (not rule.get("status") or v["rhythm"]["status"] in rule["status"])
               and (not rule.get("langs") or v["lang"] in rule["langs"])
               and (not rule.get("cadence") or cadence(v["rhythm"]["interval"]) == rule["cadence"])]
    skip_groups = {r["group"] for r in uplift_rows if r["decision"] == "dont_call"} if rule.get("use_uplift") else set()
    reasons = Counter()
    arms = Counter()
    skipped_by_uplift = 0
    for v in matched:
        d = v["decision"]
        reasons[(d["decision"], d["code"])] += 1
        if d["code"] == "holdout":
            arms["holdout"] += 1
            continue
        if d["decision"] != "call":
            continue
        if stratum_key(v["lang"], v["rhythm"]["interval"]) in skip_groups:
            skipped_by_uplift += 1
            continue
        call_shares = {a: s for a, s in shares.items() if a != "holdout"}
        tot = sum(call_shares.values())
        arms[arm_for(v["id"], name, {a: s / tot for a, s in call_shares.items()})] += 1
    calls = sum(n for a, n in arms.items() if a != "holdout")
    per_call = measure.CALL_MINUTES * measure.AI_COST_SAR_PER_MIN
    cost = round(calls * per_call, 2)
    return {"rule": rule, "matched": len(matched), "calls": calls, "arms": dict(arms),
            "decisions": [{"decision": d, "code": c, "n": n} for (d, c), n in reasons.most_common()],
            "skipped_by_uplift": skipped_by_uplift, "skip_groups": sorted(skip_groups),
            "cost_sar": cost, "cost_basis": f"{calls} calls x SAR {per_call:.2f} (every call answered, upper bound)",
            "saves_to_break_even": math.ceil(cost / measure.SAVE_VALUE_SAR) if cost else 0,
            "save_value_sar": measure.SAVE_VALUE_SAR}
