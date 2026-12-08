"""The simulated customer: a second live voice that joins the room and talks to the agent. Real audio both ways
through LiveKit, so turn-taking and barge-in are exercised for real. Used for fake calls (the Test calls page,
the recorded backup of the stage call) when nobody is at a microphone.

To sound like a real call: the prompt asks for everyday speech, not a script (shared/scenarios.py::persona); the
phone rings, they pick up and say «hello» first; the voice goes out at 8 kHz like a phone line; and their
surroundings play on a second track.

It joins as a STANDARD participant with its own token, exactly as a person on the console would.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from livekit import rtc
from livekit.agents import Agent, AgentSession, RoomInputOptions, RoomOutputOptions
from livekit.plugins import google as google_plugin

from agent.speech import says_goodbye
from agent.voice import realtime_options
from shared.settings import Settings

log = logging.getLogger("agent.customer")

# The agent joins as an AGENT-kind participant, which the session ignores by default: without this the
# simulated customer hears nothing.
LISTEN_TO = [rtc.ParticipantKind.PARTICIPANT_KIND_AGENT, rtc.ParticipantKind.PARTICIPANT_KIND_STANDARD]
AGENT_WAIT_S = 60.0

#: Ambience clips that ship with livekit-agents, by the background names in shared/scenarios.py.
CLIPS = {"street": "CITY_AMBIENCE", "cafe": "CROWDED_ROOM", "office": "OFFICE_AMBIENCE", "typing": "KEYBOARD_TYPING"}
HANG_UP_AFTER_BYE_S = 6.0  # after the agent's goodbye, a person who has nothing to add just hangs up
RING_S = 1.2  # a short ring after their voice session is ready; opening it already took a few seconds


#: How the simulated customer hears turns. Saved into each call's log (call.config), so a log says which settings
#: produced it. 400 ms, not 200: at 200 the customer stopped at the agent's first syllable, the agent stopped at
#: theirs, and the two cut each other off in a loop (7 Dec). 900 ms, not 500: a customer that answered each pause
#: («জি», «হ্যাঁ») cut the greeting off four times on a live Bengali test (6 Dec).
CUSTOMER_VAD = {"start_sensitivity": "high", "end_sensitivity": "high", "prefix_padding_ms": 400,
                "silence_duration_ms": 900, "temperature": 0.9}

HUMAN_AGENT_PREFIX = "you-agent"  # practice mode: a person on the console plays the caller (backend/livekit_ops.py)


def is_caller(p: rtc.RemoteParticipant, human_agent: bool) -> bool:
    """Who the customer answers: the AI agent, or in practice mode the person who joined as the caller."""
    if p.identity.startswith("customer"):
        return False
    if human_agent:
        return p.identity.startswith(HUMAN_AGENT_PREFIX)
    return p.kind == rtc.ParticipantKind.PARTICIPANT_KIND_AGENT


async def run_customer(settings: Settings, url: str, token: str, setup: dict, max_s: float = 300,
                       human_agent: bool = False, on_turn=None) -> None:
    """setup: /internal/calls/{id}/customer - the prompt (shared/scenarios.py::persona) and how it sounds.
    human_agent: practice mode, a person plays the caller; the customer waits for them instead of the AI agent.
    on_turn(who, text): called for every finished line, "agent" (the caller) or "person" (this customer)."""
    from shared.scenarios import HELLO_WORD

    room = rtc.Room()
    left = asyncio.Event()
    agent_joined = asyncio.Event()
    agent_identity: dict[str, str] = {}

    @room.on("participant_connected")
    def _joined(p: rtc.RemoteParticipant) -> None:
        if is_caller(p, human_agent):
            agent_identity.setdefault("id", p.identity)
            agent_joined.set()

    @room.on("participant_disconnected")
    def _left(p: rtc.RemoteParticipant) -> None:
        if p.identity == agent_identity.get("id"):
            left.set()

    @room.on("disconnected")
    def _gone(*_a) -> None:
        left.set()

    session: AgentSession | None = None
    ambience = None
    watcher = None
    try:
        await room.connect(url, token)
        for p in room.remote_participants.values():
            if is_caller(p, human_agent):
                agent_identity.setdefault("id", p.identity)
                agent_joined.set()
        # a person needs longer than an agent process to open the page and allow the microphone
        await asyncio.wait_for(agent_joined.wait(), timeout=AGENT_WAIT_S * (3 if human_agent else 1))

        from google.genai import types

        options = realtime_options(settings, setup["language_code"])
        # HIGH start sensitivity on the listening side, or the simulated customer is slow to notice the agent spoke.
        options["realtime_input_config"] = types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                disabled=False,
                start_of_speech_sensitivity=types.StartSensitivity[f"START_SENSITIVITY_{CUSTOMER_VAD['start_sensitivity'].upper()}"],
                end_of_speech_sensitivity=types.EndSensitivity[f"END_SENSITIVITY_{CUSTOMER_VAD['end_sensitivity'].upper()}"],
                prefix_padding_ms=CUSTOMER_VAD["prefix_padding_ms"],
                silence_duration_ms=CUSTOMER_VAD["silence_duration_ms"]))
        # Higher temperature than the agent: a person does not say the same thing the same way twice.
        options.update({"voice": setup.get("voice") or settings.customer_voice, "temperature": CUSTOMER_VAD["temperature"]})
        session = AgentSession(llm=google_plugin.realtime.RealtimeModel(**options))
        await session.start(agent=Agent(instructions=setup["persona"]), room=room, record=False,
                            room_input_options=RoomInputOptions(participant_identity=agent_identity["id"],
                                                                participant_kinds=LISTEN_TO,
                                                                close_on_disconnect=False),
                            # a phone line carries 8 kHz audio: the customer sounds like they are on a phone
                            room_output_options=RoomOutputOptions(
                                audio_sample_rate=8000 if setup.get("phone_line") else 24000))
        ambience = await _start_background(room, session, setup)

        # A real person hangs up after the goodbyes. Without this, two polite voices traded «مع السلامة» until the
        # call's time limit (busy_ar test, 6 Dec).
        lang = setup.get("lang") or "en"
        heard_bye: dict[str, float] = {}

        @session.on("conversation_item_added")
        def _said(ev) -> None:
            item = ev.item
            role, text = getattr(item, "role", None), item.text_content or ""
            if on_turn and text.strip() and role in ("user", "assistant"):
                on_turn("agent" if role == "user" else "person", text.strip())
            if not says_goodbye(text, lang):
                return
            if role == "user":  # the agent said goodbye
                heard_bye.setdefault("t", asyncio.get_running_loop().time())
            elif role == "assistant":  # they said goodbye themselves: hang up a moment later
                asyncio.get_running_loop().call_later(1.8, left.set)

        async def _hang_up_if_agent_left_it() -> None:
            while not left.is_set():
                await asyncio.sleep(0.5)
                t = heard_bye.get("t")
                if t and asyncio.get_running_loop().time() - t > HANG_UP_AFTER_BYE_S:
                    left.set()

        watcher = asyncio.create_task(_hang_up_if_agent_left_it())
        if setup.get("says_hello", True):
            await asyncio.sleep(RING_S)
            word = HELLO_WORD.get(setup.get("lang"), "Hello?")
            session.generate_reply(instructions=f"Your phone rang and you just picked up. Say only «{word}», "
                                                "the way you always answer the phone, and then wait.")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(left.wait(), timeout=max_s)
    finally:
        if watcher:
            watcher.cancel()
        if ambience:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(ambience.aclose(), timeout=5)
        if session:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(session.aclose(), timeout=10)
        with contextlib.suppress(Exception):
            await room.disconnect()


async def _start_background(room: rtc.Room, session: AgentSession, setup: dict):
    """Where they are: street noise, a busy shop, an office. Its own track, so the listener hears it around the
    customer's voice and the agent still hears only the voice track (noise robustness is a separate test)."""
    clip = CLIPS.get(setup.get("background") or "")
    if not clip:
        return None
    from livekit.agents import AudioConfig, BackgroundAudioPlayer, BuiltinAudioClip

    volume = max(0.0, min(1.0, float(setup.get("background_volume") or 0.35)))
    player = BackgroundAudioPlayer(ambient_sound=AudioConfig(getattr(BuiltinAudioClip, clip), volume=volume))
    try:
        await player.start(room=room, agent_session=session)
    except Exception:  # noqa: BLE001 - ambience is decoration; the call goes on without it
        log.exception("background audio failed")
        return None
    return player
