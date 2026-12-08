"""LiveKit agent worker: one job = one call.

    python -m agent.worker dev      (local, reloads on change)
    python -m agent.worker start    (production)

The backend dispatches this agent by name into a room with metadata {"call_id"}. The worker fetches the call's
context from the backend, waits for the customer (browser), greets with the fixed wording, and talks. It has no
tools: the watchdog listens and records. When the call ends the backend persists the record, which is the end
state (never the transcript). Every rescue below is bounded.

The same worker also plays the simulated customer when dispatched with {"role": "customer"}.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import threading
import time
from pathlib import Path

from livekit import api, rtc
from livekit.agents import Agent, AgentSession, JobContext, RoomInputOptions, RoomOutputOptions, WorkerOptions, cli

# Plugins must register on the main thread, at import time of the entrypoint module.
from livekit.plugins import google as google_plugin

from agent import script
from agent.backend_client import BackendClient
from agent.customer import run_customer
from agent.speech import closing_said, is_placeholder, rescue_placeholder
from agent.state import CallState
from agent.voice import realtime_options, shared_tls
from agent.watchdog import Watchdog, translate
from shared.gemini import ensure_adc, json_llm
from shared.settings import Settings, get_settings

log = logging.getLogger("agent.worker")

FLUSH_EVERY_S = 1.0
FIRST_WORD_S = 6.0
FIRST_WORD_TRIES = 2
STALL_NUDGE_S = 9.0  # a person on a phone asks «معي؟» after a few quiet seconds; 25 s left a missed «إيه» hanging
STALL_NUDGES = 2
STALL_GIVE_UP_S = 70.0
PERSON_WAIT_S = 60.0
CLOSE_TAIL_S = 0.8


async def flush(backend: BackendClient, state: CallState, status: str | None = None) -> None:
    turns, events = state.unsent()
    if not (turns or events or status):
        return
    try:
        await backend.log(state.call_id, turns, events, status)
    except Exception:  # noqa: BLE001 - put them back; the next flush retries
        state.put_back(len(turns), len(events))
        log.warning("log flush failed", exc_info=True)


async def flush_loop(backend: BackendClient, state: CallState) -> None:
    while not state.done.is_set():
        await asyncio.sleep(FLUSH_EVERY_S)
        await flush(backend, state)


def _busy(session: AgentSession) -> bool:
    return (getattr(session, "agent_state", "") in ("speaking", "thinking")
            or getattr(session, "user_state", "") == "speaking")


async def hang_up_after_speech(session: AgentSession, state: CallState, *, wait_for_start_s: float = 0.0) -> None:
    for _ in range(int(wait_for_start_s / 0.2)):  # a closing just asked for has not started playing yet
        if getattr(session, "agent_state", "") == "speaking":
            break
        await asyncio.sleep(0.2)
    for _ in range(75):  # up to 15 s for the closing to finish playing
        if getattr(session, "agent_state", "") != "speaking":
            break
        await asyncio.sleep(0.2)
    await asyncio.sleep(CLOSE_TAIL_S)
    state.event("call.hung_up")
    state.done.set()


async def watch_for_stall(session: AgentSession, state: CallState) -> None:
    """Silence with nothing happening: nudge twice, then close kindly."""
    while not state.done.is_set():
        await asyncio.sleep(3)
        if state.closing or _busy(session):
            state.mark_active()
            continue
        quiet = time.monotonic() - state.last_activity
        if quiet >= STALL_GIVE_UP_S:
            state.event("agent.stalled_out", quiet_s=round(quiet))
            state.closing = True
            session.generate_reply(instructions=script.say_in_pieces([script.closing(state.ctx)]))
            if not state.hanging_up:
                state.hanging_up = True
                await hang_up_after_speech(session, state, wait_for_start_s=6.0)
            return
        if quiet >= STALL_NUDGE_S * (state.stall_nudges + 1) and state.stall_nudges < STALL_NUDGES:
            state.stall_nudges += 1
            last = state.turns[-1]["who"] if state.turns else "agent"
            state.event("agent.stall_nudge", n=state.stall_nudges, after=last)
            # The customer spoke last: we owe them an answer, not «are you there?» (asked right after a long answer,
            # it made two replies collide and the call closed before the customer answered the offer, 7 Dec).
            session.generate_reply(instructions=(
                "Answer what the customer just said, following your steps." if last == "person" else
                "The line has been quiet. Ask your next question, or gently ask if they are still there."))


async def speak_when_free(session: AgentSession, state: CallState, instructions: str) -> None:
    """Let the watchdog say something without talking over anyone: wait (bounded) for a gap, then speak."""
    for _ in range(40):  # up to 8 s
        if not _busy(session):
            break
        await asyncio.sleep(0.2)
    if not state.done.is_set() and not state.closing:
        session.generate_reply(instructions=instructions)


def code_version() -> dict:
    """Which code made this call: the commit, and whether files were changed on top of it."""
    import subprocess

    def git(*args: str) -> str:
        try:
            return subprocess.run(["git", *args], capture_output=True, text=True, timeout=3,
                                  cwd=Path(__file__).resolve().parent).stdout.strip()
        except Exception:  # noqa: BLE001
            return ""
    return {"commit": git("rev-parse", "--short", "HEAD"), "branch": git("rev-parse", "--abbrev-ref", "HEAD"),
            "changed_files": len([x for x in git("status", "--porcelain", "--", ".").splitlines() if x.strip()])}


def call_config(settings, ctx: JobContext, simulated: bool) -> dict:
    """Every setting that shapes how the call sounds and takes turns, saved with the call (its log file)."""
    from agent.customer import CUSTOMER_VAD

    return {
        "agent": {"model": settings.gemini_realtime_model, "region": settings.gemini_realtime_location,
                  "voice": settings.gemini_realtime_voice, "temperature": 0.6,
                  "start_sensitivity": settings.start_of_speech_sensitivity,
                  "end_sensitivity": settings.end_of_speech_sensitivity,
                  "prefix_padding_ms": settings.prefix_padding_ms, "silence_duration_ms": settings.silence_duration_ms,
                  "stall_nudge_s": STALL_NUDGE_S, "text_model": settings.gemini_text_model},
        "customer": CUSTOMER_VAD if simulated else None,
        "noise_cancellation": not simulated, "room": ctx.room.name, "job_id": ctx.job.id,
        "code": code_version(),
    }


async def start_recording(session: AgentSession, state: CallState, settings):
    """One stereo file per call on this machine (customer left, agent right), for the call log. Built by hand,
    not session.start(record=True): that also uploads audio and transcripts to LiveKit Cloud. Never breaks a call."""
    if not settings.recordings_dir or not (session.input.audio and session.output.audio):
        return None
    try:
        from livekit.agents.voice.recorder_io import RecorderIO

        rec = RecorderIO(agent_session=session)
        session.input.audio = rec.record_input(session.input.audio)
        session.output.audio = rec.record_output(session.output.audio)
        path = Path(settings.recordings_dir) / f"{state.call_id}.ogg"
        await rec.start(output_path=path)
        state.event("call.recording", file=path.name, t0=round(time.time(), 2))
        return rec
    except Exception as exc:  # noqa: BLE001
        state.event("error", source="recorder", kind=type(exc).__name__, detail=str(exc)[:200], recoverable=True)
        return None


def audio_input_options(simulated: bool) -> RoomInputOptions:
    """Noise cancellation (LiveKit Cloud BVC) for a real microphone in a noisy hall. Off for the simulated
    customer: a canceller on clean synthetic audio only damages it."""
    if simulated:
        return RoomInputOptions()
    try:
        from livekit.plugins import noise_cancellation
    except ImportError:
        log.warning("livekit-plugins-noise-cancellation is not installed; no noise cancellation")
        return RoomInputOptions()
    return RoomInputOptions(noise_cancellation=noise_cancellation.BVC())


HELLO_WAIT_S = 16.0    # the customer's phone rings, then they say «hello»; their voice session can take a few seconds to open
HELLO_MAX_S = 4.0      # a «hello» is short; past this, greet anyway


async def wait_for_hello(ctx: JobContext, session: AgentSession, state: CallState) -> str:
    """A real phone call: the person who picks up speaks first, then the caller greets. The agent's ears stay
    closed meanwhile: when the model heard the «hello» itself it answered it in its own words and skipped the
    greeting (busy_ar test, 6 Dec). The room's speaker signal tells us when the «hello» starts and ends.
    Returns heard or silent; either way the fixed greeting follows."""
    loop = asyncio.get_running_loop()
    talking: dict[str, float] = {}
    done = asyncio.Event()

    def _speakers(speakers: list) -> None:
        person = any(getattr(p, "kind", None) != rtc.ParticipantKind.PARTICIPANT_KIND_AGENT
                     and p.identity != ctx.room.local_participant.identity for p in speakers)
        if person and "start" not in talking:
            talking["start"] = loop.time()
        elif not person and "start" in talking:
            done.set()

    ctx.room.on("active_speakers_changed", _speakers)
    session.input.set_audio_enabled(False)
    deadline = loop.time() + HELLO_WAIT_S
    try:
        while not done.is_set() and loop.time() < deadline:
            if "start" in talking and loop.time() - talking["start"] > HELLO_MAX_S:
                break
            await asyncio.sleep(0.1)
        heard = "heard" if "start" in talking else "silent"
    finally:
        ctx.room.off("active_speakers_changed", _speakers)
        session.input.set_audio_enabled(True)
    await asyncio.sleep(0.4)  # the natural beat before answering a «hello»
    return heard


def audio_output_options(context: dict) -> RoomOutputOptions:
    """Phone-line sound for a test call: the voice at 8 kHz, the bandwidth of a real phone call."""
    return RoomOutputOptions(audio_sample_rate=8000) if context.get("phone_line") else RoomOutputOptions()


async def run_call(ctx: JobContext, settings: Settings, backend: BackendClient, context: dict,
                   simulated: bool) -> None:
    state = CallState(context)
    ensure_adc(settings)
    options = realtime_options(settings, context["language_code"])
    if context.get("voice"):
        options["voice"] = context["voice"]  # a test call can pick the agent's voice
    session = AgentSession(
        llm=google_plugin.realtime.RealtimeModel(**options),
        turn_handling={"interruption": {"min_duration": 1.2, "resume_false_interruption": True,
                                        "false_interruption_timeout": 2.0}})
    base = script.instructions(context)
    agent = Agent(instructions=base)
    briefs: list[str] = []

    async def brief(text: str) -> None:
        """A better offer or an action from the server, handed over quietly for the agent's NEXT reply. Spoken at
        once, it started while the customer began to answer, and they cut each other off six times (7 Dec)."""
        briefs.append(text)
        state.event("agent.briefed", n=len(briefs))
        await agent.update_instructions(
            base + "\n\nUPDATES FROM THE SYSTEM DURING THIS CALL (newest last). Use the newest in your NEXT reply, "
            "after the customer has finished speaking; never interrupt them to say it:\n"
            + "\n".join(f"- {b}" for b in briefs))
    llm = json_llm(settings)

    async def post(body: dict) -> dict:
        return await backend.watchdog(state.call_id, body)

    watchdog = Watchdog(context, state, post, llm, lambda text: speak_when_free(session, state, text), brief=brief)
    translator = llm if context["language"] != "ar" else None

    def add_and_translate(who: str, text: str) -> None:
        index = state.add_turn(who, text)
        if translator and index is not None:
            async def _go() -> None:
                ar = await translate(translator, text, context["language_name"])
                if ar:
                    state.event("turn.translated", i=index, ar=ar)
            asyncio.create_task(_go())

    @session.on("user_state_changed")
    def _on_person_state(ev) -> None:
        if ev.new_state == "speaking":
            state.mark_active()
            state.event("person.speaking")
        elif ev.old_state == "speaking":
            state.mark_active()  # quiet is counted from when they STOP talking, not from when they started
            state.event("person.stopped")

    @session.on("agent_state_changed")
    def _on_agent_state(ev) -> None:
        if ev.new_state in ("speaking", "thinking"):
            state.mark_active()
        if ev.new_state == "speaking":
            state.event("agent.speaking")
        elif ev.old_state == "speaking":
            state.event("agent.stopped")  # the call log needs when each side STOPS, to find talk-over

    @session.on("error")
    def _on_error(ev) -> None:
        # saved with the call, so a broken call says why (the call log); the text log on the machine is lost on restart
        err = getattr(ev, "error", ev)
        state.event("error", source=type(getattr(ev, "source", None)).__name__,
                    kind=type(err).__name__, detail=str(getattr(err, "message", None) or err)[:200],
                    recoverable=bool(getattr(err, "recoverable", False)))

    @session.on("close")
    def _on_close(ev) -> None:
        reason = getattr(ev, "reason", "")
        state.event("session.closed", reason=str(getattr(reason, "value", reason))[:60],
                    error=str(getattr(ev, "error", "") or "")[:200])

    @session.on("user_input_transcribed")
    def _on_person(ev) -> None:
        if getattr(ev, "is_final", False):
            state.mark_active()
            add_and_translate("person", ev.transcript)
            watchdog.on_person_turn()

    @session.on("conversation_item_added")
    def _on_item(ev) -> None:
        item = ev.item
        if getattr(item, "role", None) != "assistant":
            return
        text = item.text_content or ""
        if is_placeholder(text):
            again = rescue_placeholder(state)
            if again and not state.done.is_set():
                session.generate_reply(instructions=again)
            return
        add_and_translate("agent", text)
        if not state.closing:
            asyncio.create_task(watchdog.check_agent(text))
        if closing_said(state, text) and not state.done.is_set() and not state.hanging_up:
            state.hanging_up = True
            asyncio.create_task(hang_up_after_speech(session, state))

    @ctx.room.on("participant_disconnected")
    def _on_left(p: rtc.RemoteParticipant) -> None:
        if p.kind == rtc.ParticipantKind.PARTICIPANT_KIND_AGENT:  # by role, not transport
            return
        state.event("call.person_left", identity=p.identity[:60])
        state.done.set()

    flusher = asyncio.create_task(flush_loop(backend, state))
    await flush(backend, state, "waiting")
    try:
        await asyncio.wait_for(ctx.wait_for_participant(kind=rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD),
                               timeout=PERSON_WAIT_S)
    except TimeoutError:
        state.event("call.nobody_joined")
        state.done.set()
    if not state.done.is_set():
        await session.start(agent=agent, room=ctx.room, record=False, room_input_options=audio_input_options(simulated),
                            room_output_options=audio_output_options(context))
        await flush(backend, state, "in_progress")
        recorder = await start_recording(session, state, settings)
        state.event("call.started", model=settings.gemini_realtime_model, language=context["language_code"],
                    noise_cancellation=not simulated)
        state.event("call.config", **call_config(settings, ctx, simulated))
        greeting = script.say_greeting(script.greeting_pieces(context))
        if context.get("customer_hello"):
            state.event("call.pickup", heard=await wait_for_hello(ctx, session, state))
        for attempt in range(1, FIRST_WORD_TRIES + 1):
            spoken = sum(1 for t in state.turns if t["who"] == "agent")
            session.generate_reply(instructions=greeting)
            await asyncio.sleep(FIRST_WORD_S)
            if sum(1 for t in state.turns if t["who"] == "agent") > spoken or \
                    getattr(session, "agent_state", "") == "speaking":
                break
            state.event("agent.no_first_word", attempt=attempt)
        stall = asyncio.create_task(watch_for_stall(session, state))
        try:
            await asyncio.wait_for(state.done.wait(), timeout=settings.max_call_duration_s)
        except TimeoutError:
            state.event("call.max_duration")
        stall.cancel()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(session.aclose(), timeout=10)
        if recorder:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(recorder.aclose(), timeout=10)
    state.done.set()
    flusher.cancel()
    try:  # one last read with the summary, before the result is persisted
        await asyncio.wait_for(watchdog.finalize(), timeout=25)
    except Exception:  # noqa: BLE001
        state.event("watchdog.error", stage="finalize")
    await flush(backend, state)
    try:
        await backend.end(state.call_id)
    except Exception:  # noqa: BLE001
        log.exception("could not persist the call result")
    await flush(backend, state, "ended")
    with contextlib.suppress(Exception):
        await ctx.api.room.delete_room(api.DeleteRoomRequest(room=ctx.room.name))


async def entrypoint(ctx: JobContext) -> None:
    settings = get_settings()
    meta = json.loads(ctx.job.metadata or "{}")
    backend = BackendClient(settings.backend_internal_url, settings.service_token, verify=shared_tls())
    try:
        context = await backend.context(meta["call_id"])
    except Exception:
        log.exception("could not load the call context; ending the job")
        await backend.aclose()
        ctx.shutdown("no context")
        return
    if meta.get("role") == "customer":
        # The simulated customer joins with its own STANDARD participant, not this job's agent identity.
        from backend.livekit_ops import customer_token

        try:
            setup = await backend.customer(meta["call_id"])
        finally:
            await backend.aclose()
        log.info("simulated customer joining call %s", meta["call_id"])
        human = bool(meta.get("human_agent"))
        # Practice mode has no AI agent to write the call record: the customer's side writes the lines and closes it.
        rec = BackendClient(settings.backend_internal_url, settings.service_token, verify=shared_tls()) if human else None

        def on_turn(who: str, text: str) -> None:
            turn = {"who": who, "text": text, "t": round(time.time(), 2)}
            asyncio.create_task(rec.log(meta["call_id"], [turn], [], status="in_progress"))

        try:
            await run_customer(settings, settings.livekit_url, customer_token(ctx.job.room.name, meta["call_id"]),
                               setup, human_agent=human, on_turn=on_turn if human else None)
        finally:
            if rec:
                with contextlib.suppress(Exception):
                    await rec.log(meta["call_id"], [], [{"type": "call.practice_ended", "t": round(time.time(), 2)}],
                                  status="ended")
                await rec.aclose()
            ctx.shutdown("customer done")
        return
    await ctx.connect()
    log.info("call %s kind=%s lang=%s", context["call_id"], context["kind"], context["language_code"])
    try:
        await run_call(ctx, settings, backend, context, simulated=bool(meta.get("simulated")))
    finally:
        await backend.aclose()
        ctx.shutdown("call over")


def prewarm(_proc) -> None:
    """First-touch work before a job arrives, not while the customer is listening."""
    ensure_adc(get_settings())
    shared_tls()
    import google.genai  # noqa: F401 - the SDK's first import is slow


def _heartbeat_forever() -> None:
    """Feeds the console's ready light. A worker can be registered and still answer nothing; this beat says
    the process is alive and reaching the backend."""
    import httpx

    s = get_settings()
    while True:
        with contextlib.suppress(Exception):
            httpx.post(f"{s.backend_internal_url}/internal/heartbeat", json={"detail": f"agent {s.livekit_agent_name}"},
                       headers={"Authorization": f"Bearer {s.service_token}"}, timeout=5)
        time.sleep(15)


def main() -> None:  # pragma: no cover - needs LiveKit and Gemini credentials
    settings = get_settings()
    ensure_adc(settings)
    threading.Thread(target=_heartbeat_forever, daemon=True).start()
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, prewarm_fnc=prewarm, agent_name=settings.livekit_agent_name,
                              ws_url=settings.livekit_url, api_key=settings.livekit_api_key,
                              api_secret=settings.livekit_api_secret, num_idle_processes=2,  # a test call runs two jobs (agent + AI customer); both must start warm
                              port=settings.agent_http_port,
                              # prewarm imports the Google SDK, whose first import takes >10 s on Windows
                              initialize_process_timeout=45.0))


if __name__ == "__main__":  # pragma: no cover
    main()
