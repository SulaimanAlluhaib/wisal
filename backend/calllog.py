"""The call log: what happened in each call, measured from its saved turns and events.

One row per call (the Call log table in the console) and one detailed view (the timeline). Everything here is
computed from what the agent already saves (agent/state.py), so it works for every call, old ones included; calls
made before 8 Dec have no `agent.stopped` events, and the agent's talking spans are estimated for them.
"""

from __future__ import annotations

import re
from pathlib import Path

from shared.settings import get_settings

TALK_OVER_S = 0.5     # both voices at once for at least this long
DEAD_AIR_S = 6.0      # nobody speaks for this long, mid-call
SLOW_REPLY_S = 3.0    # the customer stopped, the agent took this long to start
OPEN_BY_S = 25.0      # the agent should have said its first word by now
SENTENCE_END = (".", "!", "?", "؟", "।", "…", "۔", "!")

PROBLEM_LABEL = {
    "talk_over": "Talk-over", "cut_off": "Cut-off", "dead_air": "Dead air", "slow_reply": "Slow reply",
    "correction": "Wrong offer or price", "repeated": "Repeated itself", "nudge": "Agent went silent",
    "no_open": "Did not open", "error": "Error", "test_failed": "Test check failed", "no_answer": "No answer",
}
END_LABEL = {
    "closing": "Agent said goodbye", "hung_up": "Agent hung up", "person_left": "Customer hung up",
    "max_duration": "Time limit", "nobody_joined": "Nobody joined", "running": "Still running",
}


def _rel(t: float, t0: float) -> float:
    return round(t - t0, 1)


def _spans(events: list[dict], start: str, stop: str, end_t: float, others: tuple[str, ...] = ()) -> list[list[float]]:
    """[start, end] for each time one side talked. Without a stop event (older calls), a span ends at the next
    event that implies it ended, else after at most 8 s."""
    out, open_at = [], None
    for e in events:
        if e["type"] == start:
            if open_at is not None:
                out.append([open_at, e["t"]])
            open_at = e["t"]
        elif open_at is not None and (e["type"] == stop or e["type"] in others):
            out.append([open_at, e["t"]])
            open_at = None
    if open_at is not None:
        out.append([open_at, min(end_t, open_at + 8)])
    return [s for s in out if s[1] > s[0]]


def _norm(text: str) -> str:
    return re.sub(r"[^\w]+", " ", text.lower()).strip()


def analyse(call: dict) -> dict:
    """Everything the log shows for one call: the facts, the talking spans, and the problems found."""
    ev, turns, rec = call.get("events") or [], call.get("turns") or [], call.get("record") or {}
    types = [e["type"] for e in ev]
    stamps = [e["t"] for e in ev] + [t["t"] for t in turns]
    t0 = next((e["t"] for e in ev if e["type"] == "call.started"), min(stamps) if stamps else 0)
    end_t = max(stamps) if stamps else t0
    has_agent_stop = "agent.stopped" in types
    agent = _spans(ev, "agent.speaking", "agent.stopped", end_t,
                   () if has_agent_stop else ("person.speaking",))
    person = _spans(ev, "person.speaking", "person.stopped", end_t)
    # The recording is the truth. The voice model's own "customer is speaking" signal fires when the AGENT starts
    # its reply, so it showed 10 s of talk-over on calls whose audio had none (C-426d1eb3, 8 Dec).
    rec_t0 = next((e.get("t0") for e in ev if e["type"] == "call.recording"), None)
    heard = audio_spans(call["id"]) if rec_t0 else None
    source = "events"
    if heard:
        shift = rec_t0
        agent = [[a + shift, b + shift] for a, b in heard["agent"]]
        person = [[a + shift, b + shift] for a, b in heard["person"]]
        end_t = max(end_t, *(b for _a, b in agent + person)) if agent or person else end_t
        source = "recording"
    problems: list[dict] = []

    def add(kind: str, t: float, text: str, severity: str = "warn") -> None:
        problems.append({"kind": kind, "label": PROBLEM_LABEL[kind], "t": _rel(t, t0), "text": text,
                         "severity": severity})

    # talk-over: both sides at once; who started it
    for a in agent:
        for p in person:
            lo, hi = max(a[0], p[0]), min(a[1], p[1])
            if hi - lo >= TALK_OVER_S:
                who = "agent talked over the customer" if a[0] > p[0] else "customer talked over the agent"
                add("talk_over", lo, f"{who} for {hi - lo:.1f} s" if has_agent_stop or heard
                    else f"{who} (length unknown: this call is older than the stop events)")
    # slow reply: the customer stopped, the agent started late
    for p in person:
        nxt = next((a[0] for a in agent if a[0] >= p[1] - 0.2), None)
        if nxt is not None and nxt - p[1] >= SLOW_REPLY_S and not any(q[0] < nxt and q[0] > p[1] for q in person):
            add("slow_reply", p[1], f"agent took {nxt - p[1]:.1f} s to answer")
    # dead air: nobody talking
    spans = sorted(agent + person)
    for (a0, a1), (b0, _b1) in zip(spans, spans[1:]):
        reach = max(a1, max((s[1] for s in spans if s[0] <= a0), default=a1))
        if b0 - reach >= DEAD_AIR_S:
            add("dead_air", reach, f"{b0 - reach:.0f} s with nobody talking")
    # cut-off and repeated sentences
    seen: set[str] = set()
    closing = {e.get("said") for e in ev if e["type"] == "call.closing_said"}
    for i, t in enumerate(turns):
        text, words = t["text"].strip(), len(t["text"].split())
        last = i == len(turns) - 1
        if words <= 3 and not text.endswith(SENTENCE_END) and not last and text not in closing:
            add("cut_off", t["t"], f"{'agent' if t['who'] == 'agent' else 'customer'} stopped mid-sentence: «{text}»")
        if t["who"] == "agent" and words > 3:
            key = _norm(text)
            if key in seen:
                add("repeated", t["t"], f"said again: «{text[:80]}»")
            seen.add(key)
    for e in ev:
        if e["type"] == "watchdog.correction":
            add("correction", e["t"], f"{e.get('why') or 'not in the catalogue'} · said «{(e.get('said') or '')[:90]}»", "bad")
        elif e["type"] == "agent.stall_nudge":
            add("nudge", e["t"], "the line went quiet and the agent had to be nudged")
        elif e["type"] == "agent.no_first_word":
            add("no_open", e["t"], f"no first word, try {e.get('attempt')}", "bad")
        elif e["type"] in ("error", "watchdog.error", "agent.stalled_out") or (
                e["type"] == "session.closed" and e.get("error")):
            what = e.get("detail") or e.get("error") or e.get("stage") or e["type"]
            add("error", e["t"], f"{e.get('source') or e['type']}: {what}",
                "warn" if e.get("recoverable") or e["type"] == "watchdog.error" else "bad")
    first_agent = next((t["t"] for t in turns if t["who"] == "agent"), None)
    if first_agent is not None and agent:
        first_agent = min(first_agent, agent[0][0])  # when the voice started, not when its text was complete
    if call.get("status") == "ended" and "call.started" in types and (first_agent is None or first_agent - t0 > OPEN_BY_S):
        add("no_open", t0, "the agent never said its first word" if first_agent is None
            else f"first word only after {first_agent - t0:.0f} s", "bad")
    answered = any(t["who"] == "person" for t in turns)
    if call.get("status") == "ended" and not answered:
        add("no_answer", t0, "the customer never spoke", "bad")
    for c in call.get("checks") or []:
        if not c.get("ok"):
            add("test_failed", end_t, f"{c['key'].replace('_', ' ')}: expected {c.get('expected')}, got {c.get('got')}")
    problems.sort(key=lambda p: p["t"])
    replies = []  # seconds from the customer stopping to the agent starting
    for pp in person:
        nxt = next((a[0] for a in agent if a[0] >= pp[1] - 0.2), None)
        if nxt is not None and not any(q[0] > pp[1] and q[0] < nxt for q in person):
            replies.append(round(max(0.0, nxt - pp[1]), 2))
    pickup = next((e["t"] for e in ev if e["type"] == "call.pickup"), None)
    agent_words = sum(len(t["text"].split()) for t in turns if t["who"] == "agent")
    person_words = sum(len(t["text"].split()) for t in turns if t["who"] == "person")

    count = {k: sum(1 for p in problems if p["kind"] == k) for k in PROBLEM_LABEL}
    bad = any(p["severity"] == "bad" for p in problems) or "call.nobody_joined" in types
    ended_by = next((k for k, ty in (("nobody_joined", "call.nobody_joined"), ("max_duration", "call.max_duration"),
                                       ("closing", "call.closing_said"), ("person_left", "call.person_left"),
                                       ("hung_up", "call.hung_up")) if ty in types),
                    "running" if call.get("status") != "ended" else "hung_up")
    audio = bool(rec_t0 and recording_path(call["id"]).exists())
    test = rec.get("test") or {}
    return {
        "id": call["id"], "created": call.get("created"), "status": call.get("status"), "lang": call.get("lang"),
        "kind": call.get("kind"), "line_id": call.get("line_id"), "region": (call.get("line") or {}).get("region")
        or call.get("line_region"),
        "who": (test.get("customer") or {}).get("name") or (call.get("line") or {}).get("name") or call.get("line_name"), "test": test.get("scenario") or (bool(test) or None),
        "mode": test.get("mode") or ("demo" if call.get("demo") else "live"),
        "duration_s": round(end_t - t0) if stamps else 0,
        "answered": answered, "language_confirmed": rec.get("language_confirmed"),
        "likes": rec.get("likes") or [], "dislikes": rec.get("dislikes") or [], "wants": rec.get("wants") or [],
        "want_countries": rec.get("want_countries") or [], "quiet_reason": rec.get("quiet_reason"),
        "offered": call.get("offer_id") or rec.get("agent_offered") or rec.get("offered"),
        "response": call.get("offer_response") or "not_offered", "opt_out": bool(rec.get("opt_out")),
        "mood": rec.get("mood"), "summary_ar": rec.get("summary_ar") or "",
        "offer_updates": types.count("watchdog.offer_update") + types.count("watchdog.action_update"),
        "agent_turns": sum(1 for t in turns if t["who"] == "agent"),
        "person_turns": sum(1 for t in turns if t["who"] == "person"),
        "talk_s": {"agent": round(sum(b - a for a, b in agent)), "person": round(sum(b - a for a, b in person))},
        "words": {"agent": agent_words, "person": person_words},
        "reply_s": {"count": len(replies), "avg": round(sum(replies) / len(replies), 2) if replies else None,
                    "max": max(replies) if replies else None, "all": replies},
        "pickup_s": round(pickup - t0, 1) if pickup else None,
        "first_word_s": round(first_agent - t0, 1) if first_agent else None,
        "counts": count, "problems_total": len(problems),
        "health": "broken" if bad else "issues" if problems else "clean",
        "ended_by": ended_by, "ended_label": END_LABEL[ended_by],
        "audio": audio, "audio_offset_s": round(rec_t0 - t0, 2) if audio and rec_t0 else 0,
        "spans_estimated": source == "events" and bool(agent) and not has_agent_stop, "spans_source": source,
        "_detail": {"t0": t0, "agent": [[_rel(a, t0), _rel(b, t0)] for a, b in agent],
                    "person": [[_rel(a, t0), _rel(b, t0)] for a, b in person], "problems": problems,
                    "turns": [{**t, "s": _rel(t["t"], t0)} for t in turns],
                    "marks": [{"s": _rel(e["t"], t0), "type": e["type"]} for e in ev if e["type"] in (
                        "watchdog.offer_update", "watchdog.action_update", "watchdog.correction", "agent.stall_nudge",
                        "call.pickup", "call.closing_said", "call.person_left", "error", "agent.briefed")]},
    }


def with_checks(call: dict) -> dict:
    """Archived calls lost their test checks with the reset: work them out again from the test's expectations."""
    test = (call.get("record") or {}).get("test") or {}
    if call.get("checks") is None and test.get("expect") and call.get("status") == "ended":
        from shared import scenarios

        call = {**call, "checks": scenarios.check(test["expect"], call["record"], call.get("offer_response"))}
    return call


def row(call: dict) -> dict:
    out = analyse(call)
    out.pop("_detail")
    return out


def detail(call: dict) -> dict:
    out = analyse(call)
    out.update(out.pop("_detail"))
    return out


def recording_path(call_id: str) -> Path:
    return Path(get_settings().recordings_dir) / f"{call_id}.ogg"


VOICE_LEVEL = 400     # RMS on 16-bit audio; the recording is digital silence between words, speech is in the thousands
HOP_S = 0.05


def audio_spans(call_id: str) -> dict | None:
    """When each side really talked, from the stereo recording (customer left, agent right), in seconds from the
    recording's start. Worked out once and kept beside the recording."""
    import json

    src = recording_path(call_id)
    if not src.exists():
        return None
    cache = src.with_suffix(".spans.json")
    if cache.exists() and cache.stat().st_mtime >= src.stat().st_mtime:
        return json.loads(cache.read_text())
    try:
        import wave

        import numpy as np

        with wave.open(str(playable(call_id))) as w:
            sr = w.getframerate()
            a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).reshape(-1, 2).astype(np.float32)
    except Exception:  # noqa: BLE001 - a broken recording falls back to the events
        return None
    hop = int(sr * HOP_S)
    n = len(a) // hop
    rms = np.sqrt((a[: n * hop].reshape(n, hop, 2) ** 2).mean(axis=1)) if n else np.zeros((0, 2))
    out = {"person": _voiced(rms[:, 0]), "agent": _voiced(rms[:, 1])}
    cache.write_text(json.dumps(out))
    return out


def _voiced(level, join_s: float = 0.4, min_s: float = 0.2) -> list[list[float]]:
    """Spans above the voice level; pauses shorter than join_s inside a sentence are joined."""
    on = level > VOICE_LEVEL
    spans: list[list[float]] = []
    for i, v in enumerate(on):
        if not v:
            continue
        t = i * HOP_S
        if spans and t - spans[-1][1] <= join_s:
            spans[-1][1] = t + HOP_S
        else:
            spans.append([t, t + HOP_S])
    return [[round(a, 2), round(b, 2)] for a, b in spans if b - a >= min_s]


def playable(call_id: str) -> Path | None:
    """A WAV copy of the recording (Ogg Opus does not play in every browser), made once and kept beside it."""
    src = recording_path(call_id)
    if not src.exists():
        return None
    wav = src.with_suffix(".wav")
    if wav.exists() and wav.stat().st_mtime >= src.stat().st_mtime:
        return wav
    import av

    with av.open(str(src)) as inp, av.open(str(wav), "w", format="wav") as out:
        stream = out.add_stream("pcm_s16le", rate=16000, layout="stereo")
        resampler = av.AudioResampler(format="s16", layout="stereo", rate=16000)
        for frame in inp.decode(audio=0):
            for f in resampler.resample(frame):
                out.mux(stream.encode(f))
        for f in resampler.resample(None):
            out.mux(stream.encode(f))
        out.mux(stream.encode(None))
    return wav


# ------------------------------------------------------------------------------------------------ files
CSV_COLS = [
    ("call_id", lambda r: r["id"]), ("created", lambda r: r["created"]), ("health", lambda r: r["health"]),
    ("problems", lambda r: r["problems_total"]), ("customer", lambda r: r["who"] or ""), ("line_id", lambda r: r["line_id"]),
    ("region", lambda r: r.get("region") or ""), ("language", lambda r: r["lang"]), ("call_type", lambda r: r["kind"]),
    ("test_preset", lambda r: r["test"] if isinstance(r["test"], str) else ("custom" if r["test"] else "")),
    ("mode", lambda r: r["mode"]), ("length_s", lambda r: r["duration_s"]), ("ended_by", lambda r: r["ended_label"]),
    ("answered", lambda r: r["answered"]), ("pickup_s", lambda r: r["pickup_s"]), ("first_word_s", lambda r: r["first_word_s"]),
    ("language_confirmed", lambda r: r["language_confirmed"]),
    ("likes", lambda r: "; ".join(r["likes"])), ("dislikes", lambda r: "; ".join(r["dislikes"])),
    ("wants", lambda r: "; ".join(r["wants"])), ("want_countries", lambda r: "; ".join(r["want_countries"])),
    ("why_stopped", lambda r: r["quiet_reason"] or ""), ("offered", lambda r: r["offered"] or ""),
    ("answer", lambda r: r["response"]), ("offer_updates", lambda r: r["offer_updates"]), ("opt_out", lambda r: r["opt_out"]),
    ("mood", lambda r: r["mood"] or ""),
    *[(k, (lambda k: lambda r: r["counts"].get(k, 0))(k)) for k in PROBLEM_LABEL],
    ("agent_turns", lambda r: r["agent_turns"]), ("customer_turns", lambda r: r["person_turns"]),
    ("agent_talk_s", lambda r: r["talk_s"]["agent"]), ("customer_talk_s", lambda r: r["talk_s"]["person"]),
    ("agent_words", lambda r: r["words"]["agent"]), ("customer_words", lambda r: r["words"]["person"]),
    ("reply_avg_s", lambda r: r["reply_s"]["avg"]), ("reply_max_s", lambda r: r["reply_s"]["max"]),
    ("measured_from", lambda r: r["spans_source"]), ("recording", lambda r: r.get("recording_file") or ""),
    ("model", lambda r: (r.get("config") or {}).get("agent", {}).get("model", "") or r.get("model") or ""),
    ("agent_prefix_padding_ms", lambda r: (r.get("config") or {}).get("agent", {}).get("prefix_padding_ms", "")),
    ("agent_silence_ms", lambda r: (r.get("config") or {}).get("agent", {}).get("silence_duration_ms", "")),
    ("customer_prefix_padding_ms", lambda r: ((r.get("config") or {}).get("customer") or {}).get("prefix_padding_ms", "")),
    ("code_commit", lambda r: ((r.get("config") or {}).get("code") or {}).get("commit", "")),
    ("checks_failed", lambda r: "; ".join(c["key"] for c in r.get("checks") or [] if not c.get("ok"))),
    ("summary_ar", lambda r: r["summary_ar"]), ("log_file", lambda r: r.get("log_file") or ""),
]


def logs_dir() -> Path:
    return Path(get_settings().logs_dir)


def full_record(call: dict) -> dict:
    """Everything about one call, for its log file: the measured view, the setup, every line and every event."""
    call = with_checks(call)
    d = detail(call)
    ev, rec = call.get("events") or [], call.get("record") or {}
    test = rec.get("test") or {}
    ar = {e["i"]: e["ar"] for e in ev if e["type"] == "turn.translated"}
    items: dict[int, list] = {}
    for e in ev:
        if e["type"] == "watchdog.items":
            items.setdefault(e["turn"], []).extend(e.get("items") or [])
    config = next(({k: v for k, v in e.items() if k not in ("type", "t")} for e in ev if e["type"] == "call.config"), None)
    started = next((e for e in ev if e["type"] == "call.started"), {})
    rec_path = recording_path(call["id"])
    out = {
        **{k: v for k, v in d.items() if k not in ("turns", "marks", "t0")},
        "config": config, "model": started.get("model"), "language_code": started.get("language"),
        "noise_cancellation": started.get("noise_cancellation"),
        "customer_setup": test.get("customer"), "agent_setup": test.get("agent"), "expected": test.get("expect"),
        "checks": call.get("checks"),
        "planned_offer": rec.get("planned_offer"), "current_bundle": rec.get("bundle_id"), "area": rec.get("area"),
        "unmet": rec.get("unmet") or [], "confidence": rec.get("confidence") or {},
        "wants_other_language": rec.get("wants_other_language"),
        "corrections": [{"s": round(e["t"] - d["t0"], 1), "said": e.get("said"), "why": e.get("why")}
                        for e in ev if e["type"] == "watchdog.correction"],
        "offer_updates_detail": [{"s": round(e["t"] - d["t0"], 1), "type": e["type"],
                                  "what": e.get("bundle_id") or e.get("action")}
                                 for e in ev if e["type"] in ("watchdog.offer_update", "watchdog.action_update")],
        "errors": [{"s": round(e["t"] - d["t0"], 1), **{k: v for k, v in e.items() if k not in ("t",)}}
                   for e in ev if e["type"] in ("error", "watchdog.error", "session.closed", "agent.stalled_out",
                                                "agent.no_first_word", "call.nobody_joined", "call.max_duration")],
        "recording_file": str(rec_path.relative_to(logs_dir())) if rec_path.exists() and rec_path.is_relative_to(logs_dir())
        else (str(rec_path) if rec_path.exists() else None),
        "transcript": [{"s": t["s"], "who": t["who"], "text": t["text"], "ar": ar.get(i),
                        "learned": items.get(i) or []} for i, t in enumerate(d["turns"])],
        "events": [{"s": round(e["t"] - d["t0"], 2), **{k: v for k, v in e.items() if k != "t"}} for e in ev],
    }
    return out


def write_files(call: dict) -> Path:
    """logs/calls/<day>/<call id>.json, then calls.csv rebuilt from every log file (one row per call)."""
    import csv
    import json

    rec = full_record(call)
    day = (rec.get("created") or "unknown")[:10]
    path = logs_dir() / "calls" / day / f"{rec['id']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    rec["log_file"] = str(path.relative_to(logs_dir()))
    path.write_text(json.dumps(rec, ensure_ascii=False, indent=2))
    rows = []
    for f in sorted((logs_dir() / "calls").glob("*/*.json")):
        try:
            r = json.loads(f.read_text())
            rows.append({k: fn(r) for k, fn in CSV_COLS})
        except Exception:  # noqa: BLE001 - a damaged file is skipped, not fatal
            continue
    rows.sort(key=lambda r: r["created"] or "", reverse=True)
    with open(logs_dir() / "calls.csv", "w", newline="", encoding="utf-8-sig") as fh:  # BOM: Excel shows Arabic
        w = csv.DictWriter(fh, fieldnames=[k for k, _ in CSV_COLS])
        w.writeheader()
        w.writerows(rows)
    return path
