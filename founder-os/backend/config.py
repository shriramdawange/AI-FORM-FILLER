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


# Local model (Ollama). LM Studio: http://127.0.0.1:1234/v1 style bases also work via cloud path.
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

DB_PATH = get("FOUNDER_DB_PATH", str(ROOT / "backend" / "founder_os.db"))
HOST = get("HOST", "0.0.0.0")
PORT = int(get("PORT", "8000") or "8000")

FRONTEND_DIR = ROOT / "frontend"
