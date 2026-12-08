from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from backend import db, service
from backend.main import app
from shared import clock

AUTH = {"Authorization": "Bearer dev-service-token-change-me"}


@pytest.fixture()
def client(world):
    return TestClient(app)


def test_stage_lines(client):
    imran = client.get("/api/lines/L-0001").json()
    rahim = client.get("/api/lines/L-0002").json()
    for v in (imran, rahim):  # recharged every 28, 29, 27 days; now 6 days past the expected date
        assert v["rhythm"]["status"] == "missed" and v["rhythm"]["days_to"] == -6 and v["rhythm"]["interval"] == 28
        assert v["rhythm"]["regularity"] == 1.0 and v["due_call"] == "missed_recharge"
        assert v["decision"]["decision"] == "call" and v["can_call"]
    assert imran["lang"] == "ur" and imran["offer"]["bundle_id"] is None and imran["extra_spend"] < 15
    assert rahim["lang"] == "bn" and rahim["offer"]["bundle_id"] == "HOME-40" and rahim["extra_spend"] >= 50
    decisions = {i: client.get(f"/api/lines/L-000{i}").json()["decision"] for i in (3, 4, 5)}
    assert decisions[3]["code"] == "opted_out" and client.get("/api/lines/L-0003").json()["name"] == "Mariam"
    assert decisions[4]["decision"] == "route_to_care"
    assert decisions[5]["code"] == "settled"


def test_stage_reasons_lead_to_the_stage_actions(client):
    from backend import profile

    imran, rahim = db.get_line("L-0001"), db.get_line("L-0002")
    assert profile.next_action(imran, None, "travel")["action"] == "pause"
    assert profile.next_action(rahim, None, "price")["bundle_id"] == "HOME-40"
    assert client.get("/api/lines/L-0004").json()["action"]["action"] == "care"


def test_dashboard_numbers_are_consistent(client):
    d = client.get("/api/dashboard").json()
    L, C = d["lines"], d["calls"]
    assert L["due"] + L["missed"] + L["lapsed"] + L["ok"] == L["total"]
    assert C["accepted"] <= C["offered"] <= C["total"] and C["kept"] <= C["kept_known"] <= C["accepted"]


def test_contact_rules():
    line = db.get_line("L-0001")
    late = datetime(2026, 12, 6, 23, 0, tzinfo=clock.RIYADH)
    assert service.can_call(line, "pre_recharge", now=late) == (False, service.can_call(line, "pre_recharge", now=late)[1])
    assert not service.can_call(line, "pre_recharge", now=late)[0]
    assert service.can_call(line, "pre_recharge", now=datetime(2026, 12, 6, 17, 0, tzinfo=clock.RIYADH))[0]
    assert not service.can_call({**line, "consent_calls": False}, "pre_recharge", check_hours=False)[0]
    assert not service.can_call({**line, "holdout": True}, "pre_recharge", check_hours=False)[0]
    assert not service.can_call({**line, "opted_out": True}, "pre_recharge", check_hours=False)[0]


def test_internal_needs_the_service_token(client):
    assert client.post("/internal/heartbeat", json={}).status_code == 401
    assert client.post("/internal/heartbeat", json={}, headers=AUTH).status_code == 200


def _new_call(world, monkeypatch, line_id="L-0001"):
    monkeypatch.setattr(service, "can_call", lambda *a, **k: (True, ""))
    return service.new_call(line_id, None, None)


def test_call_lifecycle_updates_profile_and_dashboard(client, monkeypatch, world):
    before = client.get("/api/dashboard").json()["calls"]
    call = _new_call(world, monkeypatch, "L-0002")
    ctx = client.get(f"/internal/calls/{call['id']}/context", headers=AUTH).json()
    assert ctx["language_code"] == "bn-BD" and ctx["offer"]["bundle_id"] == "HOME-40" and "HOME-40" in ctx["bundle_ids"]
    client.post(f"/internal/calls/{call['id']}/log", headers=AUTH,
                json={"turns": [{"who": "person", "text": "جی", "t": 1}], "events": [], "status": "in_progress"})
    body = {"language_confirmed": True, "likes": ["coverage", "nonsense"], "dislikes": ["intl_minutes"],
            "wants": ["more_intl"], "want_countries": ["BD"], "agent_offered": "HOME-40", "offer_response": "accepted",
            "summary_ar": "وافق"}
    r = client.post(f"/internal/calls/{call['id']}/watchdog", headers=AUTH, json=body).json()
    assert "offer" not in r  # the planned offer already fits what he said
    # REPLACE semantics: sending the same picture twice counts once
    client.post(f"/internal/calls/{call['id']}/watchdog", headers=AUTH, json=body)
    client.post(f"/internal/calls/{call['id']}/end", headers=AUTH)
    line = client.get("/api/lines/L-0002").json()
    assert line["learned"]["likes"] == {"coverage": 1} and line["learned"]["dislikes"] == {"intl_minutes": 1}
    assert line["decision"]["code"] == "recent"  # just contacted: no second call within 14 days
    assert line["pending_bundle"] == "HOME-40" and line["lang_confirmed"]
    after = client.get("/api/dashboard").json()["calls"]
    assert after["total"] == before["total"] + 1 and after["accepted"] == before["accepted"] + 1
    assert after["offered"] == before["offered"] + 1


def test_changed_wants_produce_an_offer_update(client, monkeypatch, world):
    call = _new_call(world, monkeypatch, "L-0002")
    r = client.post(f"/internal/calls/{call['id']}/watchdog", headers=AUTH,
                    json={"wants": ["more_data", "social"], "offer_response": "not_offered"}).json()
    assert r["offer"]["bundle_id"] not in (None, "HOME-40", "FLEX-30")


def test_call_refused_without_livekit(client):
    r = client.post("/api/calls", json={"line_id": "L-0001"})
    assert r.status_code in (409, 503)  # outside hours -> 409; inside but no LiveKit -> 503


def test_regions_cover_the_map_and_filter_the_dashboard(client):
    import json
    from pathlib import Path

    shapes = {r["key"] for r in json.loads((Path(__file__).parent.parent / "console/data/saudi.json").read_text("utf-8"))["regions"]}
    d = client.get("/api/dashboard").json()
    assert set(d["regions"]) <= shapes and len(d["regions"]) == 13
    assert sum(r["lines"] for r in d["regions"].values()) == d["lines"]["total"]
    m = client.get("/api/dashboard?region=makkah").json()
    assert m["lines"]["total"] == d["regions"]["makkah"]["lines"] and m["calls"]["total"] == d["regions"]["makkah"]["calls"]
    small = [r for r in d["regions"].values() if r["offered"] < 10]
    assert all(r["accept_rate"] is None for r in small)  # no verdict on a tiny sample


def test_lines_filters(client):
    out = client.get("/api/lines?region=makkah&status=missed").json()
    assert out["lines"] and all(x["region"] == "makkah" and x["rhythm"]["status"] == "missed" for x in out["lines"])
    assert out["counts"]["missed"] == out["total"]
    assert client.get("/api/lines?q=imran").json()["lines"][0]["id"] == "L-0001"


def test_travel_mid_call_gets_the_pause_and_accepting_it_pauses_the_line(client, monkeypatch, world):
    call = _new_call(world, monkeypatch, "L-0002")
    ctx = client.get(f"/internal/calls/{call['id']}/context", headers=AUTH).json()
    assert ctx["action_ids"] == ["pause", "care"] and any("10 riyals" in a for a in ctx["actions"])
    r = client.post(f"/internal/calls/{call['id']}/watchdog", headers=AUTH,
                    json={"quiet_reason": "travel", "offer_response": "not_offered"}).json()
    assert r["action"]["type"] == "pause" and "30 days" in r["action"]["text"] and "offer" not in r
    again = client.post(f"/internal/calls/{call['id']}/watchdog", headers=AUTH,
                        json={"quiet_reason": "travel", "offer_response": "not_offered"}).json()
    assert "action" not in again  # told once
    client.post(f"/internal/calls/{call['id']}/log", headers=AUTH,
                json={"turns": [{"who": "person", "text": "ji", "t": 1}], "events": [], "status": "in_progress"})
    client.post(f"/internal/calls/{call['id']}/watchdog", headers=AUTH,
                json={"quiet_reason": "travel", "agent_offered": "pause", "offer_response": "accepted"})
    client.post(f"/internal/calls/{call['id']}/end", headers=AUTH)
    line = client.get("/api/lines/L-0002").json()
    assert line["paused_until"] and line["pending_bundle"] is None
    assert client.get(f"/api/calls/{call['id']}").json()["offer_action"]["id"] == "pause"


def test_coverage_mid_call_goes_to_care_not_sales(client, monkeypatch, world):
    call = _new_call(world, monkeypatch, "L-0002")
    r = client.post(f"/internal/calls/{call['id']}/watchdog", headers=AUTH,
                    json={"quiet_reason": "coverage", "offer_response": "not_offered"}).json()
    assert r["action"]["type"] == "care" and "offer" not in r


def test_can_call_follows_the_contact_decision(client):
    line = db.get_line("L-0001")
    issue = {**line, "open_issue": {"type": "coverage", "opened": "2026-12-01"}}
    ok, why = service.can_call(issue, "missed_recharge", check_hours=False)
    assert not ok and "care team" in why
    out = client.get("/api/lines?status=&decision=route_to_care").json()
    assert all(x["decision"]["decision"] == "route_to_care" for x in out["lines"])
    view = client.get("/api/lines/L-0001").json()
    assert view["can_call"] == (view["decision"]["decision"] == "call") and view["decision"]["evidence"]


def test_dashboard_every_metric(client):
    d = client.get("/api/dashboard").json()
    L, D = d["lines"], d["decisions"]
    assert D["call"] + D["dont_call"] + D["route_to_care"] == L["total"]
    assert sum(r["n"] for r in D["by_reason"]) == L["total"] and D["route_to_care"] >= 1
    assert d["discounts_offered"] == 0 and set(d["actions"]) == {"bundle", "pause", "care", "none"}
    assert d["actions"]["pause"]["offered"] > 0 and d["actions"]["care"]["offered"] > 0
    assert sum(a["calls"] for a in d["actions"].values()) == d["calls"]["total"]
    rk = d["reason_known"]
    assert 0 < rk["known"] <= rk["contacted_drifting"]
    assert d["guard"]["corrections"] >= d["guard"]["calls_corrected"] > 0
    ai = d["ai_cost"]
    assert ai["estimate"] and ai["sar_per_min"] == 0.75 and ai["per_call_sar"] == round(ai["avg_minutes"] * 0.75, 2)
    assert d["languages"]["confirmed"] + d["languages"]["guessed"] == L["total"]


def test_small_groups_are_hidden(client):
    d = client.get("/api/dashboard?region=baha").json()
    for key in ("by_bundle", "by_area", "by_lang"):
        assert all(r["calls"] >= 3 for r in d[key])
    assert all(r["lines"] >= 3 for r in d["languages"]["rows"])
    assert sum(d["hidden"].values()) > 0  # a small region has groups below 3: hidden, never shown
    for r in client.get("/api/dashboard").json()["regions"].values():
        if r["calls"] < 3:
            assert r["top_dislike"] is None and r["top_quiet"] is None


def test_measurement_endpoint(client):
    m = client.get("/api/measurement").json()
    assert m["synthetic"] and m["break_even_pp"] == 3.2 and m["arms"]["holdout"]["n"] > 100


def test_profile_facts_say_how_we_know(client, monkeypatch, world):
    imran = client.get("/api/lines/L-0001").json()
    src = {f["fact"]: f["source"] for f in imran["facts"]}
    assert src["Recharge rhythm"] == "observed" and src["Call language"] == "guessed"
    call = _new_call(world, monkeypatch, "L-0001")
    client.post(f"/internal/calls/{call['id']}/log", headers=AUTH,
                json={"turns": [{"who": "person", "text": "ji", "t": 1}], "events": [], "status": "in_progress"})
    client.post(f"/internal/calls/{call['id']}/watchdog", headers=AUTH,
                json={"language_confirmed": True, "quiet_reason": "travel", "offer_response": "not_offered"})
    client.post(f"/internal/calls/{call['id']}/end", headers=AUTH)
    facts = client.get("/api/lines/L-0001").json()["facts"]
    stated = [f for f in facts if f["source"] == "customer_stated"]
    assert {f["fact"] for f in stated} >= {"Call language", "Why they went quiet"}
    assert all(f["call"] == call["id"] for f in stated)


def test_console_pages_and_footer(client):
    html = client.get("/").text
    assert "Synthetic data." in html and "inside Saudi Arabia" in html and "outside KSA" in html
    js = client.get("/static/app.js").text
    for needle in ("measurePanel", "Discounts offered", "Why we call / why not", "fewer than 3, hidden",
                   "Synthetic: effect planted to show the method, not a result.", "every assigned line counts"):
        assert needle.lower() in js.lower(), needle


def test_line_carries_engine_view(client):
    """The five-step line page reads these: every bundle's 28-day cost, the rule ladder, beliefs and the group."""
    v = client.get("/api/lines/L-0002").json()
    costs = v["bundle_costs"]
    assert [c["total"] for c in costs] == sorted(c["total"] for c in costs)
    assert sum(c["current"] for c in costs) == 1 and sum(c["best"] for c in costs) <= 1
    assert next(c for c in costs if c["current"])["extra"] >= 50  # Rahim pays for Bangladesh calls outside his bundle
    checks = v["decision"]["checks"]
    assert checks and all(c["passed"] for c in checks[:-1]) and checks[-1]["rule"]
    assert v["stratum"]["key"] == "bn·monthly" and v["beliefs"]["reasons"]
    mariam = client.get("/api/lines/L-0003").json()["decision"]["checks"]
    assert not mariam[-1]["passed"]  # the ladder stops at the opt-out


def test_engine_page_and_campaign(client):
    e = client.get("/api/engine").json()
    assert e["experiment"]["synthetic"] and e["experiment"]["ab"]["break_even_pp"] == 3.2
    assert all(c["why"] for c in e["constants"])
    plan = client.post("/api/engine/campaign", json={"name": "t", "status": ["missed"], "use_uplift": True, "use_bandit": True}).json()
    assert plan["calls"] == sum(n for a, n in plan["arms"].items() if a != "holdout")
    assert plan["calls"] <= plan["matched"] and plan["cost_sar"] == plan["calls"] * 2.25


def test_console_loads_v3_pages(client):
    html = client.get("/").text
    assert html.index("/static/v3.js") < html.index("/static/app.js")
    js = client.get("/static/v3.js").text
    assert "async function overview" in js and "async function engineView" in js


def test_no_dearer_bundle_mid_call_for_a_customer_who_said_price(client, monkeypatch, world):
    """Rahim stopped because of price: «more minutes» must not swap Home Talk 40 for a dearer bundle."""
    call = _new_call(world, monkeypatch, "L-0002")
    r = client.post(f"/internal/calls/{call['id']}/watchdog", headers=AUTH,
                    json={"quiet_reason": "price", "wants": ["more_local", "more_intl"],
                          "offer_response": "not_offered"}).json()
    assert "offer" not in r  # Home Talk 40 stays on the table
    r2 = client.post(f"/internal/calls/{call['id']}/watchdog", headers=AUTH,
                     json={"wants": ["more_local", "more_intl"], "offer_response": "not_offered"}).json()
    assert r2.get("offer", {}).get("bundle_id") != "HOME-40"  # without a price complaint the better fit still comes
