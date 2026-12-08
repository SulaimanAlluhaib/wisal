"""Run one call end to end with the AI playing the customer, and print what happened. Needs the backend and the
agent worker running. No browser: the simulated customer is the participant the agent waits for.

    python -m scripts.demo_call                  # Imran, Urdu, after a missed recharge (travelling: Pause 30)
    python -m scripts.demo_call L-0002 bn        # Rahim, Bengali, after a missed recharge
    python -m scripts.demo_call imran_ur         # a test-call preset (shared/scenarios.py), checked at the end
    python -m scripts.demo_call all              # every preset, one after another, with a pass/fail table
"""

from __future__ import annotations

import os
import sys
import time

import httpx

from shared.settings import get_settings


def main(line_id: str = "L-0001", lang: str | None = None) -> None:
    from shared.scenarios import BY_NAME, SCENARIOS

    if line_id == "all":
        results = [(s["name"], run(s["name"])) for s in SCENARIOS]
        print("\n" + "\n".join(f"{'PASS' if ok else 'FAIL'}  {name}" for name, ok in results))
        return
    run(line_id, lang) if line_id in BY_NAME else run_line(line_id, lang)


def run(scenario: str, lang: str | None = None) -> bool:
    base = f"http://127.0.0.1:{get_settings().port}"
    # AGENT_VOICE=Fenrir tries another voice for the assistant (shared/scenarios.py VOICES) without changing the default
    agent = {"voice": os.environ["AGENT_VOICE"]} if os.environ.get("AGENT_VOICE") else {}
    r = httpx.post(f"{base}/api/test/calls", json={"scenario": scenario, "lang": lang, "agent": agent}, timeout=30)
    if r.status_code != 200:
        print(f"refused: {r.status_code} {r.text}")
        return False
    print("\n=====", scenario)
    c = follow(base, r.json()["call"]["id"])
    for x in c.get("checks") or []:
        print(f"  {'ok ' if x['ok'] else 'BAD'} {x['key']}: expected {x['expected']}, got {x['got']}")
    return c["status"] == "ended" and all(x["ok"] for x in c.get("checks") or [])


def run_line(line_id: str, lang: str | None) -> None:
    base = f"http://127.0.0.1:{get_settings().port}"
    r = httpx.post(f"{base}/api/calls", json={"line_id": line_id, "lang": lang, "demo": True}, timeout=30)
    if r.status_code != 200:
        sys.exit(f"refused: {r.status_code} {r.text}")
    follow(base, r.json()["call"]["id"])


def follow(base: str, call_id: str) -> dict:
    print("call", call_id)
    t0, seen, status = time.monotonic(), 0, ""
    while time.monotonic() - t0 < 360:
        c = httpx.get(f"{base}/api/calls/{call_id}", timeout=10).json()
        if c["status"] != status:
            status = c["status"]
            print(f"[{time.monotonic() - t0:5.1f}s] status {status}")
        for t in c["turns"][seen:]:
            print(f"[{time.monotonic() - t0:5.1f}s] {t['who'].upper():6} {t['text']}")
        seen = len(c["turns"])
        if status in ("ended", "failed"):
            break
        time.sleep(1)
    c = httpx.get(f"{base}/api/calls/{call_id}", timeout=10).json()
    ar = {e["i"]: e["ar"] for e in c["events"] if e["type"] == "turn.translated"}
    print("\nTRANSLATIONS:", len(ar), "of", len(c["turns"]), "lines")
    print("RECORD:", {k: v for k, v in c["record"].items() if v not in (None, [], "", False)})
    print("OFFER:", c["offer_id"], c["offer_response"])
    kinds = {}
    for e in c["events"]:
        kinds[e["type"]] = kinds.get(e["type"], 0) + 1
    print("EVENTS:", kinds)
    errors = [e for e in c["events"] if "error" in e["type"] or e["type"] in ("agent.placeholder", "watchdog.correction",
                                                                              "agent.stall_nudge", "agent.no_first_word")]
    for e in errors:
        print("  !", e)
    return c


if __name__ == "__main__":
    main(*sys.argv[1:])
