"""Quick look at the synthetic world: the five stage lines and the dashboard totals. No LiveKit, no Gemini.

    python -m scripts.smoke
"""

import json

from backend import seed, service

print(seed.build(6))
for lid in ("L-0001", "L-0002", "L-0003", "L-0004", "L-0005", "L-0006", "L-0007"):
    v = service.line(lid)
    print(lid, v["name"], v["rhythm"]["status"], v["rhythm"]["expected"], v["lang"], v["cost"],
          v["offer"].get("bundle_id"), v["offer"].get("why"), v["offer"].get("saving"),
          v["decision"]["decision"], v["decision"]["code"], v["action"]["action"])
d = service.dashboard()
print(json.dumps(d["lines"]), json.dumps(d["calls"]))
print(d["quiet_reasons"][:4])
print(json.dumps(d["decisions"]["by_reason"][:4]), json.dumps(d["actions"]), json.dumps(d["ai_cost"]))
print(json.dumps(service.measurement()))
print(d["unmet"][:3])
print(d["by_bundle"][:2])
print([(r["key"], r["calls"]) for r in d["by_lang"]])
