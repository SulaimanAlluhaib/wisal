"""The learning engine: weighted beliefs, shrinkage, experiments and campaigns (backend/engine.py)."""

from datetime import date, timedelta

from backend import engine, measure, profile

T = date(2026, 12, 8)


def call(id_, days_ago, **record):
    return {"id": id_, "created": (T - timedelta(days=days_ago)).isoformat() + "T10:00:00", "record": record}


def test_no_calls_belief_is_the_group_mix():
    b = engine.beliefs([], {"travel": 0.5, "money": 0.3, "price": 0.2})
    assert b["from_group_only"] and b["leading"] is None
    assert [r["belief"] for r in b["reasons"]] == [0.5, 0.3, 0.2]


def test_one_clear_answer_leads_but_is_not_certain():
    said = engine.statements([call("C1", 0, quiet_reason="travel")], T)
    b = engine.beliefs(said, {"money": 0.6, "travel": 0.1, "price": 0.3})
    top = b["reasons"][0]
    assert top["reason"] == "travel" and 0.5 < top["belief"] < 0.6  # (1 + 0.1) / 2 = 0.55


def test_two_fresh_agreeing_calls_reach_seventy_percent():
    said = engine.statements([call("C1", 0, quiet_reason="travel"), call("C2", 0, quiet_reason="travel")], T)
    b = engine.beliefs(said, {"travel": 0.1, "money": 0.9})
    assert b["reasons"][0]["belief"] == 0.7  # (2 + 0.1) / 3


def test_a_statement_halves_in_weight_after_the_half_life():
    s = engine.statements([call("C1", engine.HALF_LIFE_DAYS, quiet_reason="money")], T)[0]
    assert abs(s["weight"] - 0.5) < 0.01


def test_a_contradiction_is_kept_and_shown_not_overwritten():
    said = engine.statements([call("C1", 40, quiet_reason="money"), call("C2", 2, quiet_reason="travel")], T)
    b = engine.beliefs(said, {})
    assert b["conflicts"] == [{"earlier": "money", "earlier_when": said[0]["when"], "later": "travel",
                               "later_when": said[1]["when"]}]
    assert {r["reason"] for r in b["reasons"]} == {"money", "travel"}


def test_low_confidence_weighs_less_and_is_marked():
    said = engine.statements([call("C1", 0, quiet_reason="money", confidence={"quiet_reason": 0.5})], T)
    assert said[0]["weight"] == 0.5 and said[0]["check"]
    assert engine.beliefs(said, {})["needs_check"] == 1


def test_shrink_pulls_noisy_groups_harder():
    out = engine.shrink([(0.10, 0.0001), (0.10, 0.01), (-0.02, 0.0001)], overall=0.04)
    (big, k_big), (small, k_small), _ = out
    assert k_big > k_small
    assert abs(big - 0.10) < abs(small - 0.10)


def test_shrink_with_no_real_spread_returns_the_overall():
    out = engine.shrink([(0.05, 0.01), (0.03, 0.01)], overall=0.04)
    assert all(abs(e - 0.04) < 0.001 for e, _ in out)


def test_sample_size_matches_the_formula():
    # (1.96 + 0.84)^2 x (0.25 + 0.2499) / 0.032^2 ~ 3,830 lines per arm at a 50% base rate
    assert 3800 < engine.sample_size(0.5, 3.2) < 3860


def test_bandit_keeps_exploring_and_shares_add_up():
    cohort = engine.build_experiment(seed=3, n=4000)
    b = engine.bandit(cohort)
    shares = b["next_share"]
    assert abs(sum(shares.values()) - 1) < 0.01
    assert min(shares["reason_first"], shares["offer_first"]) >= engine.EXPLORE_FLOOR * (1 - engine.ARM_SHARE["holdout"]) - 0.001
    assert shares["holdout"] == round(engine.ARM_SHARE["holdout"], 3)


def test_uplift_flags_the_group_a_call_hurts():
    rows = {r["group"]: r for r in engine.uplift_by_group(engine.build_experiment())}
    assert rows["hi·weekly"]["decision"] == "dont_call"
    assert rows["ur·monthly"]["decision"] == "call"
    assert all(0 <= r["own_weight"] <= 1 for r in rows.values())


def test_every_planted_arm_is_measured_against_the_never_called_group():
    ab = engine.ab_test(engine.build_experiment())
    assert set(ab["vs_holdout"]) == {"reason_first", "offer_first"}
    assert ab["break_even_pp"] == measure.BREAK_EVEN_PP


def test_arm_assignment_is_stable():
    shares = {"a": 0.5, "b": 0.5}
    assert engine.arm_for("L-1", "x", shares) == engine.arm_for("L-1", "x", shares)


def view(id_, status, decision, code, lang="ur", interval=28):
    return {"id": id_, "lang": lang, "rhythm": {"status": status, "interval": interval},
            "decision": {"decision": decision, "code": code}}


def test_campaign_calls_only_what_the_contact_decision_allows():
    views = [view("A", "missed", "call", "missed"), view("B", "missed", "dont_call", "no_consent"),
             view("C", "missed", "dont_call", "holdout"), view("D", "ok", "dont_call", "settled"),
             view("E", "missed", "call", "missed", lang="hi", interval=7)]
    uplift = [{"group": "hi·weekly", "decision": "dont_call"}]
    plan = engine.campaign_plan(views, {"status": ["missed"], "use_uplift": True}, uplift, engine.ARM_SHARE)
    assert plan["matched"] == 4 and plan["calls"] == 1 and plan["arms"]["holdout"] == 1
    assert plan["skipped_by_uplift"] == 1
    assert plan["cost_sar"] == round(measure.CALL_MINUTES * measure.AI_COST_SAR_PER_MIN, 2)


def test_contact_decision_shows_every_rule_it_checked():
    line = {"consent_calls": True, "opted_out": True, "recharges": [], "bundle_id": "FLEX-30"}
    d = profile.contact_decision(line, T)
    assert [c["rule"] for c in d["checks"]] == ["Consent to calls", "Not opted out"]
    assert d["checks"][-1]["passed"] is False
