"""Builds every API response from the database, and applies what the call agent reports."""

from __future__ import annotations

import logging
import uuid
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from backend import catalog, db, engine, measure, profile
from backend.seed import today
from shared import clock
from shared.domain import (ACTION_TYPES, ASPECTS, CALL_KINDS, CONTACT_REASONS, COUNTRIES, DECISIONS, LANGUAGES,
                           QUIET_REASONS, REGIONS, WANTS)
from shared.settings import get_settings


#: Lines kept for the stage: test presets never pick them by language.
STAGE_LINES = ("L-0001", "L-0002", "L-0003", "L-0004", "L-0005", "L-0006", "L-0007")


class Refused(Exception):
    """A call the rules do not allow. The message is shown to the operator as is."""


def _today() -> date:
    return date.fromisoformat(db.kv_get("today")) if db.kv_get("today") else today()


# ------------------------------------------------------------------------------------------------ lines
def _is_contact(c: dict) -> bool:
    """A call that reached the customer and counts: ended, and seeded or with something the customer said."""
    return (c["status"] == "ended" and not is_uncounted(c)
            and (c["seeded"] or any(t.get("who") == "person" for t in c["turns"])))


def last_contacts() -> dict[str, str]:
    """The latest contact per line, for the 14-day rule, from one read of every call."""
    out: dict[str, str] = {}
    for c in db.all_calls():
        if _is_contact(c):
            out[c["line_id"]] = max(out.get(c["line_id"], ""), c["created"])
    return out


def decision_for(line: dict, last: dict[str, str] | None = None) -> dict:
    if last is None:
        last = {}
        for c in db.calls_for(line["id"]):
            if _is_contact(c):
                last[line["id"]] = max(last.get(line["id"], ""), c["created"])
    return profile.contact_decision(line, _today(), last.get(line["id"]))


def line_view(line: dict, *, full: bool = True, last: dict[str, str] | None = None) -> dict:
    t = _today()
    r = profile.rhythm(line["recharges"], t)
    use = profile.usage(line["cycles"])
    guess = profile.language_guess(use["intl_by_country"])
    lang = line.get("language_confirmed") or guess["lang"]
    out = {
        "id": line["id"], "name": line["name"], "area": line["area"], "region": line.get("region", "riyadh"),
        "number_tail": line["number_tail"], "extra_spend": round(profile.monthly_cost(catalog.BY_ID[line["bundle_id"]], use)["extra"]),
        "bundle": catalog.BY_ID[line["bundle_id"]], "rhythm": r, "lang": lang,
        "lang_confirmed": bool(line.get("language_confirmed")), "lang_guess": guess,
        "consent_calls": line["consent_calls"], "holdout": line["holdout"], "opted_out": line.get("opted_out", False),
        "pending_bundle": line.get("pending_bundle"), "due_call": profile.call_kind(r["status"]),
        "decision": decision_for(line, last), "drift": profile.drift(line["recharges"], line["cycles"]),
    }
    if full:
        offer = profile.best_offer(line["bundle_id"], use, line.get("learned"))
        history = db.calls_for(line["id"])
        last_reason = next((c["record"].get("quiet_reason") for c in history
                            if c["record"].get("quiet_reason") and not is_uncounted(c)), None)
        action = profile.next_action(line, line.get("learned"), last_reason, t)
        out.update({
            "action": {k: v for k, v in action.items() if k != "offer"}, "last_quiet_reason": last_reason,
            "paused_until": line.get("paused_until"), "open_issue": line.get("open_issue"),
            "recharges": line["recharges"], "usage": use, "cost": profile.monthly_cost(catalog.BY_ID[line["bundle_id"]], use), "offer": offer,
            "offer_bundle": catalog.BY_ID.get(offer["bundle_id"]) if offer["bundle_id"] else None,
            "learned": line.get("learned") or profile.empty_learned(),
            "facts": facts(line, {**out, "usage": use, "cost": profile.monthly_cost(catalog.BY_ID[line["bundle_id"]], use)},
                           history),
            "calls": [{**{k: c[k] for k in ("id", "kind", "lang", "status", "created", "offer_id", "offer_response",
                                         "kept")}, "test": bool(c["record"].get("test"))}
                      | {"summary_ar": c["record"].get("summary_ar", "")} for c in history],
            "can_call": out["decision"]["decision"] == "call",
        })
        out.update(engine_view(line, out, history, use, t))
    return out


def engine_view(line: dict, view: dict, history: list[dict], use: dict, t: date) -> dict:
    """What the engine adds to one line: its group, the 28-day cost of every bundle for it, and what we believe
    from its calls, weighted and pulled toward its group (backend/engine.py)."""
    key = engine.stratum_key(view["lang"], view["rhythm"]["interval"])
    st = engine_state()["strata"]
    counted = [c for c in history if c["status"] == "ended" and not is_uncounted(c)]
    said = engine.statements(counted, t)
    costs = []
    for b in catalog.BUNDLES:
        mc = profile.monthly_cost(b, use)
        costs.append({"id": b["id"], "name": b["name"], "price": b["price"], "days": b["days"], "bundle": mc["bundle"],
                      "extra": mc["extra"], "total": mc["total"], "current": b["id"] == line["bundle_id"],
                      "best": b["id"] == (view.get("offer") or {}).get("bundle_id")})
    costs.sort(key=lambda c: c["total"])
    return {"stratum": {"key": key, "row": next((r for r in st["rows"] if r["group"] == key), None)},
            "beliefs": engine.beliefs(said, engine.reason_prior(st, key)), "bundle_costs": costs}


_ENGINE: dict = {}


def engine_state() -> dict:
    """Strata and the experiment, rebuilt only when a call ends or the world is reset (keyed on the calls)."""
    calls = db.all_calls()
    stamp = (len(calls), max((c["ended"] or c["created"] for c in calls), default=""), db.kv_get("today"))
    if _ENGINE.get("stamp") == stamp:
        return _ENGINE["data"]
    last = last_contacts()
    views = [line_view(x, full=False, last=last) for x in db.all_lines()]
    counted = [c for c in calls if c["status"] == "ended" and not is_uncounted(c)]
    cohort = db.kv_get("experiment") or engine.build_experiment()
    exp = engine.experiment(cohort)
    data = {"strata": engine.strata(views, counted, cohort), "experiment": exp, "views": views}
    _ENGINE.update(stamp=stamp, data=data)
    return data


def engine_page() -> dict:
    st = engine_state()
    exp = st["experiment"]
    return {"strata": st["strata"], "experiment": exp, "today": _today().isoformat(),
            "constants": [
                {"name": "Half-life of a statement", "value": f"{engine.HALF_LIFE_DAYS} days",
                 "why": "about three monthly recharge cycles; a prepaid customer's situation often changes by then"},
                {"name": "Weight of the group in a line's belief", "value": f"{engine.PRIOR_CALLS:g} call",
                 "why": "one clear answer leads (about 55%) but is not certain; two fresh answers that agree reach about 70%"},
                {"name": "Needs confirmation below", "value": f"{engine.LOW_CONFIDENCE:.0%} listener confidence",
                 "why": "kept at its lower weight, marked for a person to check"},
                {"name": "Pull toward the national figure", "value": "estimated from the data",
                 "why": "each group keeps tau² / (tau² + its noise) of its own figure (empirical Bayes)"},
                {"name": "Least share for a losing script", "value": f"{engine.EXPLORE_FLOOR:.0%} of the called lines",
                 "why": "so an arm that was unlucky early can still come back"},
                {"name": "Break-even", "value": f"+{measure.BREAK_EVEN_PP} points",
                 "why": "SAR 2.25 a call / SAR 70 a saved customer (team model)"}]}


def campaign(rule: dict) -> dict:
    st = engine_state()
    shares = st["experiment"]["bandit"]["next_share"] if rule.get("use_bandit") else engine.ARM_SHARE
    return engine.campaign_plan(st["views"], rule, st["experiment"]["uplift"], shares)


def facts(line: dict, view: dict, history: list[dict]) -> list[dict]:
    """Every fact on the profile, labelled by how we know it: observed (recharge and usage data), guessed (the
    language guess), or customer-stated (said on a call, with the call it came from)."""
    r, use = view["rhythm"], view["usage"]
    out = [
        {"fact": "Recharge rhythm", "value": f"every {r['interval']} days, {round(100 * r['regularity'])}% within 2 days",
         "source": "observed", "basis": f"{r['recharges']} recharges on record"},
        {"fact": "Expected recharge", "value": f"{r['expected']} ({r['days_to']:+d} days)", "source": "observed",
         "basis": f"last recharge {r['last']} + {r['interval']} days"},
        {"fact": "Use per month", "value": f"{use['data_gb']} GB, {use['local_min']} local min, {use['intl_min']} intl min",
         "source": "observed", "basis": f"average of the last {use['cycles']} cycles"},
        {"fact": "Pays outside the bundle", "value": f"{view['cost']['extra']} SAR a month", "source": "observed",
         "basis": f"usage priced at the out-of-bundle rates on {view['bundle']['name']}"},
    ]
    if view["lang_confirmed"]:
        first = next((c for c in reversed(history) if c["record"].get("language_confirmed") and not is_uncounted(c)), None)
        out.append({"fact": "Call language", "value": LANGUAGES[view["lang"]]["name"], "source": "customer_stated",
                    "basis": "confirmed at the start of a call", "call": first["id"] if first else None,
                    "when": first["created"][:10] if first else None})
    else:
        g = view["lang_guess"]
        out.append({"fact": "Call language", "value": LANGUAGES[view["lang"]]["name"], "source": "guessed",
                    "basis": f"most calls go to {COUNTRIES[g['basis']]['name']} ({round(100 * g['share'])}%)"
                    if g["basis"] else "default"})
    for c in history:
        rec = c["record"]
        if is_uncounted(c) or c["status"] != "ended":
            continue
        said = ([("Likes", ASPECTS[k]["en"]) for k in rec.get("likes", []) if k in ASPECTS]
                + [("Dislikes", ASPECTS[k]["en"]) for k in rec.get("dislikes", []) if k in ASPECTS]
                + [("Wants", WANTS[k]["en"]) for k in rec.get("wants", []) if k in WANTS]
                + ([("Why they went quiet", QUIET_REASONS[rec["quiet_reason"]]["en"])]
                   if rec.get("quiet_reason") in QUIET_REASONS else [])
                + [("Would buy (nobody sells it)", u.get("text_ar") or WANTS[u["want"]]["en"]) for u in rec.get("unmet", [])]
                + ([("Answer to the offer", f"{c['offer_response']}: {catalog.BY_ID.get(c['offer_id'], catalog.ACTION_BY_ID.get(c['offer_id'], {})).get('name', c['offer_id'])}")]
                   if c["offer_id"] and c["offer_response"] != "not_offered" else []))
        for fact, value in said:
            out.append({"fact": fact, "value": value, "source": "customer_stated", "basis": "said on a call",
                        "call": c["id"], "when": c["created"][:10]})
    return out


def lines(status: str | None = None, region: str | None = None, q: str | None = None,
          decision: str | None = None) -> dict:
    """Lines for the list page, with the count per status for the tabs (after the region and search filters)."""
    last = last_contacts()
    out = [line_view(x, full=False, last=last) for x in db.all_lines()]
    if region:
        out = [x for x in out if x["region"] == region]
    if q:
        ql = q.strip().lower()
        out = [x for x in out if ql in x["name"].lower() or ql in x["id"].lower() or ql in x["area"].lower()]
    if decision:
        out = [x for x in out if x["decision"]["decision"] == decision]
    counts = Counter(x["rhythm"]["status"] for x in out)
    counts["all"] = len(out)
    if status:
        out = [x for x in out if x["rhythm"]["status"] == status]
    out.sort(key=lambda x: (x["rhythm"]["days_to"] if x["rhythm"]["days_to"] is not None else 999))
    return {"counts": counts, "lines": out[:300], "shown": min(len(out), 300), "total": len(out)}


def line(line_id: str) -> dict | None:
    x = db.get_line(line_id)
    return line_view(x) if x else None


# ------------------------------------------------------------------------------------------------ calls
def can_call(line: dict, kind: str, *, check_hours: bool = True, now: datetime | None = None) -> tuple[bool, str]:
    """The contact rules, checked before every call: the contact decision (consent, opt-out, comparison group,
    open issue, 14 days since the last contact, history, and whether a call would help), and the contact window
    (Riyadh time)."""
    if kind not in CALL_KINDS:
        return False, f"unknown call kind {kind}"
    d = decision_for(line)
    if d["decision"] != "call":
        return False, d["reason"]
    if check_hours:
        s = get_settings()
        hour = (now or clock.now()).hour
        if not (s.call_window_start <= hour < s.call_window_end):
            return False, f"Outside the contact window ({s.call_window_start}:00-{s.call_window_end}:00 Riyadh time)."
    return True, ""


def new_call(line_id: str, kind: str | None, lang: str | None, *, demo: bool = False,
             test: dict | None = None) -> dict:
    """test: a test call's settings (shared/scenarios.py). An uncounted test call skips the contact rules and
    changes nothing: no learning, no opt-out, not in the numbers. A counted one follows every rule but the hours."""
    line = db.get_line(line_id)
    if not line:
        raise Refused("No such line.")
    view = line_view(line)
    kind = kind or view["due_call"] or "pre_recharge"
    if kind not in CALL_KINDS:
        raise Refused(f"unknown call kind {kind}")
    if not test or test.get("counted"):
        ok, why = can_call(line, kind, check_hours=not test)
        if not ok:
            raise Refused(why)
    lang = lang if lang in LANGUAGES else view["lang"]
    offer = view["offer"]
    call = {"id": f"C-{uuid.uuid4().hex[:8]}", "line_id": line_id, "kind": kind, "lang": lang, "status": "created",
            "created": clock.stamp(),
            "demo": demo, "offer_id": None, "offer_response": "not_offered",
            "record": {"bundle_id": line["bundle_id"], "area": line["area"], "region": line.get("region"),
                       "planned_offer": _planned(offer.get("bundle_id"), test)},
            "turns": [], "events": []}
    if test:
        call["record"]["test"] = test
    db.put_call(call)
    return call


def pick_line(match: dict, kind: str | None) -> str | None:
    """A line for a preset with no fixed line: the first callable one in the language (and status) it asks for.
    The two stage lines are kept for the stage."""
    last = last_contacts()
    for x in db.all_lines():
        if x["id"] in STAGE_LINES or not x["consent_calls"] or x.get("opted_out") or x["holdout"]:
            continue
        v = line_view(x, full=False, last=last)
        if match.get("lang") and v["lang"] != match["lang"]:
            continue
        if match.get("status") and v["rhythm"]["status"] != match["status"]:
            continue
        return x["id"]
    return None


def preview_context(where: dict, test: dict) -> dict:
    """The agent's context for a call that has not been made: built from a throwaway call row, then removed."""
    call = new_call(where["line_id"], where["kind"], where["lang"], test={**test, "counted": False})
    try:
        return context(call["id"])
    finally:
        with db._lock:
            db.conn().execute("DELETE FROM calls WHERE id = ?", (call["id"],))


def _planned(fit: str | None, test: dict | None) -> str | None:
    want = ((test or {}).get("agent") or {}).get("offer_id") or ""
    if want == "none":
        return None
    return want if want in catalog.BY_ID else fit


def is_uncounted(call: dict) -> bool:
    t = call["record"].get("test")
    return bool(t) and not t.get("counted")


def context(call_id: str) -> dict | None:
    """Everything the agent needs for one call. The agent never reads the database itself."""
    call = db.get_call(call_id)
    if not call:
        return None
    line = db.get_line(call["line_id"])
    view = line_view(line)
    lang = LANGUAGES[call["lang"]]
    bundle = view["bundle"]
    offer = view["offer"]
    use = view["usage"]
    return {
        "call_id": call_id, "line_id": line["id"], "kind": call["kind"], "name": line["name"],
        "language": call["lang"], "language_name": lang["name"], "language_code": lang["code"],
        "lang_confirmed": view["lang_confirmed"], "operator": get_settings().operator_name,
        "bundle": catalog.describe(bundle), "bundle_id": bundle["id"],
        "usage": {"data_gb": use["data_gb"], "local_min": use["local_min"], "intl_min": use["intl_min"],
                  "intl_countries": [COUNTRIES.get(k, {"name": k})["name"] for k in use["intl_by_country"]],
                  "extra_spend": round(view["cost"]["extra"])},
        "rhythm": view["rhythm"],
        # A pause or a care referral replaces the bundle: no selling to someone travelling or with a network problem.
        "offer": {"bundle_id": offer["bundle_id"], "text": offer.get("text"), "why": offer.get("why"),
                  "saving": offer.get("saving")} if offer["bundle_id"] and not _spoken_action(view["action"]) else None,
        "catalog": [f"{b['id']} = {catalog.describe(b)}" for b in catalog.BUNDLES],
        "bundle_ids": [b["id"] for b in catalog.BUNDLES],
        # Options beyond bundles. The agent may state them only with exactly these words and numbers.
        "action_ids": list(catalog.SPOKEN_ACTIONS),
        "actions": [f"{a} = {catalog.ACTION_BY_ID[a]['text']}" for a in catalog.SPOKEN_ACTIONS],
        "action": _spoken_action(view.get("action")),
        "demo": bool(call["demo"]),
        **_test_overrides(call, offer),
    }


def _spoken_action(action: dict | None) -> dict | None:
    """The action the agent should put to the customer, when it is not a bundle (pause or care)."""
    if action and action["action"] in catalog.SPOKEN_ACTIONS:
        return {"type": action["action"], "name": action["name"], "text": action["text"], "why": action["why"]}
    return None


def _test_overrides(call: dict, fit: dict) -> dict:
    """A test call can change the agent's voice, operator name and offer, and add instructions."""
    t = call["record"].get("test")
    if not t:
        return {}
    a, c = t.get("agent") or {}, t.get("customer") or {}
    out: dict = {"test": True, "customer_hello": bool(c.get("says_hello")) and t.get("mode") == "simulated",
                 "phone_line": bool(c.get("phone_line")) and t.get("mode") == "simulated"}
    if a.get("voice"):
        out["voice"] = a["voice"]
    if a.get("operator"):
        out["operator"] = a["operator"]
    if a.get("notes"):
        out["extra_instructions"] = str(a["notes"])[:1500]
    if c.get("name"):
        out["name"] = c["name"]
    want = a.get("offer_id") or ""
    if want == "none":
        out["offer"] = None
    elif want in catalog.BY_ID and want != fit.get("bundle_id"):
        b = catalog.BY_ID[want]
        out["offer"] = {"bundle_id": want, "text": catalog.describe(b), "why": [], "saving": None}
    return out


def customer_setup(call_id: str) -> dict | None:
    """What the simulated customer needs: its prompt and how it sounds."""
    from shared import scenarios

    call = db.get_call(call_id)
    if not call:
        return None
    ctx = context(call_id)
    t = call["record"].get("test") or {}
    c = scenarios.merged(scenarios.DEFAULT_CUSTOMER, t.get("customer"))
    if not t:  # a plain demo call from the line page: the stage preset if there is one
        preset = next((s for s in scenarios.SCENARIOS if s.get("line_id") == call["line_id"]
                       and s["lang"] == call["lang"]), None)
        c = scenarios.merged(c, (preset or {}).get("customer"))
        c["voice"] = c["voice"] if preset else get_settings().customer_voice
    return {"persona": scenarios.persona(ctx, c), "voice": c["voice"], "language_code": ctx["language_code"],
            "lang": ctx["language"], "background": c["background"], "background_volume": c["background_volume"],
            "phone_line": c["phone_line"], "says_hello": c["says_hello"]}


def append_log(call_id: str, turns: list[dict], events: list[dict], status: str | None) -> None:
    db.append_log(call_id, turns, events)
    if status:
        db.update_call(call_id, status=status)
    if status == "ended":  # the call is over: write its log file (logs/calls/<day>/<id>.json) and the calls.csv row
        from backend import calllog

        try:
            calllog.write_files(call_view(call_id))
        except Exception:  # noqa: BLE001 - a log that fails to write never breaks the call
            logging.getLogger("wisal.calllog").exception("could not write the log for %s", call_id)


def _clean_record(body: dict) -> dict:
    """The watchdog's record, kept only where it uses the shared vocabulary."""
    unmet = []
    for u in body.get("unmet", []) or []:
        if isinstance(u, dict) and u.get("want") in WANTS:
            unmet.append({"want": u["want"], "countries": [c for c in u.get("countries", []) if c in COUNTRIES],
                          "max_price": u.get("max_price") if isinstance(u.get("max_price"), int) else None,
                          "text_ar": str(u.get("text_ar", ""))[:120]})
    return {
        "likes": sorted({x for x in body.get("likes", []) if x in ASPECTS}),
        "dislikes": sorted({x for x in body.get("dislikes", []) if x in ASPECTS}),
        "wants": sorted({x for x in body.get("wants", []) if x in WANTS}),
        "want_countries": sorted({x for x in body.get("want_countries", []) if x in COUNTRIES}),
        "quiet_reason": body.get("quiet_reason") if body.get("quiet_reason") in QUIET_REASONS else None,
        "unmet": unmet[:3],
        "offer_response": body.get("offer_response") if body.get("offer_response") in
        ("not_offered", "accepted", "declined", "thinking") else "not_offered",
        "language_confirmed": bool(body.get("language_confirmed")),
        "wants_other_language": body.get("wants_other_language") if body.get("wants_other_language") in LANGUAGES else None,
        "agent_offered": body.get("agent_offered") if body.get("agent_offered") in catalog.BY_ID
        or body.get("agent_offered") in catalog.SPOKEN_ACTIONS else None,
        "opt_out": bool(body.get("opt_out")),
        "mood": body.get("mood") if body.get("mood") in ("good", "ok", "low") else None,
        "summary_ar": str(body.get("summary_ar", ""))[:400],
        "confidence": {k: round(min(1.0, max(0.0, float(v))), 2) for k, v in (body.get("confidence") or {}).items()
                       if k in engine.FIELDS and isinstance(v, (int, float))},
    }


def watchdog_state(call_id: str, body: dict) -> dict:
    """The watchdog's full picture of the call so far. REPLACES the previous one, so a re-read never counts
    anything twice. Returns the offer to make if what the customer said changes which bundle fits."""
    call = db.get_call(call_id)
    if not call:
        raise Refused("No such call.")
    line = db.get_line(call["line_id"])
    rec = _clean_record(body)
    keep = {k: call["record"].get(k) for k in ("bundle_id", "area", "region", "planned_offer", "offered", "test",
                                                "action_told")
            if k in call["record"]}
    record = {**keep, **rec}
    offer_id = rec["agent_offered"] or call["offer_id"]
    response = rec["offer_response"]
    if rec["agent_offered"]:
        record["offered"] = rec["agent_offered"]
    if response != "not_offered" and not offer_id:
        offer_id = call["record"].get("offered") or call["record"].get("planned_offer")
    db.update_call(call_id, record=record, offer_id=offer_id, offer_response=response)
    # What the customer said can change the best fit: re-run the same choice with their words folded in.
    # The server, not the voice model, picks what to offer: a reason like travel turns it into Pause 30.
    learned = profile.learn(line.get("learned"), rec)
    action = profile.next_action(line, learned, rec["quiet_reason"], _today())
    out: dict = {"ok": True, "action_type": action["action"]}
    current = record.get("offered") or record.get("planned_offer")
    forced = ((call["record"].get("test") or {}).get("agent") or {}).get("offer_id")
    if response != "not_offered" or forced:
        return out
    if action["action"] == "bundle" and action["bundle_id"] != current and not _upsell_after_price(rec, current, action):
        fit = action["offer"]
        record["offered"] = fit["bundle_id"]
        db.update_call(call_id, record=record)
        out["offer"] = {"bundle_id": fit["bundle_id"], "text": fit["text"], "why": fit["why"]}
    elif action["action"] in catalog.SPOKEN_ACTIONS and action["action"] != record.get("action_told"):
        record["offered"] = record["action_told"] = action["action"]
        db.update_call(call_id, record=record)
        out["action"] = _spoken_action(action)
    return out


def _upsell_after_price(rec: dict, current: str | None, action: dict) -> bool:
    """A customer who said the price is the problem is never moved mid-call to a dearer bundle than the one already
    on the table. «More minutes and a lower price» was read as more LOCAL minutes, and the server swapped Home Talk
    40 for Home Talk 60 (rahim_bn, 7 Dec): an upsell to someone who stopped because of price."""
    said_price = rec.get("quiet_reason") == "price" or "cheaper" in (rec.get("wants") or [])
    now, new = catalog.BY_ID.get(current or ""), catalog.BY_ID.get(action.get("bundle_id") or "")
    return bool(said_price and now and new and new["price"] > now["price"])


def mark_offered(call_id: str, bundle_id: str) -> None:
    call = db.get_call(call_id)
    if call and (bundle_id in catalog.BY_ID or bundle_id in catalog.SPOKEN_ACTIONS):
        db.update_call(call_id, offer_id=bundle_id, record={**call["record"], "offered": bundle_id})


def end_call(call_id: str) -> dict:
    """Persist the call: the record is the end state. Folds what was said into the line's profile."""
    call = db.get_call(call_id)
    if not call:
        raise Refused("No such call.")
    if call["status"] == "ended" and call.get("ended"):
        return {"ok": True, "already": True}
    line = db.get_line(call["line_id"])
    rec = call["record"]
    said_anything = any(t["who"] == "person" for t in call["turns"]) or rec.get("likes") or rec.get("dislikes")
    if said_anything and not is_uncounted(call):
        line["learned"] = profile.learn(line.get("learned"), rec)
        if rec.get("language_confirmed"):
            line["language_confirmed"] = call["lang"]
        if rec.get("opt_out"):
            line["opted_out"] = True
        accepted = call["offer_response"] == "accepted"
        if accepted and call["offer_id"] in catalog.BY_ID:
            line["pending_bundle"] = call["offer_id"]  # switches at the next recharge, at the catalogue price
        elif accepted and call["offer_id"] == "pause":
            t = _today()
            line["paused_until"] = (t + timedelta(days=catalog.PAUSE["days"])).isoformat()
            line["pauses"] = [*line.get("pauses", []), t.isoformat()]
        if call["offer_id"] == "care" and call["offer_response"] != "declined":
            line["open_issue"] = {"type": rec.get("quiet_reason") or "service", "opened": _today().isoformat(),
                                  "source": call_id}
        db.put_line(line)
    db.update_call(call_id, status="ended",
                   ended=clock.stamp())
    return {"ok": True}


def call_view(call_id: str) -> dict | None:
    call = db.get_call(call_id)
    if not call:
        return None
    line = db.get_line(call["line_id"])
    offered = call["offer_id"] or call["record"].get("offered") or call["record"].get("planned_offer")
    test = call["record"].get("test")
    checks = None
    if test and test.get("expect") and call["status"] == "ended":
        from shared import scenarios
        checks = scenarios.check(test["expect"], call["record"], call["offer_response"])
    return {**call, "line": line_view(line, full=False), "checks": checks,
            "offer_bundle": catalog.BY_ID.get(offered) if offered else None,
            "offer_action": catalog.ACTION_BY_ID.get(offered) if offered in catalog.SPOKEN_ACTIONS else None,
            "language_name": LANGUAGES[call["lang"]]["name"]}


# ------------------------------------------------------------------------------------------------ dashboard
def _aspect_table(calls: list[dict], key) -> list[dict]:
    rows: dict[str, dict] = defaultdict(lambda: {"calls": 0, "likes": Counter(), "dislikes": Counter()})
    for c in calls:
        k = key(c)
        if not k:
            continue
        r = rows[k]
        r["calls"] += 1
        r["likes"].update(c["record"].get("likes", []))
        r["dislikes"].update(c["record"].get("dislikes", []))
    out = []
    for k, r in rows.items():
        out.append({"key": k, "calls": r["calls"],
                    "likes": [{"aspect": a, "n": n} for a, n in r["likes"].most_common(3)],
                    "dislikes": [{"aspect": a, "n": n} for a, n in r["dislikes"].most_common(3)]})
    return sorted(out, key=lambda x: -x["calls"])


MIN_GROUP = 3  # any breakdown group (language, region, bundle, city) with fewer lines or calls is hidden
MIN_LINES_FOR_RATE = 20  # same rule for rates over lines
MIN_CALLS_FOR_RATE = 10  # below this, a region's rates show "not enough calls" instead of a number


def _region_of_call(c: dict, line_region: dict[str, str]) -> str | None:
    return c["record"].get("region") or line_region.get(c["line_id"])


def region_stats(all_lines: list[dict], spoke: list[dict], line_region: dict[str, str]) -> dict[str, dict]:
    """One row per region for the map: lines, recharge status, overspend, and what calls found there."""
    out: dict[str, dict] = {}
    for x in all_lines:
        r = out.setdefault(x["region"], {"lines": 0, "due": 0, "missed": 0, "extra_sum": 0, "calls": 0, "offered": 0,
                                         "accepted": 0, "dislikes": Counter(), "quiet": Counter()})
        r["lines"] += 1
        r["extra_sum"] += x["extra_spend"]
        if x["rhythm"]["status"] == "due":
            r["due"] += 1
        if x["rhythm"]["status"] in ("missed", "lapsed"):
            r["missed"] += 1
    for c in spoke:
        r = out.get(_region_of_call(c, line_region))
        if r is None:
            continue
        r["calls"] += 1
        r["offered"] += bool(c["offer_id"])
        r["accepted"] += c["offer_response"] == "accepted"
        r["dislikes"].update(c["record"].get("dislikes", []))
        if c["record"].get("quiet_reason"):
            r["quiet"][c["record"]["quiet_reason"]] += 1
    for r in out.values():
        enough = r["lines"] >= MIN_LINES_FOR_RATE
        r["missed_share"] = round(r["missed"] / r["lines"], 3) if enough else None
        extra = r.pop("extra_sum")
        r["extra_avg"] = round(extra / r["lines"], 1) if enough else None
        r["accept_rate"] = round(r["accepted"] / r["offered"], 3) if r["offered"] >= MIN_CALLS_FOR_RATE else None
        r["coverage_share"] = (round(r["dislikes"]["coverage"] / r["calls"], 3) if r["calls"] >= MIN_CALLS_FOR_RATE
                               else None)
        small = r["calls"] < MIN_GROUP  # fewer than 3 calls: hidden
        r["top_dislike"] = r["dislikes"].most_common(1)[0][0] if r["dislikes"] and not small else None
        r["top_quiet"] = r["quiet"].most_common(1)[0][0] if r["quiet"] and not small else None
        del r["dislikes"], r["quiet"]
    return out


def _hide_small(rows: list[dict], key: str = "calls") -> tuple[list[dict], int]:
    """Groups with fewer than MIN_GROUP lines or calls are hidden ("fewer than 3, hidden"), never shown."""
    keep = [r for r in rows if r[key] >= MIN_GROUP]
    return keep, len(rows) - len(keep)


def action_type(offer_id: str | None) -> str:
    if offer_id in catalog.BY_ID:
        return "bundle"
    return offer_id if offer_id in catalog.SPOKEN_ACTIONS else "none"


def _minutes(c: dict) -> float | None:
    """How long a call lasted: the seeded length, or from the live call's turns / stamps."""
    if c["record"].get("duration_s"):
        return c["record"]["duration_s"] / 60
    ts = [t["t"] for t in c["turns"] if isinstance(t.get("t"), (int, float))]
    if len(ts) >= 2:
        return max(0.0, ts[-1] - ts[0]) / 60
    try:
        return max(0.0, (datetime.fromisoformat(c["ended"]) - datetime.fromisoformat(c["created"])).total_seconds()) / 60
    except (TypeError, ValueError):
        return None


def _corrections(c: dict) -> int:
    return int(c["record"].get("guard_corrections") or 0) + sum(
        1 for e in c["events"] if e.get("type") == "watchdog.correction")


def dashboard(region: str | None = None) -> dict:
    """Everything on the dashboard. region: filter every panel to one region (the map stays national)."""
    last = last_contacts()
    every_line = [line_view(x, full=False, last=last) for x in db.all_lines()]
    line_region = {x["id"]: x["region"] for x in every_line}
    every_call = [c for c in db.all_calls() if not is_uncounted(c)]
    ended = [c for c in every_call if c["status"] == "ended"]
    regions = region_stats(every_line, [c for c in ended if c["seeded"] or c["turns"]], line_region)
    all_lines = [x for x in every_line if not region or x["region"] == region]
    calls = [c for c in ended if not region or _region_of_call(c, line_region) == region]
    spoke = [c for c in calls if c["seeded"] or c["turns"]]
    recent_cutoff = (clock.now() - timedelta(minutes=10)).isoformat(timespec="seconds")
    live = [c for c in every_call if not c["seeded"] and c["status"] in ("created", "waiting", "in_progress")
            and c["created"] >= recent_cutoff]
    status = Counter(x["rhythm"]["status"] for x in all_lines)
    offered = [c for c in spoke if c["offer_id"]]
    accepted = [c for c in offered if c["offer_response"] == "accepted"]
    kept_known = [c for c in accepted if c["kept"] is not None]
    quiet = Counter(c["record"].get("quiet_reason") for c in spoke
                    if c["kind"] == "missed_recharge" and c["record"].get("quiet_reason"))
    unmet: dict[tuple, dict] = {}
    for c in spoke:
        for u in c["record"].get("unmet", []):
            k = (u["want"], tuple(u["countries"]), u.get("max_price"))
            row = unmet.setdefault(k, {"want": u["want"], "countries": list(u["countries"]),
                                       "max_price": u.get("max_price"), "n": 0, "example_ar": u.get("text_ar", "")})
            row["n"] += 1
    by_bundle, hid_bundle = _hide_small(_aspect_table(spoke, lambda c: c["record"].get("bundle_id")))
    by_area, hid_area = _hide_small(_aspect_table(spoke, lambda c: (c["record"].get("area") or "").split(" · ")[0] or None))
    by_lang, hid_lang = _hide_small(_aspect_table(spoke, lambda c: c["lang"]))
    # Before any call: the contact decision for every line in scope.
    dec = Counter(x["decision"]["decision"] for x in all_lines)
    dec_reasons = Counter((x["decision"]["decision"], x["decision"]["code"]) for x in all_lines)
    # Drifting lines (missed or lapsed) that a call reached: is the reason they went quiet now known?
    raw = {x["id"]: x for x in db.all_lines()}
    reached = {c["line_id"] for c in spoke if c["kind"] == "missed_recharge"}
    drifting = [x for x in all_lines if x["rhythm"]["status"] in ("missed", "lapsed") and x["id"] in reached]
    known = sum(1 for x in drifting if (raw[x["id"]].get("learned") or {}).get("quiet_reasons"))
    # Actions offered and accepted, by type. Nothing in the system can be a discount.
    actions = {k: {"offered": 0, "accepted": 0, "calls": 0} for k in ("bundle", "pause", "care", "none")}
    for c in spoke:
        a = actions[action_type(c["offer_id"])]
        a["calls"] += 1
        a["offered"] += bool(c["offer_id"])
        a["accepted"] += c["offer_id"] is not None and c["offer_response"] == "accepted"
    minutes = [m for m in (_minutes(c) for c in spoke) if m]
    avg_min = sum(minutes) / len(minutes) if minutes else 0.0
    langs: dict[str, dict] = defaultdict(lambda: {"lines": 0, "confirmed": 0})
    for x in all_lines:
        langs[x["lang"]]["lines"] += 1
        langs[x["lang"]]["confirmed"] += x["lang_confirmed"]
    lang_rows, hid_langs = _hide_small(sorted(({"lang": k, **v, "guessed": v["lines"] - v["confirmed"]}
                                                for k, v in langs.items()), key=lambda r: -r["lines"]), "lines")
    recent = sorted(calls, key=lambda c: c["ended"] or c["created"], reverse=True)[:8]
    return {
        "today": _today().isoformat(), "region": region, "regions": regions,
        "live": [{"id": c["id"], "line_id": c["line_id"], "name": (db.get_line(c["line_id"]) or {}).get("name"),
                  "lang": c["lang"], "kind": c["kind"]} for c in live],
        "lines": {"total": len(all_lines), "due": status["due"], "missed": status["missed"],
                  "lapsed": status["lapsed"], "ok": status["ok"],
                  "consented": sum(1 for x in all_lines if x["consent_calls"]),
                  "holdout": sum(1 for x in all_lines if x["holdout"])},
        "calls": {"total": len(spoke), "offered": len(offered), "accepted": len(accepted),
                  "kept": sum(1 for c in kept_known if c["kept"]), "kept_known": len(kept_known),
                  "missed_calls": sum(1 for c in spoke if c["kind"] == "missed_recharge")},
        "quiet_reasons": [{"reason": k, "n": n} for k, n in quiet.most_common()],
        "unmet": sorted(unmet.values(), key=lambda r: -r["n"]),
        "by_bundle": by_bundle, "by_area": by_area, "by_lang": by_lang,
        "hidden": {"by_bundle": hid_bundle, "by_area": hid_area, "by_lang": hid_lang, "languages": hid_langs},
        "min_group": MIN_GROUP,
        "decisions": {"call": dec["call"], "dont_call": dec["dont_call"], "route_to_care": dec["route_to_care"],
                      "by_reason": [{"decision": d, "code": k, "n": n} for (d, k), n in dec_reasons.most_common()]},
        "reason_known": {"contacted_drifting": len(drifting), "known": known},
        "actions": actions, "discounts_offered": 0,
        "guard": {"corrections": sum(_corrections(c) for c in spoke),
                  "calls_corrected": sum(1 for c in spoke if _corrections(c)), "calls": len(spoke)},
        "ai_cost": {"avg_minutes": round(avg_min, 2), "sar_per_min": measure.AI_COST_SAR_PER_MIN,
                    "per_call_sar": round(avg_min * measure.AI_COST_SAR_PER_MIN, 2), "calls": len(minutes),
                    "estimate": True},
        "languages": {"confirmed": sum(r["confirmed"] for r in langs.values()),
                      "guessed": sum(r["lines"] - r["confirmed"] for r in langs.values()), "rows": lang_rows},
        "recent": [{"id": c["id"], "line_id": c["line_id"], "name": (db.get_line(c["line_id"]) or {}).get("name"),
                    "kind": c["kind"], "lang": c["lang"], "offer_id": c["offer_id"],
                    "offer_response": c["offer_response"], "when": c["ended"] or c["created"],
                    "live": not c["seeded"], "summary_ar": c["record"].get("summary_ar", "")} for c in recent],
    }


def measurement() -> dict:
    """Did calling help? The comparison-group method on the mature synthetic cohort (backend/measure.py)."""
    return measure.summary(db.kv_get("cohort") or measure.build_cohort(measure.COHORT_SEED))


def meta() -> dict:
    return {"languages": LANGUAGES, "countries": COUNTRIES, "aspects": ASPECTS, "quiet_reasons": QUIET_REASONS,
            "wants": WANTS, "call_kinds": CALL_KINDS, "bundles": catalog.BUNDLES, "regions": REGIONS,
            "actions": catalog.ACTIONS, "action_types": ACTION_TYPES, "decisions": DECISIONS,
            "contact_reasons": CONTACT_REASONS}
