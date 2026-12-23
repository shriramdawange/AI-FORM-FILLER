"""Environment handling. Reads founder-os/.env if present, else process env."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # founder-os/


def _load_dotenv() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def get(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def get_list(name: str, default: str = "") -> list[str]:
    raw = get(name, default)
    return [x.strip() for x in raw.split(",") if x.strip()]


# Local model (Ollama).
LLM_BASE_URL = get("LLM_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
LLM_MODEL = get("LLM_MODEL")  # empty = auto-pick qwen3:4b / first qwen
EMBED_MODEL = get("EMBED_MODEL", "bge-m3")
EMBED_DIMS = 1024

# Optional cloud model (OpenAI-compatible). Used only when local Ollama is unreachable.
CLOUD_LLM_BASE_URL = get("CLOUD_LLM_BASE_URL").rstrip("/")
CLOUD_LLM_API_KEY = get("CLOUD_LLM_API_KEY")
CLOUD_LLM_MODEL = get("CLOUD_LLM_MODEL")

# Supabase. Empty secret key -> local SQLite store (app still fully works).
SUPABASE_URL = get("SUPABASE_URL").rstrip("/")
SUPABASE_SECRET_KEY = get("SUPABASE_SECRET_KEY")

# Production security: when set, every /api/* call (except /api/health) must
# send it as X-API-Key or Authorization: Bearer. Leave empty only on a private
# LAN / localhost you fully trust.
FOUNDER_API_KEY = get("FOUNDER_API_KEY")
CORS_ORIGINS = get_list("CORS_ORIGINS", "*")

# Notifications (optional; worker still records notifications in-app without them).
TELEGRAM_BOT_TOKEN = get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = get("TELEGRAM_CHAT_ID")
NOTIFY_WEBHOOK_URL = get("NOTIFY_WEBHOOK_URL")

# Calendar: owner-configured ICS feed URL (e.g. Google Calendar "Secret address").
CALENDAR_ICS_URL = get("CALENDAR_ICS_URL")
FOUNDER_TZ = get("FOUNDER_TZ", "Asia/Kolkata")

# Background worker (reminders, automations, follow-ups) when run as a server.
WORKER_ENABLED = get("WORKER_ENABLED", "1") not in ("0", "false", "no")
WORKER_INTERVAL_SEC = int(get("WORKER_INTERVAL_SEC", "60") or "60")

# Per-IP chat rate limit.
RATE_LIMIT_PER_MIN = int(get("RATE_LIMIT_PER_MIN", "30") or "30")

DB_PATH = get("FOUNDER_DB_PATH", str(ROOT / "backend" / "founder_os.db"))
HOST = get("HOST", "0.0.0.0")
PORT = int(get("PORT", "8000") or "8000")

FRONTEND_DIR = ROOT / "frontend"
