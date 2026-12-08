"""Routes. /api/* for the console, /internal/* for the call agent (Bearer service token).

Run:  python -m backend.main      ->  http://127.0.0.1:8810
"""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import catalog, db, livekit_ops, seed, service
from shared import scenarios
from shared.domain import LANGUAGES
from shared.settings import get_settings

log = logging.getLogger("backend")
CONSOLE = Path(__file__).resolve().parent.parent / "console"

app = FastAPI(title="Wisal")


@app.on_event("startup")
def _startup() -> None:
    # A database seeded by an older version (old stage lines) is rebuilt, so the demo never runs on stale data.
    if not db.all_lines() or db.kv_get("seed_version") != seed.SEED_VERSION:
        log.info("seeded: %s", seed.build(get_settings().seed))


@app.middleware("http")
async def _no_cache(request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-cache"
    return response


# ------------------------------------------------------------------------------------------------ console API
@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@app.get("/api/health")
def health() -> dict:
    beat = db.kv_get("heartbeat")
    age = time.time() - beat["t"] if beat else None
    return {"livekit": livekit_ops.configured(), "agent": {"ready": age is not None and age < 40,
                                                          "age_s": round(age) if age is not None else None}}


@app.get("/api/meta")
def meta() -> dict:
    return service.meta()


@app.get("/api/dashboard")
def dashboard(region: str | None = None) -> dict:
    return service.dashboard(region or None)


@app.get("/api/measurement")
def measurement() -> dict:
    return service.measurement()


@app.get("/api/engine")
def engine_page() -> dict:
    return service.engine_page()


class CampaignRule(BaseModel):
    name: str = "campaign"
    status: list[str] = ["missed"]
    langs: list[str] = []
    cadence: str | None = None
    use_uplift: bool = False
    use_bandit: bool = False


@app.post("/api/engine/campaign")
def engine_campaign(body: CampaignRule) -> dict:
    return service.campaign(body.model_dump())


@app.get("/api/lines")
def lines(status: str | None = None, region: str | None = None, q: str | None = None,
          decision: str | None = None) -> dict:
    return service.lines(status or None, region or None, q or None, decision or None)


@app.get("/api/lines/{line_id}")
def line(line_id: str) -> dict:
    out = service.line(line_id)
    if not out:
        raise HTTPException(404, "No such line")
    return out


class NewCall(BaseModel):
    line_id: str
    kind: str | None = None
    lang: str | None = None
    demo: bool = False  # True: an AI voice plays the customer and the browser only listens


@app.post("/api/calls")
async def new_call(body: NewCall) -> dict:
    try:
        call = service.new_call(body.line_id, body.kind, body.lang, demo=body.demo)
    except service.Refused as exc:
        raise HTTPException(409, str(exc)) from exc
    line = db.get_line(body.line_id)
    try:
        join = await livekit_ops.start(call["id"], demo=body.demo, line_id=body.line_id, lang=call["lang"],
                                       language_code=LANGUAGES[call["lang"]]["code"], name=line["name"])
    except livekit_ops.NotConfigured as exc:
        db.update_call(call["id"], status="failed")
        raise HTTPException(503, str(exc)) from exc
    return {"call": service.call_view(call["id"]), "join": join}


# ------------------------------------------------------------------------------------------------ test calls
@app.get("/api/test/presets")
def test_presets() -> dict:
    return {"scenarios": scenarios.SCENARIOS, "customer": scenarios.DEFAULT_CUSTOMER, "agent": scenarios.DEFAULT_AGENT,
            "voices": scenarios.VOICES, "temperaments": scenarios.TEMPERAMENTS,
            "offer_responses": scenarios.OFFER_RESPONSES, "backgrounds": scenarios.BACKGROUNDS,
            "agent_voice": get_settings().gemini_realtime_voice, "operator": get_settings().operator_name}


class TestCall(BaseModel):
    scenario: str | None = None
    line_id: str | None = None
    kind: str | None = None
    lang: str | None = None
    mode: str = Field(default="simulated", pattern="^(simulated|browser|agent)$")  # agent: you are the caller
    counted: bool = False  # False: changes nothing and stays out of the numbers
    customer: dict = Field(default_factory=dict)
    agent: dict = Field(default_factory=dict)


def _resolve(body: TestCall) -> tuple[dict, dict]:
    """The preset, overlaid with every field the page sent, and the line to call."""
    preset = scenarios.BY_NAME.get(body.scenario or "", {})
    customer = scenarios.merged(scenarios.merged(scenarios.DEFAULT_CUSTOMER, preset.get("customer")), body.customer)
    agent = scenarios.merged(scenarios.DEFAULT_AGENT, body.agent)
    if customer["voice"] not in scenarios.VOICES or agent["voice"] not in scenarios.VOICES:
        raise HTTPException(422, "Unknown voice.")
    if agent["offer_id"] not in ("", "none") and agent["offer_id"] not in catalog.BY_ID:
        raise HTTPException(422, "Unknown bundle.")
    kind = body.kind or preset.get("kind")
    lang = body.lang or preset.get("lang")
    line_id = body.line_id or preset.get("line_id") or service.pick_line(preset.get("match") or {"lang": lang}, kind)
    if not line_id or not db.get_line(line_id):
        raise HTTPException(404, "No line fits; pick one.")
    test = {"scenario": body.scenario if preset else None, "mode": body.mode, "counted": body.counted,
            "customer": customer, "agent": agent,
            "expect": preset.get("expect") if preset and not _outcome_changed(body.customer, preset) else None}
    return {"line_id": line_id, "kind": kind, "lang": lang}, test


#: Customer fields that decide what the call should record: change one and the preset's expectations no longer hold.
OUTCOME_FIELDS = ("likes", "dislikes", "quiet_reason", "wants", "want_countries", "available", "other_language",
                  "offer_response")


def _outcome_changed(sent: dict, preset: dict) -> bool:
    base = scenarios.merged(scenarios.DEFAULT_CUSTOMER, preset.get("customer"))
    return any(k in sent and sent[k] != base[k] for k in OUTCOME_FIELDS)


@app.post("/api/test/preview")
def test_preview(body: TestCall) -> dict:
    """The two prompts the call would run with, without calling anyone."""
    from agent import script

    where, test = _resolve(body)
    ctx = service.preview_context(where, test)
    c = test["customer"]
    return {"line_id": where["line_id"], "agent": script.instructions(ctx), "customer": scenarios.persona(ctx, c),
            "expect": test["expect"]}


@app.post("/api/test/calls")
async def test_call(body: TestCall) -> dict:
    where, test = _resolve(body)
    try:
        call = service.new_call(where["line_id"], where["kind"], where["lang"], demo=body.mode != "browser",
                                test=test)
    except service.Refused as exc:
        raise HTTPException(409, str(exc)) from exc
    line = db.get_line(call["line_id"])
    try:
        join = await livekit_ops.start(call["id"], demo=call["demo"], line_id=call["line_id"], lang=call["lang"],
                                       language_code=LANGUAGES[call["lang"]]["code"], name=line["name"],
                                       human_agent=body.mode == "agent")
    except livekit_ops.NotConfigured as exc:
        db.update_call(call["id"], status="failed")
        raise HTTPException(503, str(exc)) from exc
    return {"call": service.call_view(call["id"]), "join": join}


@app.get("/api/calls/{call_id}")
def call(call_id: str) -> dict:
    out = service.call_view(call_id)
    if not out:
        raise HTTPException(404, "No such call")
    return out


@app.get("/api/calllog")
def call_log(limit: int = 200) -> dict:
    """The Call log table: one row per call (not the seeded history), newest first, with what was measured."""
    from backend import calllog

    live = {c["id"]: c for c in db.all_calls() if not c.get("seeded")}
    every = {**{c["id"]: c for c in db.archived_calls()}, **live}
    rows = sorted(every.values(), key=lambda c: c.get("created") or "", reverse=True)[:max(1, min(limit, 1000))]
    out = []
    for c in rows:
        try:
            out.append(calllog.row(calllog.with_checks(service.call_view(c["id"]) if c["id"] in live else c)))
        except Exception as exc:  # noqa: BLE001 - one odd call must not hide the others
            out.append({"id": c["id"], "created": c.get("created"), "health": "broken", "error": str(exc)[:120]})
    return {"calls": out, "labels": calllog.PROBLEM_LABEL}


@app.get("/api/calllog/{call_id}")
def call_log_one(call_id: str) -> dict:
    from backend import calllog

    c = service.call_view(call_id) or next((a for a in db.archived_calls() if a["id"] == call_id), None)
    if not c:
        raise HTTPException(404, "No such call")
    return calllog.detail(calllog.with_checks(c))


@app.get("/api/calls/{call_id}/audio")
def call_audio(call_id: str):
    from backend import calllog

    if not re.fullmatch(r"C-[\w-]{1,40}", call_id):
        raise HTTPException(404, "No such call")
    path = calllog.playable(call_id)
    if not path:
        raise HTTPException(404, "No recording for this call")
    return FileResponse(path, media_type="audio/wav")


@app.post("/api/admin/reset")
def reset() -> dict:
    return seed.build(get_settings().seed)


# ------------------------------------------------------------------------------------------------ agent API
def agent_only(authorization: str = Header(default="")) -> None:
    if authorization != f"Bearer {get_settings().service_token}":
        raise HTTPException(401, "service token required")


internal = Depends(agent_only)


@app.get("/internal/calls/{call_id}/context", dependencies=[internal])
def context(call_id: str) -> dict:
    out = service.context(call_id)
    if not out:
        raise HTTPException(404, "No such call")
    return out


class Log(BaseModel):
    turns: list[dict] = []
    events: list[dict] = []
    status: str | None = None


@app.post("/internal/calls/{call_id}/log", dependencies=[internal])
def call_log(call_id: str, body: Log) -> dict:
    service.append_log(call_id, body.turns, body.events, body.status)
    return {"ok": True}


@app.post("/internal/calls/{call_id}/watchdog", dependencies=[internal])
def watchdog(call_id: str, body: dict) -> dict:
    try:
        return service.watchdog_state(call_id, body)
    except service.Refused as exc:
        raise HTTPException(404, str(exc)) from exc


class Offered(BaseModel):
    bundle_id: str


@app.post("/internal/calls/{call_id}/offered", dependencies=[internal])
def offered(call_id: str, body: Offered) -> dict:
    service.mark_offered(call_id, body.bundle_id)
    return {"ok": True}


@app.get("/internal/calls/{call_id}/customer", dependencies=[internal])
def customer_setup(call_id: str) -> dict:
    out = service.customer_setup(call_id)
    if not out:
        raise HTTPException(404, "No such call")
    return out


@app.post("/internal/calls/{call_id}/end", dependencies=[internal])
def end(call_id: str) -> dict:
    try:
        return service.end_call(call_id)
    except service.Refused as exc:
        raise HTTPException(404, str(exc)) from exc


@app.post("/internal/heartbeat", dependencies=[internal])
def heartbeat(body: dict) -> dict:
    db.kv_set("heartbeat", {"t": time.time(), "detail": str(body.get("detail", ""))[:80]})
    return {"ok": True}


# ------------------------------------------------------------------------------------------------ console files
app.mount("/static", StaticFiles(directory=CONSOLE), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(CONSOLE / "index.html")


def main() -> None:  # pragma: no cover
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run("backend.main:app", host="0.0.0.0", port=get_settings().port)


if __name__ == "__main__":  # pragma: no cover
    main()
