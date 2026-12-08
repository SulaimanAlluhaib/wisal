"""Every formula in Wisal, as pure functions over plain dicts. Start here for any "how is X computed" question.

A line's profile is built from three things the operator already has: its recharge dates, its usage per
recharge cycle, and the countries it calls. The calls add a fourth: what the customer said (learned).
"""

from __future__ import annotations

import statistics
from datetime import date, timedelta

from backend import catalog
from shared.domain import COUNTRIES

DUE_WINDOW_DAYS = 3  # "about to recharge": the expected date is at most this many days away
GRACE_DAYS = 2  # a recharge this many days late is still on time
LAPSED_DAYS = 30  # this long past the expected date the line is lapsed, not just late
#: The three ways a prepaid customer drifts away, as the Telethon 3.1 brief names them: recharging less, using
#: another SIM more, not recharging (the last is `rhythm`). A gap this many days longer than the line's usual one is
#: "recharging less often": one more day than the 2-day regularity tolerance above.
GAP_GROWTH_DAYS = GRACE_DAYS + 1
#: A fall this large in the latest cycle against the earlier ones counts as drift: twice the 15% cycle-to-cycle
#: spread of normal use (the seed draws use with sd 15%), so ordinary noise rarely trips it. Set from pilot data.
DRIFT_DROP = 0.30
#: Incoming calls that fall by less than this (one spread) still "hold": the customer keeps answering this number.
HOLD_DROP = 0.15
MIN_SAVING_SAR = 5  # a cheaper bundle must save at least this much a month to be worth a call
HEADROOM = 1.15  # a bundle "covers" a need when it has 15% more than the average use


def _d(x: str | date) -> date:
    return x if isinstance(x, date) else date.fromisoformat(x)


# ------------------------------------------------------------------------------------------------ rhythm
def rhythm(recharges: list[str], today: date) -> dict:
    """Recharge rhythm: the median gap between recharges, how regular it is, and the expected next date."""
    days = sorted(_d(r) for r in recharges)
    if not days:
        return {"interval": None, "regularity": 0.0, "last": None, "expected": None, "days_to": None,
                "status": "unknown", "recharges": 0}
    gaps = [(b - a).days for a, b in zip(days, days[1:])]
    interval = int(statistics.median(gaps)) if gaps else 28
    regular = sum(1 for g in gaps if abs(g - interval) <= 2) / len(gaps) if gaps else 0.0
    expected = days[-1] + timedelta(days=interval)
    days_to = (expected - today).days
    if days_to < -LAPSED_DAYS:
        status = "lapsed"
    elif days_to < -GRACE_DAYS:
        status = "missed"
    elif days_to <= DUE_WINDOW_DAYS:
        status = "due"
    else:
        status = "ok"
    return {"interval": interval, "regularity": round(regular, 2), "last": days[-1].isoformat(),
            "expected": expected.isoformat(), "days_to": days_to, "status": status, "recharges": len(days)}


def drift(recharges: list[str], cycles: list[dict]) -> dict:
    """Early drift signs before a recharge is missed: recharging less often, using the line less, and calling out
    from another SIM (outgoing calls fall while incoming calls hold). Compares the latest cycle with the earlier ones;
    cycles are oldest first."""
    signs: list[str] = []
    days = sorted(_d(r) for r in recharges)
    gaps = [(b - a).days for a, b in zip(days, days[1:])]
    growth = gaps[-1] - int(statistics.median(gaps[:-1])) if len(gaps) >= 3 else 0
    if growth >= GAP_GROWTH_DAYS:
        signs.append("recharging_less")

    def drop(key: str) -> float:
        before = sum(c.get(key, 0) for c in cycles[:-1]) / (len(cycles) - 1)
        return round(1 - cycles[-1].get(key, 0) / before, 2) if before else 0.0

    use_drop = out_drop = in_drop = 0.0
    if len(cycles) >= 2:
        use_drop = min(drop("data_gb"), drop("local_min"))  # both fell: less use overall, not one habit shifting
        out_drop, in_drop = drop("out_calls"), drop("in_calls")
        if use_drop >= DRIFT_DROP:
            signs.append("using_less")
        if out_drop >= DRIFT_DROP and in_drop < HOLD_DROP:
            signs.append("second_sim")
    return {"signs": signs, "gap_growth": growth, "use_drop": use_drop, "out_drop": out_drop, "in_drop": in_drop}


# ------------------------------------------------------------------------------------------------- usage
def usage(cycles: list[dict]) -> dict:
    """Average use per recharge cycle over the cycles given (the last three, by the seed)."""
    if not cycles:
        return {"data_gb": 0.0, "local_min": 0, "intl_min": 0, "intl_by_country": {}, "out_share": 0.0,
                "extra_spend": 0.0, "data_ran_out": 0.0, "cycles": 0}
    n = len(cycles)
    by_country: dict[str, float] = {}
    for c in cycles:
        for k, v in c.get("intl_by_country", {}).items():
            by_country[k] = by_country.get(k, 0) + v / n
    out_calls = sum(c.get("out_calls", 0) for c in cycles)
    in_calls = sum(c.get("in_calls", 0) for c in cycles)
    return {
        "data_gb": round(sum(c["data_gb"] for c in cycles) / n, 1),
        "local_min": round(sum(c["local_min"] for c in cycles) / n),
        "intl_min": round(sum(by_country.values())),
        "intl_by_country": {k: round(v) for k, v in sorted(by_country.items(), key=lambda kv: -kv[1])},
        "out_share": round(out_calls / (out_calls + in_calls), 2) if out_calls + in_calls else 0.0,
        "extra_spend": round(sum(c.get("extra_spend", 0) for c in cycles) / n, 1),
        "data_ran_out": round(sum(1 for c in cycles if c.get("data_ran_out")) / n, 2),
        "cycles": n,
    }


def language_guess(intl_by_country: dict[str, float]) -> dict:
    """The first call's language, guessed from the country called most. Only a starting point: the customer
    confirms or changes it in the call's first sentence, and the confirmed language replaces this guess."""
    total = sum(intl_by_country.values())
    if not total:
        return {"lang": "ar", "basis": None, "share": 0.0}
    top = max(intl_by_country, key=intl_by_country.get)
    return {"lang": COUNTRIES.get(top, {}).get("lang", "en"), "basis": top,
            "share": round(intl_by_country[top] / total, 2)}


# ------------------------------------------------------------------------------------------------- fit
def monthly_cost(bundle: dict, use: dict) -> dict:
    """What this line would pay over 28 days on this bundle, including what spills over it at the
    out-of-bundle rates. A weekly bundle is bought four times."""
    buys = 28 / bundle["days"]
    data_cap = bundle["data_gb"] * buys
    local_cap = bundle["local_min"] * buys
    covered = set(bundle["intl_countries"])
    intl_in = sum(v for k, v in use["intl_by_country"].items() if k in covered)
    intl_out = sum(v for k, v in use["intl_by_country"].items() if k not in covered)
    intl_over = max(0.0, intl_in - bundle["intl_min"] * buys) + intl_out
    extra = (max(0.0, use["data_gb"] - data_cap) * catalog.EXTRA_DATA_PER_GB
             + max(0.0, use["local_min"] - local_cap) * catalog.EXTRA_LOCAL_PER_MIN
             + intl_over * catalog.EXTRA_INTL_PER_MIN)
    return {"bundle": round(bundle["price"] * buys, 1), "extra": round(extra, 1),
            "total": round(bundle["price"] * buys + extra, 1),
            "covers_data": data_cap >= use["data_gb"] * HEADROOM or bundle["data_gb"] >= catalog.UNLIMITED,
            "covers_intl": intl_over == 0}


def _meets(bundle: dict, current: dict, use: dict, wants: dict[str, int], countries: dict[str, int]) -> bool:
    """Does the bundle give what the customer SAID they want? Stated wants are hard requirements."""
    cost = monthly_cost(bundle, use)
    if wants.get("more_data") and not (bundle["data_gb"] > current["data_gb"] and cost["covers_data"]):
        return False
    if wants.get("more_intl") and not (bundle["intl_min"] > current["intl_min"]):
        return False
    if wants.get("more_local") and not (bundle["local_min"] > current["local_min"]):
        return False
    if wants.get("cheaper") and not (cost["total"] < monthly_cost(current, use)["total"]):
        return False
    if wants.get("social") and not bundle["social"]:
        return False
    if wants.get("longer_validity") and not (bundle["days"] > current["days"]):
        return False
    if wants.get("shorter_validity") and not (bundle["days"] < current["days"]):
        return False
    if any(c not in bundle["intl_countries"] for c in countries):
        return False
    return True


def best_offer(current_id: str, use: dict, learned: dict | None = None) -> dict:
    """The catalogue bundle that fits this line best, or none.

    Fit = the lowest 28-day total (bundle price plus everything that spills over it) among the bundles that
    also give whatever the customer has said they want. Offered only when it is a real improvement: it saves
    at least MIN_SAVING_SAR a month, or it gives something they asked for that the current bundle does not.
    Never a discount: the price is the catalogue price.
    """
    learned = learned or {}
    wants = {k: v for k, v in learned.get("wants", {}).items() if v > 0}
    countries = {k: v for k, v in learned.get("want_countries", {}).items() if v > 0}
    current = catalog.BY_ID[current_id]
    now = monthly_cost(current, use)
    candidates = []
    for b in catalog.BUNDLES:
        if b["id"] == current_id or not _meets(b, current, use, wants, countries):
            continue
        cost = monthly_cost(b, use)
        candidates.append((cost["total"], b["price"], b, cost))
    if not candidates:
        return {"bundle_id": None, "why": "no_better_fit", "current_cost": now}
    total, _price, b, cost = min(candidates, key=lambda t: (t[0], t[1]))
    saving = round(now["total"] - total, 1)
    asked = bool(wants or countries)
    if saving < MIN_SAVING_SAR and not asked:
        return {"bundle_id": None, "why": "current_fits", "current_cost": now}
    reasons = []
    if now["extra"] > 0 and cost["extra"] < now["extra"]:
        reasons.append("covers_overflow")
    if saving >= MIN_SAVING_SAR:
        reasons.append("saves_money")
    if asked:
        reasons.append("what_they_asked")
    return {"bundle_id": b["id"], "why": reasons or ["what_they_asked"], "current_cost": now, "new_cost": cost,
            "saving": saving, "text": catalog.describe(b)}


# ----------------------------------------------------------------------------------------------- learning
def empty_learned() -> dict:
    return {"likes": {}, "dislikes": {}, "wants": {}, "want_countries": {}, "quiet_reasons": {}, "calls": 0}


def learn(learned: dict | None, record: dict) -> dict:
    """Fold one call's record into the line's profile. Each call adds counts; nothing is overwritten, so one
    call never erases what earlier calls said, and a later call that says the opposite is visible as such."""
    out = {k: dict(v) if isinstance(v, dict) else v for k, v in (learned or empty_learned()).items()}
    for key in ("likes", "dislikes", "wants"):
        for item in record.get(key, []):
            out[key][item] = out[key].get(item, 0) + 1
    for c in record.get("want_countries", []):
        out["want_countries"][c] = out["want_countries"].get(c, 0) + 1
    if record.get("quiet_reason"):
        out["quiet_reasons"][record["quiet_reason"]] = out["quiet_reasons"].get(record["quiet_reason"], 0) + 1
    out["calls"] = out.get("calls", 0) + 1
    return out


def call_kind(status: str) -> str | None:
    """Which call a line is due, if any."""
    return {"due": "pre_recharge", "missed": "missed_recharge"}.get(status)


# ------------------------------------------------------------------------------------------------ action
#: quiet reasons that go to the care team: a network or service problem is not fixed by selling anything.
CARE_REASONS = ("coverage", "service")
#: quiet reasons where a bundle is offered only if it really saves money (they already found a cheaper way).
SAVING_ONLY_REASONS = ("other_operator", "second_sim")


def pauses_this_year(line: dict, today: date | None = None) -> int:
    """Pauses taken in the 365 days before today (all of them if today is not given)."""
    out = 0
    for p in line.get("pauses") or []:
        if today is None or 0 <= (today - _d(p)).days < 365:
            out += 1
    return out


def pause_fits(line: dict, today: date | None = None) -> bool:
    """Pause 30 is allowed at most PAUSE['max_per_year'] times a year."""
    return pauses_this_year(line, today) < catalog.PAUSE["max_per_year"]


def next_action(line: dict, learned: dict | None = None, quiet_reason: str | None = None,
                today: date | None = None) -> dict:
    """What the server offers this line next. The voice model never chooses; it is told this.

    travel -> Pause 30 (keep the number); coverage / service -> the care team, no sales; money -> Pause 30 if
    the line may still pause this year, else nothing; forgot -> nothing (the call itself was the reminder);
    another operator / second SIM -> a bundle only if it really saves money; anything else (price, bundle fit,
    wants more minutes or data, no reason given) -> the best-fitting bundle, if there is one. Never a discount.
    """
    use = usage(line.get("cycles") or [])
    offer = best_offer(line["bundle_id"], use, learned)

    def act(kind: str, why: str, **extra) -> dict:
        a = catalog.ACTION_BY_ID[kind]
        return {"action": kind, "why": why, "name": a["name"], "text": a["text"], "bundle_id": None, **extra}

    def bundle_or_none(why: str) -> dict:
        if offer["bundle_id"]:
            return act("bundle", why, bundle_id=offer["bundle_id"], name=catalog.BY_ID[offer["bundle_id"]]["name"],
                       text=offer["text"], offer=offer)
        return act("none", offer["why"])

    issue = line.get("open_issue")
    if issue and not quiet_reason:  # an open coverage / service ticket: the care team, never a sale
        return act("care", issue.get("type") or "service")
    if quiet_reason == "travel":
        return act("pause", "travel") if pause_fits(line, today) else act("none", "pause_limit_reached")
    if quiet_reason in CARE_REASONS:
        return act("care", quiet_reason)
    if quiet_reason == "money":
        return act("pause", "money") if pause_fits(line, today) else act("none", "pause_limit_reached")
    if quiet_reason == "forgot":
        return act("none", "forgot")
    if quiet_reason in SAVING_ONLY_REASONS:
        if offer["bundle_id"] and "saves_money" in offer["why"]:
            return bundle_or_none(quiet_reason)
        return act("none", "no_real_saving")
    return bundle_or_none(quiet_reason or "fit")


# ------------------------------------------------------------------------------------------------ contact
RECENT_CONTACT_DAYS = 14  # at most one call every 14 days
#: How each decision code reads as a rule in the decision trace.
RULE_NAMES = {"no_consent": "Consent to calls", "opted_out": "Not opted out", "left_country": "Still in the country", "holdout": "Not in the comparison group",
              "open_issue": "No open service issue", "paused": "Not paused", "recent": "No contact in 14 days",
              "little_history": "Enough history", "missed": "Recharge rhythm: missed, ask what changed",
              "lapsed": "Recharge rhythm: not lapsed", "improvement": "A better bundle fits, recharge due",
              "not_due": "Recharge due", "settled": "A call would help"}
MIN_RECHARGES = 3  # fewer recharges than this: too little history to know the line's rhythm

#: What one prepaid line is worth per 4-week cycle, SAR, for revenue figures over the base. The cheapest prepaid
#: bundle with data costs SAR 34.5 per 4 weeks (VAT included) at both stc (sawa basic) and Mobily (Prepaid 30),
#: on their own price pages, read 8 Dec 2026. A floor: a line that recharges pays at least this. No operator
#: publishes prepaid ARPU, so this is the strongest number we can prove. Per-line spend in the synthetic base is
#: used only to pick offers and the call order, never for a total.
LINE_VALUE_SAR = 34.5

#: Daily voice capacity, the volume constraint every decisioning tool has: no operator calls everyone eligible
#: on one day. Capacity = concurrent AI call channels x calling hours x calls per channel-hour. 300 channels and
#: 8 calling hours are planning assumptions to set from the pilot; a call lasts measure.CALL_MINUTES.
CALL_CHANNELS = 300
CALL_HOURS = 8


def daily_capacity(call_minutes: int) -> int:
    """How many calls the AI agent can place in one day."""
    return CALL_CHANNELS * CALL_HOURS * 60 // call_minutes


def priority(code: str, spend: float) -> tuple[int, float]:
    """Rank among lines the contact policy lets through: an overdue line first (it is already slipping), then
    the 28-day spend at stake. Higher sorts first."""
    return (1 if code == "missed" else 0, spend)


def prioritise(candidates: list[dict], capacity: int) -> tuple[list[dict], list[dict]]:
    """Split call candidates ({code, spend, ...}) into today's calls and the queue, by priority."""
    ranked = sorted(candidates, key=lambda c: priority(c["code"], c["spend"]), reverse=True)
    return ranked[:capacity], ranked[capacity:]


def contact_decision(line: dict, today: date, last_contact: str | None = None) -> dict:
    """Before any call: call, dont_call or route_to_care, with a reason a person can read and the evidence.

    In order: consent, opt-out, comparison group, an open service issue (the care team first, no sales call),
    a pause in force, a contact in the last 14 days, too little history; then the rhythm. A missed recharge is
    called. A line due to recharge is called only when best_offer finds a real improvement; a regular line whose
    bundle already fits is left alone: calling may push a settled customer away.
    """
    checks: list[dict] = []  # every rule checked, in order, with whether it let the line through

    def ok(rule: str, detail: str) -> None:
        checks.append({"rule": rule, "passed": True, "detail": detail})

    def out(decision: str, code: str, reason: str, *evidence: str) -> dict:
        if decision != "call" or code not in ("missed", "improvement"):
            checks.append({"rule": RULE_NAMES.get(code, code), "passed": False, "detail": reason})
        else:
            checks.append({"rule": RULE_NAMES[code], "passed": True, "detail": reason})
        return {"decision": decision, "code": code, "reason": reason, "evidence": list(evidence), "checks": checks}

    if not line.get("consent_calls"):
        return out("dont_call", "no_consent", "No consent on record for calls.", "consent to calls: no")
    ok("Consent to calls", "express consent on record")
    if line.get("opted_out"):
        return out("dont_call", "opted_out", "The customer asked not to be called.", "opted out: yes")
    ok("Not opted out", "no request to stop calls")
    kyc = line.get("kyc") or {}
    if kyc.get("exit") == "final":
        return out("dont_call", "left_country", "Left on a final exit visa: the line is gone, not lost to a "
                   "competitor. No call.", f"final exit recorded {kyc.get('exit_date', '?')}")
    if kyc.get("residency_expiry") and _d(kyc["residency_expiry"]) < today:
        return out("dont_call", "left_country", "Residency expired: the customer may have left. No call.",
                   f"residency expired {kyc['residency_expiry']}")
    ok("Still in the country", "residency valid, no final exit" if kyc else "no identity record")
    if line.get("holdout"):
        return out("dont_call", "holdout", "Comparison group: never called, so the effect of calling can be measured.",
                   "assigned to the comparison group at random")
    ok("Not in the comparison group", "assigned to the called group at random")
    issue = line.get("open_issue")
    if issue:
        return out("route_to_care", "open_issue",
                   f"Open {issue.get('type', 'service')} issue: the care team handles it first. No sales call.",
                   f"{issue.get('type', 'service')} issue opened {issue.get('opened', '?')}"
                   + (f" (ref {issue['ref']})" if issue.get("ref") else "")
                   + (f" from call {issue['source']}" if issue.get("source") else ""))
    ok("No open service issue", "no coverage or service ticket open")
    if line.get("paused_until") and _d(line["paused_until"]) >= today:
        return out("dont_call", "paused", f"Line paused at the customer's request until {line['paused_until']}.",
                   f"Pause 30 until {line['paused_until']}")
    ok("Not paused", "no Pause 30 in force")
    if last_contact:
        ago = (today - _d(last_contact[:10])).days
        if ago <= RECENT_CONTACT_DAYS:
            return out("dont_call", "recent", f"Contacted {max(ago, 0)} days ago: at most one call every "
                       f"{RECENT_CONTACT_DAYS} days.", f"last call {last_contact[:10]}")
    ok("No contact in 14 days", f"last call {last_contact[:10]}" if last_contact else "never called")
    r = rhythm(line.get("recharges") or [], today)
    if r["recharges"] < MIN_RECHARGES:
        return out("dont_call", "little_history", f"Only {r['recharges']} recharges: too little history to know "
                   "the line's rhythm.", f"recharges on record: {r['recharges']}")
    ok("Enough history", f"{r['recharges']} recharges on record")
    seen = (f"recharges every {r['interval']} days ({round(100 * r['regularity'])}% within 2 days), "
            f"expected {r['expected']}")
    if r["status"] == "missed":
        return out("call", "missed", f"Missed the expected recharge by {-r['days_to']} days: ask what changed.", seen)
    if r["status"] == "lapsed":
        return out("dont_call", "lapsed", f"No recharge for {-r['days_to']} days past the expected date: lapsed.",
                   seen)
    offer = best_offer(line["bundle_id"], usage(line.get("cycles") or []), line.get("learned"))
    now = catalog.BY_ID[line["bundle_id"]]["name"]
    if offer["bundle_id"]:
        better = (f"{catalog.BY_ID[offer['bundle_id']]['name']} costs {offer['new_cost']['total']} SAR a month "
                  f"against {offer['current_cost']['total']} SAR now")
        if r["status"] == "due":
            return out("call", "improvement", f"Recharge due in {r['days_to']} days and a better bundle fits.",
                       seen, better)
        return out("dont_call", "not_due", "On rhythm: the call comes a few days before the next recharge.",
                   seen, better)
    fits = (f"{now} already fits: no bundle saves {MIN_SAVING_SAR}+ SAR a month"
            if offer["why"] == "current_fits" else f"no bundle fits better than {now}")
    return out("dont_call", "settled", "Regular line whose bundle already fits: calling may push a settled "
               "customer away.", seen, fits)
