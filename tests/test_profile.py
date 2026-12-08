from datetime import date, timedelta

from backend import catalog, profile

T = date(2026, 12, 6)


def dates(last: date, every: int, n: int = 6) -> list[str]:
    return [(last - timedelta(days=every * k)).isoformat() for k in range(n)]


def test_rhythm_statuses():
    assert profile.rhythm(dates(T - timedelta(days=26), 28), T)["status"] == "due"
    assert profile.rhythm(dates(T - timedelta(days=10), 28), T)["status"] == "ok"
    assert profile.rhythm(dates(T - timedelta(days=34), 28), T)["status"] == "missed"
    assert profile.rhythm(dates(T - timedelta(days=29), 28), T)["status"] == "due"  # one day late is grace
    assert profile.rhythm(dates(T - timedelta(days=70), 28), T)["status"] == "lapsed"
    assert profile.rhythm([], T)["status"] == "unknown"


def test_expected_date_is_last_plus_median_gap():
    r = profile.rhythm(dates(T - timedelta(days=5), 30), T)
    assert r["interval"] == 30 and r["expected"] == (T + timedelta(days=25)).isoformat() and r["regularity"] == 1.0


def test_language_guess_follows_most_called_country():
    assert profile.language_guess({"BD": 140, "AE": 10})["lang"] == "bn"
    assert profile.language_guess({"PK": 50, "BD": 10})["lang"] == "ur"
    assert profile.language_guess({})["lang"] == "ar"


USE_PK = {"data_gb": 4.0, "local_min": 120, "intl_min": 160, "intl_by_country": {"PK": 160}}


def test_overflow_is_priced():
    cost = profile.monthly_cost(catalog.BY_ID["FLEX-30"], USE_PK)
    assert cost["extra"] == round(160 * catalog.EXTRA_INTL_PER_MIN, 1) and not cost["covers_intl"]
    assert profile.monthly_cost(catalog.BY_ID["HOME-40"], USE_PK)["extra"] == 0


def test_best_offer_covers_home_calls_at_catalogue_price():
    o = profile.best_offer("FLEX-30", USE_PK)
    assert o["bundle_id"] == "HOME-40" and "saves_money" in o["why"]
    assert o["new_cost"]["bundle"] == catalog.BY_ID["HOME-40"]["price"]  # no discount, ever


def test_no_offer_when_the_bundle_already_fits():
    use = {"data_gb": 2.5, "local_min": 90, "intl_min": 250, "intl_by_country": {"PK": 250}}
    assert profile.best_offer("HOME-40", use)["bundle_id"] is None


def test_stated_wants_are_hard_requirements():
    learned = profile.learn(None, {"wants": ["social"]})
    o = profile.best_offer("FLEX-30", USE_PK, learned)
    assert o["bundle_id"] and catalog.BY_ID[o["bundle_id"]]["social"]


def test_overpaying_line_gets_a_cheaper_bundle():
    use = {"data_gb": 12.0, "local_min": 250, "intl_min": 0, "intl_by_country": {}}
    o = profile.best_offer("MAX-115", use)
    assert o["bundle_id"] and catalog.BY_ID[o["bundle_id"]]["price"] < 115


def test_learning_adds_and_never_overwrites():
    a = profile.learn(None, {"likes": ["coverage"], "dislikes": ["intl_minutes"], "quiet_reason": "second_sim"})
    b = profile.learn(a, {"likes": ["coverage", "price"]})
    assert b["likes"] == {"coverage": 2, "price": 1} and b["dislikes"] == {"intl_minutes": 1}
    assert b["quiet_reasons"] == {"second_sim": 1} and b["calls"] == 2
    assert a["likes"] == {"coverage": 1}  # the input is not mutated


def test_nationality_is_not_an_input():
    """The profile has no nationality field, and the fit ignores names and areas entirely."""
    import inspect

    assert "national" not in inspect.getsource(profile).lower().replace("nationality is not", "")


# ------------------------------------------------------------------------------------------------ next_action
PK_HEAVY = {"bundle_id": "FLEX-30", "cycles": [{"data_gb": 4.0, "local_min": 120, "intl_by_country": {"PK": 160}}] * 3}
SETTLED = {"bundle_id": "FLEX-30", "cycles": [{"data_gb": 3.5, "local_min": 100, "intl_by_country": {"PK": 20}}] * 3}


def test_next_action_maps_each_reason():
    na = profile.next_action
    assert na(SETTLED, None, "travel")["action"] == "pause"
    assert na(SETTLED, None, "coverage")["action"] == "care" and na(SETTLED, None, "service")["action"] == "care"
    assert na(PK_HEAVY, None, "coverage")["action"] == "care"  # no sales on a network problem, even with a fit
    assert na(SETTLED, None, "money")["action"] == "pause"
    assert na(PK_HEAVY, None, "forgot")["action"] == "none"  # a reminder only
    assert na(PK_HEAVY, None, "price")["bundle_id"] == "HOME-40"
    assert na(PK_HEAVY, None, None)["action"] == "bundle"
    assert na(SETTLED, None, "bundle_fit")["action"] == "none"  # nothing fits better: record unmet demand
    assert na(PK_HEAVY, None, "second_sim")["action"] == "bundle"  # a real saving
    assert na(SETTLED, profile.learn(None, {"wants": ["social"]}), "other_operator")["action"] == "none"


def test_pause_has_the_published_terms_and_a_yearly_limit():
    p = catalog.PAUSE
    assert (p["price"], p["days"], p["renewals"], p["renew_price"], p["max_per_year"]) == (10, 30, 1, 10, 3)
    text = catalog.ACTION_BY_ID["pause"]["text"]
    assert "10 riyals" in text and "30 days" in text and "3 times a year" in text
    used = {**SETTLED, "pauses": [(T - timedelta(days=d)).isoformat() for d in (20, 100, 200)]}
    assert not profile.pause_fits(used, T) and profile.next_action(used, None, "travel", T)["action"] == "none"
    old = {**SETTLED, "pauses": [(T - timedelta(days=d)).isoformat() for d in (20, 100, 400)]}
    assert profile.next_action(old, None, "money", T)["action"] == "pause"


def test_no_action_is_ever_a_discount():
    for a in catalog.ACTIONS:
        assert "discount" not in a["text"].lower() and "free" not in a["text"].lower()
    for reason in [None, "travel", "money", "price", "coverage", "forgot", "second_sim"]:
        act = profile.next_action(PK_HEAVY, None, reason)
        if act["action"] == "bundle":
            assert act["offer"]["new_cost"]["bundle"] == catalog.BY_ID[act["bundle_id"]]["price"]


# ------------------------------------------------------------------------------------------------ contact decision
def _line(**kw):
    base = {"bundle_id": "FLEX-30", "consent_calls": True, "holdout": False, "opted_out": False,
            "recharges": dates(T - timedelta(days=34), 28), "cycles": PK_HEAVY["cycles"]}
    return {**base, **kw}


def test_contact_decision_order_and_reasons():
    cd = profile.contact_decision
    assert cd(_line(), T)["decision"] == "call" and cd(_line(), T)["code"] == "missed"
    assert cd(_line(consent_calls=False), T)["code"] == "no_consent"
    assert cd(_line(opted_out=True), T)["code"] == "opted_out"
    assert cd(_line(holdout=True), T)["code"] == "holdout"
    issue = cd(_line(open_issue={"type": "coverage", "opened": "2026-12-01"}), T)
    assert issue["decision"] == "route_to_care" and "coverage" in issue["evidence"][0]
    assert cd(_line(), T, last_contact="2026-11-28T12:00:00")["code"] == "recent"
    assert cd(_line(), T, last_contact="2026-11-01T12:00:00")["code"] == "missed"  # 35 days ago is fine
    assert cd(_line(recharges=dates(T - timedelta(days=34), 28, n=2)), T)["code"] == "little_history"
    assert cd(_line(paused_until="2026-12-20"), T)["code"] == "paused"
    for d in [cd(_line(consent_calls=False), T), issue]:
        assert d["reason"] and d["evidence"]


def test_pre_recharge_calls_only_with_a_real_improvement():
    cd = profile.contact_decision
    due = dates(T - timedelta(days=26), 28)
    assert cd(_line(recharges=due), T)["code"] == "improvement"  # pays for Pakistan calls: Home Talk 40 fits
    settled = cd(_line(recharges=due, cycles=SETTLED["cycles"]), T)
    assert settled["decision"] == "dont_call" and settled["code"] == "settled"
    assert "push a settled customer away" in settled["reason"]
    ok = dates(T - timedelta(days=10), 28)
    assert cd(_line(recharges=ok, cycles=SETTLED["cycles"]), T)["code"] == "settled"
    assert cd(_line(recharges=ok), T)["code"] == "not_due"


# The 3.1 brief names three ways a prepaid customer drifts: recharging less, using another SIM more, not recharging.
def _cyc(data=3.0, local=200, out=80, inc=70):
    return {"data_gb": data, "local_min": local, "out_calls": out, "in_calls": inc, "intl_by_country": {}}


def test_drift_none_on_steady_line():
    d = profile.drift(["2026-09-01", "2026-09-29", "2026-10-27", "2026-11-24"], [_cyc(), _cyc(), _cyc()])
    assert d["signs"] == []


def test_drift_recharging_less_often():
    d = profile.drift(["2026-09-01", "2026-09-29", "2026-10-27", "2026-11-28"], [_cyc(), _cyc(), _cyc()])
    assert d["signs"] == ["recharging_less"] and d["gap_growth"] == 4


def test_drift_using_less():
    d = profile.drift([], [_cyc(), _cyc(), _cyc(data=1.5, local=100, out=40, inc=40)])
    assert "using_less" in d["signs"] and "second_sim" not in d["signs"]


def test_drift_second_sim_when_calls_out_fall_but_calls_in_hold():
    d = profile.drift([], [_cyc(), _cyc(), _cyc(out=30, inc=68)])
    assert d["signs"] == ["second_sim"] and d["out_drop"] >= profile.DRIFT_DROP


def test_seed_has_lines_with_each_drift_sign():
    from backend import seed
    import random
    rng = random.Random(7)
    signs = {s for i in range(1, 400) for s in profile.drift([], seed._drift(i, seed._cycles(
        rng, seed.ARCHETYPES[0][1], "PK", 3.0, 200, 60)))["signs"]}
    assert {"using_less", "second_sim"} <= signs


def test_left_the_country_is_not_called():
    """A final exit or an expired residency means the line is gone, not churned: no call, and it stays out of
    the comparison group so the lift is measured only on customers who could still recharge."""
    cd = profile.contact_decision
    gone = cd(_line(kyc={"exit": "final", "exit_date": "2026-11-20"}, holdout=True), T)
    assert (gone["decision"], gone["code"]) == ("dont_call", "left_country")
    expired = cd(_line(kyc={"residency_expiry": "2026-11-01"}), T)
    assert expired["code"] == "left_country"
    away = cd(_line(kyc={"exit": "reentry", "residency_expiry": "2027-06-01"}), T)
    assert away["code"] != "left_country"


def test_daily_capacity_and_priority():
    """Capacity follows its derivation; overdue lines go first, then the larger spend; the rest wait."""
    assert profile.daily_capacity(3) == profile.CALL_CHANNELS * profile.CALL_HOURS * 20
    cands = [{"id": "a", "code": "improvement", "spend": 120}, {"id": "b", "code": "missed", "spend": 30},
             {"id": "c", "code": "missed", "spend": 90}]
    today, queued = profile.prioritise(cands, 2)
    assert [c["id"] for c in today] == ["c", "b"] and [c["id"] for c in queued] == ["a"]
