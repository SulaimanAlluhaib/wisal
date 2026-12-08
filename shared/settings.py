"""One settings object for the backend and the agent worker, read from the environment / .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    timezone: str = "Asia/Riyadh"
    #: The name the agent introduces itself with. The partner's brand on the stage; change it in .env.
    operator_name: str = "customer service"

    # --- backend. The database lives outside the project folder so a synced folder never locks it.
    database_path: str = str(Path.home() / ".wisal" / "wisal.sqlite")
    # The call log, inside the app: one JSON file and one stereo recording (customer left, agent right) per call,
    # and calls.csv with a row each (backend/calllog.py). Never committed: logs/ is in .gitignore.
    logs_dir: str = str(ROOT / "logs")
    recordings_dir: str = str(ROOT / "logs" / "recordings")  # empty turns recording off
    service_token: str = "dev-service-token-change-me"
    # 8810: another local project already listens on 8800.
    port: int = 8810
    backend_internal_url: str = "http://127.0.0.1:8810"
    seed: int = 6
    #: "Today" for the synthetic world. Empty = the real date. Fixed (judging day) so every date in the demo
    #: reproduces; the stage lines are placed relative to it either way.
    today: str = "2026-12-08"
    #: Contact window (Riyadh time). Calls outside it are refused by the backend.
    call_window_start: int = 9
    call_window_end: int = 22

    # --- LiveKit
    livekit_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    livekit_agent_name: str = "wisal-agent"
    #: The worker's own health port. 8081 (the default) is taken by another local agent worker.
    agent_http_port: int = 8091

    # --- Gemini on Vertex. A key path, or the JSON itself (raw or base64).
    google_application_credentials: str = ""
    google_credentials_json: str = ""
    google_cloud_project: str = ""
    google_cloud_location: str = "us-central1"
    # The voice model and its region go together. Gemini Live is offered in more regions than us-central1; check
    # the model's region list before changing either. The demo runs outside KSA (README, Hosting).
    gemini_realtime_model: str = "gemini-3.8-live"
    gemini_realtime_location: str = "us-central1"
    gemini_realtime_voice: str = "Charon"  # male: the assistant is «مساعد ذكي»
    customer_voice: str = "Puck"
    gemini_text_model: str = "gemini-2.5-flash"
    gemini_text_location: str = ""

    # --- turn taking
    # LOW and 800 ms (were HIGH and 500): a customer's half-second pause mid-sentence («الله يعافيك، … ») ended
    # their turn, and the agent answered over the rest of the sentence on nearly every turn (7 Dec).
    end_of_speech_sensitivity: str = "low"
    start_of_speech_sensitivity: str = "low"
    silence_duration_ms: int = 800
    # How long the customer must speak before the voice model hears a turn (and, while it talks, cuts itself off:
    # Gemini stops at any detected speech, and LiveKit applies no minimum for it). 300 ms: each «إيه» stopped the
    # agent, which restarted its sentence, «باقة ماكس 115» 15 times in 40 s. 800 ms: a short «إيه» answer to
    # «يناسبك نسولف؟» was not heard and the line sat silent 40 s (data_ar tests, 7 Dec). 500 ms sits between;
    # a missed short answer is now re-asked after STALL_NUDGE_S (agent/worker.py).
    prefix_padding_ms: int = 500
    max_call_duration_s: int = 300


@lru_cache
def get_settings() -> Settings:
    return Settings()
