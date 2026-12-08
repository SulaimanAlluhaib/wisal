"""Vertex AI credentials and the text-model client. The LiveKit Google plugin reads Application Default
Credentials, which take a file path only, so a JSON-in-env key is written to a private temp file. Never logged."""

from __future__ import annotations

import atexit
import base64
import json
import os
import tempfile
from functools import lru_cache

from shared.settings import ROOT, Settings

_written: str | None = None


def _remove() -> None:
    if _written and os.path.exists(_written):
        try:
            os.unlink(_written)
        except OSError:
            pass


def ensure_adc(settings: Settings) -> str | None:
    global _written
    path = settings.google_application_credentials.strip().strip("'\"")
    if path:
        if not os.path.exists(path):
            local = ROOT / os.path.basename(path.replace("\\", "/"))
            if local.exists():
                path = str(local)
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = path
        return path
    raw = settings.google_credentials_json.strip()
    if not raw:
        return os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    text = raw if raw.startswith("{") else base64.b64decode(raw).decode("utf-8")
    if _written is None:
        fd, _written = tempfile.mkstemp(prefix="gcp-sa-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(json.loads(text)))
        atexit.register(_remove)
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = _written
    return _written


@lru_cache(maxsize=4)
def _client(project: str | None, location: str):
    from google import genai

    return genai.Client(vertexai=True, project=project, location=location)


def genai_client(settings: Settings):
    ensure_adc(settings)
    return _client(settings.google_cloud_project or None,
                   settings.gemini_text_location or settings.google_cloud_location or "us-central1")


def json_llm(settings: Settings):
    """The text model with a JSON schema, temperature 0 and no thinking: fast and repeatable."""
    from google.genai import types

    client = genai_client(settings)

    async def call(prompt: str, schema: dict) -> dict:
        r = await client.aio.models.generate_content(
            model=settings.gemini_text_model, contents=prompt,
            config=types.GenerateContentConfig(temperature=0, response_mime_type="application/json",
                                               response_schema=schema,
                                               thinking_config=types.ThinkingConfig(thinking_budget=0)))
        return json.loads(r.text or "{}")

    return call
