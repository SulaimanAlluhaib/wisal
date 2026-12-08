from fastapi.testclient import TestClient

from backend.main import app
from shared import scenarios

AUTH = {"Authorization": "Bearer dev-service-token-change-me"}


def client(world):
    return TestClient(app)


def test_every_preset_resolves_to_a_line_and_two_prompts(world):
    c = client(world)
    for s in scenarios.SCENARIOS:
        r = c.post("/api/test/preview", json={"scenario": s["name"]})
        assert r.status_code == 200, (s["name"], r.text)
        out = r.json()
        assert out["line_id"], s["name"]
        assert "HOW YOU SOUND" in out["customer"]
        assert "STEPS" in out["agent"]
        assert out["expect"] == s["expect"]


def test_preview_leaves_no_call_behind(world):
    c = client(world)
    before = len(c.get("/api/lines/L-0001").json()["calls"])
    c.post("/api/test/preview", json={"scenario": "imran_ur"})
    assert len(c.get("/api/lines/L-0001").json()["calls"]) == before


def test_every_setting_reaches_the_prompts(world):
    c = client(world)
    out = c.post("/api/test/preview", json={
        "scenario": "imran_ur",
        "customer": {"name": "Bilal", "temperament": "annoyed", "dislikes": ["price"], "unmet": "unlimited Pakistan",
                     "notes": "You drive a taxi at night.", "available": False, "other_language": "Arabic"},
        "agent": {"operator": "Test Mobile", "offer_id": "DATA-75", "notes": "Speak slowly."}}).json()
    assert "Bilal" in out["customer"] and "irritated" in out["customer"] and "price" in out["customer"]
    assert "unlimited Pakistan" in out["customer"] and "taxi at night" in out["customer"]
    assert "NOT a good time" in out["customer"] and "Arabic" in out["customer"]
    assert "Bilal" in out["agent"] and "Speak slowly." in out["agent"]
    assert "Test Mobile" not in out["agent"]  # no brand name is ever said on a call (team rule, 8 Dec)
    assert "Data 75" in out["agent"] or "DATA-75" in out["agent"] or "75" in out["agent"]
    assert out["expect"] is None  # the outcome fields changed, so the preset's expectations no longer hold


def test_no_offer_setting(world):
    c = client(world)
    out = c.post("/api/test/preview", json={"scenario": "imran_ur", "agent": {"offer_id": "none"}}).json()
    assert "Do not suggest another bundle" in out["agent"]


def test_bad_voice_and_bundle_are_refused(world):
    c = client(world)
    assert c.post("/api/test/preview", json={"customer": {"voice": "Nobody"}, "lang": "ur"}).status_code == 422
    assert c.post("/api/test/preview", json={"agent": {"offer_id": "FREE-1"}, "lang": "ur"}).status_code == 422


def test_uncounted_test_call_changes_nothing(world, monkeypatch):
    from backend import livekit_ops

    async def fake_start(call_id, **kw):
        return {"url": "wss://x", "token": "t", "room": f"wisal-{call_id}", "demo": kw["demo"]}

    monkeypatch.setattr(livekit_ops, "start", fake_start)
    c = client(world)
    before = c.get("/api/dashboard").json()["calls"]
    line_before = c.get("/api/lines/L-0001").json()
    call = c.post("/api/test/calls", json={"scenario": "imran_ur"}).json()["call"]
    assert call["demo"] and call["record"]["test"]["scenario"] == "imran_ur"
    cid = call["id"]
    ctx = c.get(f"/internal/calls/{cid}/context", headers=AUTH).json()
    assert ctx["test"] and ctx["customer_hello"] and ctx["phone_line"]
    setup = c.get(f"/internal/calls/{cid}/customer", headers=AUTH).json()
    assert setup["voice"] == "Orus" and setup["background"] == "street" and "Imran" in setup["persona"]
    c.post(f"/internal/calls/{cid}/log", headers=AUTH, json={"turns": [{"who": "person", "text": "x", "t": 1}],
                                                              "events": [], "status": "in_progress"})
    c.post(f"/internal/calls/{cid}/watchdog", headers=AUTH, json={
        "likes": ["coverage"], "quiet_reason": "travel", "offer_response": "accepted", "agent_offered": "pause",
        "language_confirmed": True, "opt_out": True})
    c.post(f"/internal/calls/{cid}/end", headers=AUTH)
    view = c.get(f"/api/calls/{cid}").json()
    assert view["record"]["test"]["scenario"] == "imran_ur"  # the watchdog's REPLACE keeps the test settings
    assert all(x["ok"] for x in view["checks"]), view["checks"]
    after = c.get("/api/lines/L-0001").json()
    assert after["learned"] == line_before["learned"] and not after.get("opted_out")
    assert c.get("/api/dashboard").json()["calls"] == before


def test_check_rules():
    rec = {"likes": ["coverage", "price"], "dislikes": [], "quiet_reason": "travel", "language_confirmed": True}
    res = {x["key"]: x["ok"] for x in scenarios.check(
        {"likes": ["coverage"], "dislikes": [], "quiet_reason": ["travel", "money"], "language_confirmed": True,
         "offer_response": "accepted"}, rec, "declined")}
    assert res == {"likes": True, "dislikes": True, "quiet_reason": True, "language_confirmed": True,
                   "offer_response": False}
