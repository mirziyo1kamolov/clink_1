import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Config:
    bot_token: str
    superadmin_ids: tuple
    database_url: str
    notify_staff: bool
    webapp_url: str
    api_host: str
    api_port: int
    openai_api_key: str
    transcription_model: str


def load_config() -> Config:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("BOT_TOKEN .env faylida ko'rsatilmagan")

    # SUPERADMIN_IDS is preferred; legacy ADMIN_IDS remains supported.
    # Accept comma-separated IDs and shell-like list notation, e.g. [123, 456].
    raw = os.getenv("SUPERADMIN_IDS", "").strip() or os.getenv("ADMIN_IDS", "")
    raw = raw.strip().strip("[](){}").strip()
    id_parts = [part.strip().strip("'\"") for part in raw.split(",") if part.strip()]
    if any(not part.isdigit() for part in id_parts):
        raise RuntimeError("SUPERADMIN_IDS/ADMIN_IDS: Telegram ID larni vergul bilan ajrating, masalan [730566249, 730566248]")
    superadmin_ids = tuple(dict.fromkeys(int(part) for part in id_parts))
    if not superadmin_ids:
        raise RuntimeError("SUPERADMIN_IDS .env faylida ko'rsatilmagan")

    return Config(
        bot_token=token,
        superadmin_ids=superadmin_ids,
        database_url=os.getenv("DATABASE_URL", "").strip(),
        notify_staff=os.getenv("NOTIFY_STAFF", "1") == "1",
        webapp_url=os.getenv("WEBAPP_URL", "").strip(),
        api_host=os.getenv("API_HOST", "0.0.0.0"),
        api_port=int(os.getenv("API_PORT", "8000")),
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        transcription_model=os.getenv("TRANSCRIPTION_MODEL", "gpt-transcribe").strip(),
    )
