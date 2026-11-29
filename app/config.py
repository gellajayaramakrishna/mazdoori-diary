"""App settings, read once from environment variables (and a local .env file)."""
import os
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # dotenv is optional at runtime
    pass

BASE_DIR = Path(__file__).resolve().parent.parent


def _paise(name: str, default: str) -> int:
    """A rupee amount like "513.50" from the environment, as whole paise (bad values fall back to the default)."""
    for raw in (os.getenv(name, default), default):
        try:
            v = round(float(raw) * 100)
            if v >= 0:
                return v
        except (TypeError, ValueError):
            continue
    return 0


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    db_path: str = os.getenv("DB_PATH", str(BASE_DIR / "data" / "mazdoori.db"))

    # Speech-to-text (any OpenAI-compatible /audio/transcriptions endpoint)
    stt_api_key: str = os.getenv("STT_API_KEY", "")
    stt_base_url: str = os.getenv("STT_BASE_URL", "https://api.groq.com/openai/v1")
    stt_model: str = os.getenv("STT_MODEL", "whisper-large-v3")

    # Language model (any OpenAI-compatible /chat/completions endpoint)
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    llm_base_url: str = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
    llm_model: str = os.getenv("LLM_MODEL", "llama-3.3-70b-versatile")
    llm_timeout: float = float(os.getenv("LLM_TIMEOUT", "8"))

    # Business rules
    max_daily_wage_rupees: int = _int("MAX_DAILY_WAGE", 3000)
    max_hours: int = _int("MAX_HOURS", 16)
    no_reply_hours: int = _int("NO_REPLY_HOURS", 48)
    max_backdate_days: int = _int("MAX_BACKDATE_DAYS", 60)

    # Legal minimum wage for one full day (0 turns the check off). Default: Gujarat, unskilled,
    # 1 Oct 2026 to 31 Mar 2027, lowest zone (Rs 441 basic + Rs 72.50 special allowance).
    min_daily_wage_paise: int = _paise("MIN_DAILY_WAGE", "513.50")
    min_wage_note: str = os.getenv("MIN_WAGE_NOTE", "Gujarat, unskilled work, 1 Oct 2026 to 31 Mar 2027")

    # Fill demo data on startup when the database is empty (handy on Render free tier)
    seed_on_start: bool = os.getenv("SEED_ON_START", "0") == "1"

    @property
    def stt_enabled(self) -> bool:
        return bool(self.stt_api_key)

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_api_key)


settings = Settings()
