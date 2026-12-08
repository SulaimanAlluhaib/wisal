"""Room, join token and agent dispatch for a browser call. No phone line is involved on the stage.

The agent is dispatched by name with only the call id; it fetches everything else from /internal/*.
demo=True: a second dispatch plays the customer (agent/customer.py), and the browser joins hidden and
listen-only, so it hears both voices and can never be mistaken for the customer.
human_agent=True (practice mode): no AI agent is dispatched; the browser joins with a microphone as the caller
("you-agent-..."), and the AI customer answers that person instead (scripts/be_the_agent.py).
"""

from __future__ import annotations

import json
from datetime import timedelta

from shared.settings import get_settings


class NotConfigured(Exception):
    pass


def configured() -> bool:
    s = get_settings()
    return bool(s.livekit_url and s.livekit_api_key and s.livekit_api_secret)


async def start(call_id: str, *, demo: bool, line_id: str, lang: str, language_code: str, name: str,
                human_agent: bool = False) -> dict:
    s = get_settings()
    if not configured():
        raise NotConfigured("LiveKit is not configured (LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET in .env)")
    from livekit import api

    room = f"wisal-{call_id}"
    identity = "you-agent" if human_agent else "observer" if demo else "customer"
    grants = (api.VideoGrants(room_join=True, room=room, can_publish=False, can_subscribe=True, hidden=True)
              if demo and not human_agent else
              api.VideoGrants(room_join=True, room=room, can_publish=True, can_subscribe=True))
    token = (api.AccessToken(s.livekit_api_key, s.livekit_api_secret)
             .with_identity(f"{identity}-{call_id}").with_name(identity)
             .with_ttl(timedelta(minutes=15)).with_grants(grants).to_jwt())
    lk = api.LiveKitAPI(s.livekit_url, s.livekit_api_key, s.livekit_api_secret)
    try:
        await lk.room.create_room(api.CreateRoomRequest(name=room, empty_timeout=120, max_participants=4))
        if not human_agent:
            await lk.agent_dispatch.create_dispatch(api.CreateAgentDispatchRequest(
                agent_name=s.livekit_agent_name, room=room,
                metadata=json.dumps({"call_id": call_id, "simulated": demo})))
        if demo:
            await lk.agent_dispatch.create_dispatch(api.CreateAgentDispatchRequest(
                agent_name=s.livekit_agent_name, room=room,
                metadata=json.dumps({"role": "customer", "call_id": call_id, "line_id": line_id, "lang": lang,
                                     "language_code": language_code, "name": name, "human_agent": human_agent})))
    finally:
        await lk.aclose()
    return {"url": s.livekit_url, "token": token, "room": room, "demo": demo and not human_agent,
            "human_agent": human_agent}


def customer_token(room: str, call_id: str) -> str:
    """The simulated customer joins as a STANDARD participant, exactly as a person on the console would."""
    s = get_settings()
    from livekit import api

    return (api.AccessToken(s.livekit_api_key, s.livekit_api_secret)
            .with_identity(f"customer-{call_id}").with_name("customer")
            .with_grants(api.VideoGrants(room_join=True, room=room, can_publish=True, can_subscribe=True))
            .to_jwt())
