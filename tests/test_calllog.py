"""The call log's measurements (backend/calllog.py), on a made-up call with known problems."""

from backend import calllog

T0 = 1000.0


def ev(t, type_, **kw):
    return {"type": type_, "t": T0 + t, **kw}


def make(**over):
    events = [ev(0, "call.started"), ev(1, "agent.speaking"), ev(6, "agent.stopped"),
              ev(7, "person.speaking"), ev(12, "person.stopped"),
              ev(12.5, "agent.speaking"), ev(14, "person.speaking"), ev(16, "agent.stopped"), ev(18, "person.stopped"),
              ev(22, "agent.speaking"), ev(25, "agent.stopped"),        # 4 s slow reply after 18
              ev(33, "person.speaking"), ev(35, "person.stopped"),      # 8 s dead air after 25
              ev(36, "agent.speaking"), ev(40, "agent.stopped"),
              ev(30, "watchdog.correction", why="price wrong", said="بعشرة"),
              ev(41, "error", source="RealtimeModel", kind="APIError", detail="1011", recoverable=False),
              ev(42, "call.closing_said")]
    turns = [{"who": "agent", "text": "هلا والله ماجد، يناسبك نسولف دقيقتين؟", "t": T0 + 6},
             {"who": "person", "text": "إيه تفضل.", "t": T0 + 12},
             {"who": "agent", "text": "يعني لو", "t": T0 + 16},
             {"who": "person", "text": "النت يخلص بسرعة.", "t": T0 + 18},
             {"who": "agent", "text": "يعطيك العافية ماجد، في أمان الله!", "t": T0 + 40}]
    record = {"likes": ["coverage"], "dislikes": ["data"], "wants": ["more_data"], "language_confirmed": True}
    return {"id": "C-test", "status": "ended", "lang": "ar", "kind": "pre_recharge", "events": sorted(events, key=lambda e: e["t"]),
            "turns": turns, "record": record, "offer_id": "MAX-115", "offer_response": "accepted", **over}


def kinds(call):
    return [p["kind"] for p in calllog.detail(call)["problems"]]


def test_finds_each_kind_of_problem_at_its_second():
    d = calllog.detail(make())
    k = [p["kind"] for p in d["problems"]]
    assert k.count("talk_over") == 1 and "customer talked over the agent for 2.0 s" in d["problems"][k.index("talk_over")]["text"]
    assert "slow_reply" in k and "dead_air" in k and "correction" in k and "error" in k and "cut_off" in k
    assert next(p for p in d["problems"] if p["kind"] == "cut_off")["t"] == 16.0
    assert d["health"] == "broken"  # a non-recoverable error
    assert d["ended_label"] == "Agent said goodbye" and d["answered"] and d["likes"] == ["coverage"]
    assert d["agent"][0] == [1.0, 6.0] and not d["spans_estimated"]


def test_a_clean_call_is_clean():
    call = make()
    call["events"] = [e for e in call["events"] if e["type"] not in ("watchdog.correction", "error")]
    call["events"] = [e for e in call["events"] if not (14 <= e["t"] - T0 <= 18 and e["type"].startswith("person"))]
    call["events"] += [ev(16.5, "person.speaking"), ev(18, "person.stopped")]
    call["events"].sort(key=lambda e: e["t"])
    call["turns"][2]["text"] = "يعني لو باقتك فيها نت أكثر؟"
    assert "talk_over" not in kinds(call) and "cut_off" not in kinds(call)


def test_no_answer_and_no_opening_are_broken():
    call = make(events=[ev(0, "call.started"), ev(30, "call.person_left")], turns=[])
    d = calllog.detail(call)
    assert {"no_answer", "no_open"} <= {p["kind"] for p in d["problems"]} and d["health"] == "broken"
    assert d["ended_label"] == "Customer hung up"


def test_failed_test_checks_are_listed():
    call = make(checks=[{"key": "offer_response", "ok": False, "expected": "accepted", "got": "thinking"}])
    assert "test_failed" in kinds(call)


def test_older_calls_without_stop_events_still_get_spans():
    call = make()
    call["events"] = [e for e in call["events"] if e["type"] != "agent.stopped"]
    d = calllog.detail(call)
    assert d["spans_estimated"] and d["agent"] and all(b > a for a, b in d["agent"])


def test_voice_spans_from_audio_levels_join_short_pauses():
    import numpy as np

    lvl = np.zeros(100)
    lvl[10:20] = 3000   # 0.5-1.0 s
    lvl[24:30] = 3000   # a 0.2 s pause: same sentence
    lvl[60:62] = 3000   # 0.1 s click: too short to be speech
    assert calllog._voiced(lvl) == [[0.5, 1.5]]
