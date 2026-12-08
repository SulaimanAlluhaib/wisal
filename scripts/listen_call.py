"""Listen to a test call: the AI agent calls an AI customer, and a page in your browser plays both voices with the
conversation as it happens. Nothing is spoken by you; your microphone stays off.

Needs the backend and the agent worker running.

    python -m scripts.listen_call               # Arabic: Majed, a student whose data runs out (data_ar)
    python -m scripts.listen_call rahim_bn      # any preset from shared/scenarios.py (--list for the names)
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
    r = httpx.post(f"{base}/api/test/calls", json={"scenario": scenario, "mode": "simulated"}, timeout=30)
    if r.status_code != 200:
        sys.exit(f"refused: {r.status_code} {r.text}")
    d = r.json()
    join, call = d["join"], d["call"]
    frag = urllib.parse.urlencode({"url": join["url"], "token": join["token"], "call": call["id"],
                                   "scenario": scenario, "listen": "1"})
    print(f"Call {call['id']} ({scenario}) is starting. Press «Listen» on the page that opens, within a minute.")
    webbrowser.open(f"{base}/static/be-agent.html#{frag}")


if __name__ == "__main__":
    main(sys.argv[1:])
