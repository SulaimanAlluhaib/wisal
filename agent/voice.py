"""The voice model's configuration, shared by the agent and the simulated customer."""

from __future__ import annotations

import functools
import ssl

from shared.settings import Settings


@functools.lru_cache(maxsize=1)
def shared_tls() -> ssl.SSLContext:
    """One TLS context for every session: building one per session parses the CA bundle on the event loop
    and stalls the audio for a second or more. Built in prewarm, off the call path."""
    return ssl.create_default_context()


def realtime_options(settings: Settings, language_code: str) -> dict:
    """RealtimeModel kwargs. One language per call, set in BOTH transcription directions: with no code the
    model guesses per utterance and returns other scripts."""
    from google.genai import types

    codes = [language_code]
    return {
        "model": settings.gemini_realtime_model,
        "voice": settings.gemini_realtime_voice,
        "language": language_code,
        "vertexai": True,
        "project": settings.google_cloud_project or None,
        "location": settings.gemini_realtime_location or settings.google_cloud_location,
        "temperature": 0.6,
        "input_audio_transcription": types.AudioTranscriptionConfig(language_codes=codes),
        "output_audio_transcription": types.AudioTranscriptionConfig(language_codes=codes),
        "realtime_input_config": types.RealtimeInputConfig(automatic_activity_detection=types.AutomaticActivityDetection(
            disabled=False,
            start_of_speech_sensitivity=types.StartSensitivity[f"START_SENSITIVITY_{settings.start_of_speech_sensitivity.upper()}"],
            end_of_speech_sensitivity=types.EndSensitivity[f"END_SENSITIVITY_{settings.end_of_speech_sensitivity.upper()}"],
            prefix_padding_ms=settings.prefix_padding_ms,
            silence_duration_ms=settings.silence_duration_ms)),
        # Both keys: the HTTP path reads "verify", the Live websocket path reads "ssl".
        "http_options": types.HttpOptions(client_args={"verify": shared_tls()},
                                          async_client_args={"verify": shared_tls(), "ssl": shared_tls()}),
    }
