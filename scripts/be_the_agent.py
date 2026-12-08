"""Practice mode: YOU are the caller, the AI plays the customer. Opens a page in your browser with your microphone
and a cue card (what to say), and shows the conversation live.

Needs the backend and the agent worker running (the AI customer runs in the worker). Use headphones.

    python -m scripts.be_the_agent              # Arabic: Majed, a student whose data runs out (data_ar)
    python -m scripts.be_the_agent imran_ur     # any preset from shared/scenarios.py
    python -m scripts.be_the_agent --list       # the presets
"""

from __future__ import annotations

import sys
import urllib.parse
import webbrowser

import httpx

from shared.settings import get_settings


def main(args: list[str]) -> None:
    from shared.scenarios import SCENARIOS

    if args and args[0] == "--list":
        for s in SCENARIOS:
            print(f"{s['name']:20} {s['title']}")
        return
    scenario = args[0] if args else "data_ar"
    base = f"http://127.0.0.1:{get_settings().port}"
    r = httpx.post(f"{base}/api/test/calls", json={"scenario": scenario, "mode": "agent"}, timeout=30)
    if r.status_code != 200:
        sys.exit(f"refused: {r.status_code} {r.text}")
    d = r.json()
    join, call = d["join"], d["call"]
    frag = urllib.parse.urlencode({"url": join["url"], "token": join["token"], "call": call["id"], "scenario": scenario})
    page = f"{base}/static/be-agent.html#{frag}"
    print(f"Call {call['id']} ({scenario}). Opening your page; press «Start the call» and allow the microphone.")
    print(f"The conversation is also on the console: {base}/#/calls/{call['id']}")
    print("The link works for 15 minutes. Run this again for a new call.")
    webbrowser.open(page)


if __name__ == "__main__":
    main(sys.argv[1:])
