"""Checks the Google side before any call: the text model answers, and the live voice model opens a session and
speaks in each call language. Prints what it heard back (the model's own transcript), never any credential.

    python -m scripts.probe_models            # all call languages
    python -m scripts.probe_models ur bn      # some
"""

from __future__ import annotations

import asyncio
import sys
import time

from shared.domain import LANGUAGES
from shared.gemini import ensure_adc, genai_client, json_llm
from shared.settings import get_settings


async def text_model() -> None:
    s = get_settings()
    t = time.monotonic()
    out = await json_llm(s)("Translate to Arabic: 'My balance runs out when I call Pakistan.'",
                            {"type": "object", "properties": {"ar": {"type": "string"}}, "required": ["ar"]})
    print(f"text model {s.gemini_text_model}: ok in {time.monotonic() - t:.1f}s ->", out.get("ar"))


async def live(lang: str) -> None:
    from google import genai
    from google.genai import types

    s = get_settings()
    ensure_adc(s)
    client = genai.Client(vertexai=True, project=s.google_cloud_project or None, location=s.gemini_realtime_location)
    code = LANGUAGES[lang]["code"]
    config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(language_code=code, voice_config=types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=s.gemini_realtime_voice))),
        output_audio_transcription=types.AudioTranscriptionConfig(language_codes=[code]),
        system_instruction=f"Speak only {LANGUAGES[lang]['name']}.")
    t = time.monotonic()
    heard, audio = [], 0
    try:
        async with client.aio.live.connect(model=s.gemini_realtime_model, config=config) as session:
            await session.send_client_content(turns=types.Content(role="user", parts=[types.Part(
                text=f"In {LANGUAGES[lang]['name']}, say one short sentence: hello, is now a good time to talk?")]),
                turn_complete=True)
            async for msg in session.receive():
                sc = msg.server_content
                if sc and sc.model_turn:
                    audio += sum(len(p.inline_data.data) for p in sc.model_turn.parts if p.inline_data)
                if sc and sc.output_transcription and sc.output_transcription.text:
                    heard.append(sc.output_transcription.text)
                if sc and sc.turn_complete:
                    break
        print(f"live {s.gemini_realtime_model} {code}: ok in {time.monotonic() - t:.1f}s, {audio // 1000} kB audio ->",
              "".join(heard).strip()[:120])
    except Exception as exc:  # noqa: BLE001
        print(f"live {s.gemini_realtime_model} {code}: FAILED {type(exc).__name__}: {str(exc)[:200]}")


async def main(langs: list[str]) -> None:
    genai_client(get_settings())
    try:
        await text_model()
    except Exception as exc:  # noqa: BLE001
        print(f"text model: FAILED {type(exc).__name__}: {str(exc)[:200]}")
    for lang in langs:
        await asyncio.wait_for(live(lang), timeout=40)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:] or ["ur", "bn", "ar", "en"]))
