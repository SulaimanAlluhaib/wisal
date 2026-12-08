"""The synthetic world: prepaid lines with recharge history, usage per cycle and countries called, plus the
earlier calls that fill the dashboard. Deterministic for a given seed and "today".

ALL OF THIS IS SYNTHETIC. No real customer, number or usage record is involved. Names are first names only.
The stage lines are fixed so the demo always works: L-0001 Imran (Urdu) and L-0002 Rahim (Bengali), both 6 days
past their expected recharge after recharging every 28, 29 and 27 days; and three lines that show the contact
decision: L-0003 Mariam (opted out), L-0004 Bikash (open coverage issue: route to care), L-0005 Joy (settled: don't
call). L-0006 Saleh (Arabic, 6 days late, calls to Yemen cost too much) and L-0007 Faisal (Saudi, 6 days late, data runs out mid-month) are
the Arabic stage calls.
"""

from __future__ import annotations

import random
from datetime import date, datetime, timedelta

from backend import catalog, db, engine, measure, profile

#: city -> (region key, weight, districts). Weights roughly follow where prepaid expat lines are; illustrative.
CITIES = {
    "Riyadh": ("riyadh", 30, ["Al Batha", "Manfuha", "Al Olaya", "Al Naseem", "Al Shifa"]),
    "Jeddah": ("makkah", 17, ["Al Balad", "Al Sharafiyah", "Al Safa"]),
    "Makkah": ("makkah", 6, ["Al Aziziyah", "Al Awali"]),
    "Madinah": ("madinah", 6, ["Quba", "Al Aziziyah"]),
    "Dammam": ("eastern", 8, ["Al Adamah", "Al Faisaliyah"]),
    "Al Khobar": ("eastern", 4, ["Al Thuqbah"]),
    "Jubail": ("eastern", 4, ["Industrial City"]),
    "Al-Ahsa": ("eastern", 3, ["Al Hofuf"]),
    "Buraidah": ("qassim", 4, ["Al Rayyan"]),
    "Khamis Mushait": ("asir", 3, ["Al Dabab"]),
    "Abha": ("asir", 2, ["Al Manhal"]),
    "Tabuk": ("tabuk", 3, ["Al Muruj"]),
    "Ha'il": ("hail", 2, ["Al Aziziyah"]),
    "Jazan": ("jazan", 3, ["Al Rawdah"]),
    "Najran": ("najran", 2, ["Al Faisaliyah"]),
    "Al-Baha": ("baha", 2, ["Al Aqiq"]),
    "Arar": ("northern", 2, ["Al Muhammadiyah"]),
    "Sakaka": ("jouf", 2, ["Al Shalhoub"]),
}
#: Regions where the network is thinner in the synthetic world: more coverage complaints, more lines going quiet.
THIN_COVERAGE = {"jazan", "najran", "baha", "northern", "jouf", "tabuk"}
N_LINES = 1200
#: Bump when the synthetic world changes: the backend rebuilds a database seeded by an older version on startup.
SEED_VERSION = "v3-5"  # v3-5: Saleh (L-0006) and Faisal (L-0007), the Arabic stage lines


def region_of(area: str) -> str:
    return CITIES.get(area.split(" · ")[0], ("riyadh",))[0]


def _area(rng: random.Random) -> str:
    city = rng.choices(list(CITIES), [c[1] for c in CITIES.values()])[0]
    return f"{city} · {rng.choice(CITIES[city][2])}"

NAMES = {
    "PK": ["Bilal", "Asif", "Kamran", "Naveed", "Shahid", "Tariq", "Usman", "Faisal", "Zubair"],
    "BD": ["Karim", "Sumon", "Jahid", "Rasel", "Mamun", "Shakil", "Habib", "Rubel"],
    "IN": ["Ravi", "Suresh", "Anil", "Manoj", "Rajesh", "Deepak", "Vinod", "Shibu"],
    "NP": ["Ram", "Bikash", "Sagar", "Prakash"],
    "PH": ["Joy", "Maria", "Mark", "Jun", "Liza", "Ana", "Rowena"],
    "EG": ["Ahmed", "Mahmoud", "Mostafa", "Hany", "Tamer"],
    "YE": ["Saleh", "Abdo", "Nasser", "Ali"],
    "SD": ["Osman", "Hassan", "Babiker"],
    "ID": ["Siti", "Dewi", "Agus", "Wati"],
    None: ["Fahad", "Saad", "Abdullah", "Khalid", "Nora", "Sara", "Turki", "Majed", "Reem", "Abdulaziz"],
}

#: Archetypes: (weight, starting bundle, home country, data GB/cycle, local min, intl min, days per recharge)
ARCHETYPES = [
    (16, "FLEX-30", "PK", 4.0, 120, 160, 28),   # calls home a lot, pays for it outside the bundle
    (12, "FLEX-30", "BD", 3.5, 110, 150, 28),
    (8, "FLEX-30", "IN", 4.5, 140, 120, 28),
    (6, "HOME-40", "PK", 2.5, 90, 250, 28),     # already on the right bundle
    (5, "HOME-40", "BD", 2.8, 80, 260, 28),
    (8, "FLEX-30", None, 9.5, 160, 0, 28),      # runs out of data
    (6, "MAX-115", None, 12.0, 250, 10, 28),    # pays for far more than they use
    (7, "FLEX-50", None, 11.0, 300, 0, 28),     # fine
    (6, "FLEX-30", "EG", 4.0, 130, 140, 28),
    (5, "HOME-60", "PH", 8.0, 150, 300, 28),
    (6, "WEEK-15", None, 1.6, 40, 0, 7),
    (4, "WEEK-15", "NP", 1.4, 35, 60, 7),
    (3, "DATA-75", None, 30.0, 200, 0, 28),
    (2, "FLEX-30", "ID", 4.0, 100, 90, 28),
    (2, "ARAB-45", "YE", 5.0, 120, 200, 28),
]

#: What customers asked for that no bundle gives. Seeded so the "demand nobody sells" table has history.
UNMET = [
    ({"want": "more_intl", "countries": ["BD"], "max_price": 30}, "دقائق بنغلاديش بأقل من 30 ريال"),
    ({"want": "more_intl", "countries": ["NP"], "max_price": 25}, "دقائق نيبال بباقة أسبوعية"),
    ({"want": "more_data", "countries": [], "max_price": 20}, "باقة بيانات أسبوعية 10 جيجا"),
    ({"want": "more_intl", "countries": ["PK"], "max_price": 30}, "دقائق باكستان بأقل من 30 ريال"),
    ({"want": "longer_validity", "countries": [], "max_price": None}, "باقة لثلاثة أشهر للمسافرين"),
]


def today() -> date:
    from shared import clock
    from shared.settings import get_settings

    fixed = get_settings().today
    return date.fromisoformat(fixed) if fixed else clock.now().date()


def _cycles(rng: random.Random, bundle_id: str, home: str | None, data: float, local: int, intl: int) -> list[dict]:
    b = catalog.BY_ID[bundle_id]
    out = []
    for _ in range(3):
        d = round(max(0.3, rng.gauss(data, data * 0.15)), 1)
        lm = max(5, int(rng.gauss(local, local * 0.15)))
        by_country = {}
        if home and intl:
            by_country[home] = max(0, int(rng.gauss(intl, intl * 0.15)))
            if rng.random() < 0.25:
                other = rng.choice(["AE", "QA", "GB"]) if rng.random() < 0.3 else home
                if other != home:
                    by_country[other] = int(intl * 0.1)
        cost = profile.monthly_cost(b, {"data_gb": d, "local_min": lm, "intl_by_country": by_country})
        out_calls = int(lm / 3 + sum(by_country.values()) / 5)
        out.append({"data_gb": d, "local_min": lm, "intl_by_country": by_country,
                    "out_calls": out_calls, "in_calls": int(out_calls * rng.uniform(0.5, 1.4)),
                    "extra_spend": round(cost["extra"] / (28 / b["days"]), 1),
                    "data_ran_out": d > b["data_gb"] * 28 / b["days"]})
    return out


#: Share of lines whose latest cycle shows a drift sign (illustrative, like the rest of the synthetic world).
DRIFT_SHARE = {"using_less": 0.06, "second_sim": 0.06}


def _drift(i: int, cycles: list[dict]) -> list[dict]:
    """Give some lines an early drift sign in their latest cycle. A separate random stream per line, so the rest of
    the synthetic world (and the numbers pinned on it) stays as it was."""
    r = random.Random(f"drift-{i}").random()
    last = dict(cycles[-1])
    if r < DRIFT_SHARE["using_less"]:
        last.update(data_gb=round(last["data_gb"] * 0.5, 1), local_min=int(last["local_min"] * 0.5),
                    intl_by_country={k: int(v * 0.5) for k, v in last["intl_by_country"].items()},
                    out_calls=int(last["out_calls"] * 0.5), in_calls=int(last["in_calls"] * 0.6))
    elif r < DRIFT_SHARE["using_less"] + DRIFT_SHARE["second_sim"]:
        before = sum(c["in_calls"] for c in cycles[:-1]) / (len(cycles) - 1)
        last.update(out_calls=int(last["out_calls"] * 0.4), in_calls=int(before))
    else:
        return cycles
    return cycles[:-1] + [last]


def _recharges(rng: random.Random, interval: int, status: str, t: date) -> list[str]:
    """Dates such that the rhythm lands in the wanted status today."""
    offset = {"due": rng.randint(0, 3), "missed": -rng.randint(4, 14), "lapsed": -rng.randint(35, 60),
              "ok": rng.randint(4, max(5, interval - 2))}[status]
    expected = t + timedelta(days=offset)
    last = expected - timedelta(days=interval)
    n = 8 if interval >= 28 else 20
    dates = [last]
    for _ in range(n - 1):
        dates.append(dates[-1] - timedelta(days=interval + rng.choice([-1, 0, 0, 0, 1, 2])))
    return sorted(d.isoformat() for d in dates)


def _line(i: int, rng: random.Random, t: date) -> dict:
    weight, bundle_id, home, data, local, intl, days = rng.choices(ARCHETYPES, [a[0] for a in ARCHETYPES])[0]
    area = _area(rng)
    thin = region_of(area) in THIN_COVERAGE
    status = rng.choices(["ok", "due", "missed", "lapsed"], [62, 14, 17, 7] if thin else [72, 14, 10, 4])[0]
    interval = days if days == 7 else rng.choice([28, 28, 28, 30, 30])
    return {
        "id": f"L-{i:04d}", "name": rng.choice(NAMES.get(home, NAMES[None])), "area": area, "region": region_of(area),
        "number_tail": f"{rng.randint(1000, 9999)}", "bundle_id": bundle_id,
        "consent_calls": rng.random() < 0.85, "holdout": rng.random() < 0.10,
        "recharges": _recharges(rng, interval, status, t),
        "cycles": _drift(i, _cycles(rng, bundle_id, home, data, local, intl)),
        "language_confirmed": None, "learned": profile.empty_learned(), "opted_out": False,
        "kyc": _kyc(i, home, t),
    }


def _kyc(i: int, home: str | None, t: date) -> dict:
    """The identity record every SIM carries by law: ID type, tenure, lines on the same ID, residency and exit.
    Its own generator per line, so adding it leaves every other seeded number unchanged."""
    r = random.Random(7919 * i)
    out = {"id_type": "resident" if home else "citizen", "tenure_years": r.choice([0, 1, 1, 2, 3, 4, 6, 8]),
           "lines_on_id": r.choices([1, 2, 3], [80, 16, 4])[0]}
    if home:
        exit_ = r.choices([None, "final", "reentry"], [90, 4, 6])[0]
        out["residency_expiry"] = (t + timedelta(days=r.randint(-40, 700))).isoformat()
        if exit_:
            out["exit"] = exit_
            out["exit_date"] = (t - timedelta(days=r.randint(3, 40))).isoformat()
    return out


def _stage_recharges(t: date, days_late: int, gaps: tuple[int, ...] = (28, 29, 27)) -> list[str]:
    """Recharges `gaps` apart whose expected next date (last + median gap) is `days_late` days before today."""
    last = t - timedelta(days=days_late) - timedelta(days=sorted(gaps)[len(gaps) // 2])
    out = [last]
    for g in reversed(gaps):
        out.append(out[-1] - timedelta(days=g))
    return sorted(d.isoformat() for d in out)


def _stage_line(t: date, id_: str, name: str, tail: str, area: str, bundle_id: str, country: str,
                cycles: tuple[tuple[float, int, int], ...], recharges: list[str], **extra) -> dict:
    b = catalog.BY_ID[bundle_id]
    cyc = []
    for d, lm, intl in cycles:
        cost = profile.monthly_cost(b, {"data_gb": d, "local_min": lm, "intl_by_country": {country: intl}})
        cyc.append({"data_gb": d, "local_min": lm, "intl_by_country": {country: intl}, "out_calls": 60 + intl // 4,
                    "in_calls": 70, "extra_spend": cost["extra"], "data_ran_out": False})
    return {"id": id_, "name": name, "area": area, "region": region_of(area), "number_tail": tail,
            "bundle_id": bundle_id, "consent_calls": True, "holdout": False, "language_confirmed": None,
            "opted_out": False, "recharges": recharges, "cycles": cyc, "learned": profile.empty_learned(),
            "kyc": {"id_type": "resident", "tenure_years": 4, "lines_on_id": 1,
                    "residency_expiry": (t + timedelta(days=300)).isoformat()}, **extra}


def _ran_out(line: dict) -> dict:
    """Mark every cycle of a stage line as one where the data ran out before the recharge."""
    for c in line["cycles"]:
        c["data_ran_out"] = True
        c["intl_by_country"] = {k: v for k, v in c["intl_by_country"].items() if v}
    return line


def _stage_lines(t: date) -> list[dict]:
    due_in_2 = [(t + timedelta(days=2) - timedelta(days=28 * k)).isoformat() for k in range(6, 0, -1)]
    return [
        # Imran: Urdu (calls Pakistan a little), Flex 30 fits, low overage. On the call: he is travelling home for
        # a month and wants to keep his number -> Pause 30.
        _stage_line(t, "L-0001", "Imran", "4821", "Riyadh · Al Batha", "FLEX-30", "PK",
                    ((3.8, 110, 22), (4.1, 98, 28), (3.5, 120, 19)), _stage_recharges(t, 6),
                    kyc={"id_type": "resident", "tenure_years": 6, "lines_on_id": 1, "exit": "reentry",
                         "exit_date": (t - timedelta(days=5)).isoformat(),
                         "residency_expiry": (t + timedelta(days=210)).isoformat()}),
        # Rahim: Bengali, calls Bangladesh ~165 min a cycle and pays ~58 SAR on top of Flex 30 -> Home Talk 40.
        _stage_line(t, "L-0002", "Rahim", "3307", "Jeddah · Al Balad", "FLEX-30", "BD",
                    ((3.1, 96, 158), (3.4, 88, 171), (2.9, 101, 165)), _stage_recharges(t, 6)),
        # Mariam: a better bundle exists and her recharge is due, but she asked not to be called. Don't call.
        _stage_line(t, "L-0003", "Mariam", "7154", "Riyadh · Al Olaya", "FLEX-30", "EG",
                    ((4.2, 130, 140), (3.9, 140, 150), (4.4, 120, 135)), due_in_2, opted_out=True),
        # Bikash: missed his recharge, but has an open coverage complaint. Route to care, no sales call.
        _stage_line(t, "L-0004", "Bikash", "2690", "Najran · Al Faisaliyah", "FLEX-30", "NP",
                    ((3.0, 90, 70), (2.7, 85, 64), (3.2, 95, 75)), _stage_recharges(t, 5),
                    open_issue={"type": "coverage", "opened": (t - timedelta(days=4)).isoformat(), "ref": "T-20931"}),
        # Saleh: Arabic, calls Yemen ~160 min a cycle and pays ~55 SAR on top of Flex 30 -> Arab Talk 45.
        _stage_line(t, "L-0006", "Saleh", "6612", "Riyadh · Manfuha", "FLEX-30", "YE",
                    ((3.3, 104, 152), (3.6, 97, 168), (3.0, 110, 160)), _stage_recharges(t, 6)),
        # Faisal: Saudi, Arabic, no calls abroad. His 5 GB runs out mid-month, so he buys ~7 GB of add-ons
        # (~35 SAR on top of Flex 30) -> Flex 50 (15 GB, social apps) at SAR 50.
        _ran_out(_stage_line(t, "L-0007", "Faisal", "9045", "Riyadh · Al Naseem", "FLEX-30", "SA",
                             ((12.4, 118, 0), (11.6, 125, 0), (12.6, 110, 0)), _stage_recharges(t, 6),
                             kyc={"id_type": "citizen", "tenure_years": 3, "lines_on_id": 1})),
        # Joy: recharges like clockwork and Home Talk 60 already fits. Don't call: it may push her away.
        _stage_line(t, "L-0005", "Joy", "5538", "Dammam · Al Faisaliyah", "HOME-60", "PH",
                    ((7.6, 140, 290), (8.2, 155, 310), (7.9, 150, 300)), due_in_2),
    ]


# ------------------------------------------------------------------------------------- earlier calls
def _past_call(rng: random.Random, line: dict, t: date, n: int) -> dict:
    """One earlier call with a plausible record for this line's situation."""
    use = profile.usage(line["cycles"])
    drifting = profile.rhythm(line["recharges"], t)["status"] in ("missed", "lapsed")
    kind = "missed_recharge" if drifting and rng.random() < 0.8 else rng.choice(
        ["pre_recharge", "pre_recharge", "missed_recharge"])
    guess = profile.language_guess(use["intl_by_country"])["lang"]
    current = catalog.BY_ID[line["bundle_id"]]
    likes, dislikes, wants, countries = [], [], [], []
    if current["social"] or rng.random() < 0.4:
        likes.append(rng.choice(["price", "validity", "coverage", "local_minutes"]))
    home = next(iter(use["intl_by_country"]), None)
    if home and home not in current["intl_countries"]:
        dislikes.append("intl_minutes")
        wants.append("more_intl")
        countries = list(use["intl_by_country"])[:1]
    if use["data_ran_out"] > 0.3:
        dislikes.append("data")
        wants.append("more_data")
    if current["price"] >= 100:
        dislikes.append("price")
        wants.append("cheaper")
    thin = line["region"] in THIN_COVERAGE
    if thin and rng.random() < 0.55:
        dislikes.append("coverage")
    if not dislikes and rng.random() < 0.3:
        dislikes.append(rng.choice(["coverage", "service", "validity"]))
    record = {"likes": likes, "dislikes": dislikes, "wants": wants, "want_countries": countries,
              "quiet_reason": None, "unmet": [], "language_confirmed": True, "opt_out": False, "mood": "ok",
              "summary_ar": "", "bundle_id": line["bundle_id"], "area": line["area"],
              "region": line["region"]}
    if kind == "missed_recharge":
        record["quiet_reason"] = rng.choices(
            ["other_operator", "second_sim", "travel", "money", "wifi", "price", "bundle_fit", "coverage", "forgot"],
            [10, 16, 14, 12, 5, 12, 14, 30 if thin else 5, 12])[0]
        if rng.random() < 0.15:  # some customers will not say why
            record["quiet_reason"] = None
    if rng.random() < 0.12:
        u, text = rng.choice(UNMET)
        record["unmet"].append({**u, "text_ar": text})
    # The same pick a live call gets: the server's next_action for what the customer said.
    action = profile.next_action(line, profile.learn(None, record), record["quiet_reason"], t)
    offer_id, response, kept = None, "not_offered", None
    if action["action"] == "bundle":
        offer_id = action["bundle_id"]
        response = rng.choices(["accepted", "declined", "thinking"], [48, 37, 15])[0]
        if response == "accepted":
            kept = 1 if rng.random() < 0.78 else 0
    elif action["action"] == "pause":
        offer_id = "pause"
        response = rng.choices(["accepted", "declined", "thinking"], [62, 25, 13])[0]
    elif action["action"] == "care":
        offer_id = "care"
        response = rng.choices(["accepted", "declined"], [90, 10])[0]
    record["action_told"] = action["action"]
    record["duration_s"] = int(min(360, max(60, rng.gauss(165, 45))))  # synthetic call length, for the AI cost
    record["guard_corrections"] = 1 if rng.random() < 0.04 else 0
    record["summary_ar"] = _summary(record, offer_id, response)
    day = t - timedelta(days=rng.randint(3, 60))
    stamp = f"{day.isoformat()}T{rng.randint(10, 20):02d}:{rng.randint(0, 59):02d}:00"
    return {"id": f"C-S{n:04d}", "line_id": line["id"], "kind": kind, "lang": guess, "status": "ended",
            "created": stamp, "ended": stamp, "seeded": True, "offer_id": offer_id, "offer_response": response,
            "kept": kept, "record": record, "turns": [], "events": []}


def _after_action(line: dict, call: dict, t: date) -> None:
    """What a seeded call left on the line: a pause in force, or a care ticket still open."""
    when = date.fromisoformat(call["created"][:10])
    if call["offer_id"] == "pause" and call["offer_response"] == "accepted":
        line.setdefault("pauses", []).append(when.isoformat())
        if (t - when).days < catalog.PAUSE["days"]:
            line["paused_until"] = (when + timedelta(days=catalog.PAUSE["days"])).isoformat()
    if call["offer_id"] == "care" and call["offer_response"] == "accepted" and (t - when).days <= 10:
        line["open_issue"] = {"type": call["record"]["quiet_reason"] or "service", "opened": when.isoformat(),
                              "source": call["id"]}


def _summary(record: dict, offer_id: str | None, response: str) -> str:
    """A short Arabic summary for a seeded call, built from its record (live calls get the model's summary)."""
    from shared.domain import ASPECTS, QUIET_REASONS, WANTS

    parts = []
    if record["quiet_reason"]:
        parts.append("سبب التوقف: " + QUIET_REASONS[record["quiet_reason"]]["ar"])
    if record["dislikes"]:
        parts.append("لا يعجبه: " + "، ".join(ASPECTS[a]["ar"] for a in record["dislikes"]))
    if record["wants"]:
        parts.append("يريد: " + "، ".join(WANTS[w]["ar"] for w in record["wants"]))
    if offer_id == "care":
        parts.append("حوّلناه لفريق العناية")
    elif offer_id:
        verb = {"accepted": "فوافق", "declined": "فرفض", "thinking": "وسيفكر"}[response]
        name = "الإيقاف المؤقت ٣٠ يومًا" if offer_id == "pause" else catalog.BY_ID[offer_id]["name"]
        parts.append(f"اقترحنا {name} {verb}")
    return ". ".join(parts) + "." if parts else "راضٍ عن باقته الحالية."


def _open_issues(lines: list[dict], rng: random.Random, t: date) -> None:
    """A few synthetic open service tickets, more where the network is thinner."""
    for line in lines:
        if rng.random() < (0.05 if line["region"] in THIN_COVERAGE else 0.015):
            line["open_issue"] = {"type": rng.choice(["coverage", "coverage", "service"]),
                                  "opened": (t - timedelta(days=rng.randint(1, 12))).isoformat(),
                                  "ref": f"T-{rng.randint(10000, 99999)}"}


def _confidence(call: dict) -> None:
    """The listener's confidence per recorded field. Its own random stream (from the call id), so adding it does not
    move any other seeded number. About one reason in eight is unclear (below engine.LOW_CONFIDENCE)."""
    r = random.Random(call["id"])
    rec = call["record"]
    rec["confidence"] = {f: round(r.uniform(0.45, 0.6) if r.random() < 0.125 else r.uniform(0.75, 0.98), 2)
                         for f in ("quiet_reason", "likes", "dislikes", "wants") if rec.get(f)}


def build(seed: int = 6, t: date | None = None) -> dict:
    t = t or today()
    rng = random.Random(seed)
    db.wipe()
    generated = [_line(i, rng, t) for i in range(8, N_LINES + 1)]
    _open_issues(generated, random.Random(seed + 100), t)
    lines = _stage_lines(t) + generated
    stage = {x["id"] for x in _stage_lines(t)}
    n = 0
    for line in lines:
        if line["id"] in stage or line["holdout"] or not line["consent_calls"]:
            continue
        if rng.random() < 0.55:
            n += 1
            call = _past_call(rng, line, t, n)
            _confidence(call)
            db.put_call(call)
            line["learned"] = profile.learn(line["learned"], call["record"])
            line["language_confirmed"] = call["lang"]
            if call["kept"] and call["offer_id"] in catalog.BY_ID:
                line["bundle_id"] = call["offer_id"]
            _after_action(line, call, t)
    for line in lines:
        db.put_line(line)
    db.kv_set("today", t.isoformat())
    db.kv_set("seed_version", SEED_VERSION)
    db.kv_set("cohort", measure.build_cohort(measure.COHORT_SEED))  # "did calling help?": synthetic, planted
    db.kv_set("experiment", engine.build_experiment())  # A/B, uplift and bandit: synthetic, planted
    return {"lines": len(lines), "calls": n, "today": t.isoformat()}
