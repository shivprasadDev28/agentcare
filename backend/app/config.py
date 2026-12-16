"""Central configuration. Every value can be overridden with an environment
variable or a `.env` file in the project root (KEY=VALUE per line)."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv() -> None:
    f = ROOT / ".env"
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


class Settings:
    # server
    HOST = _env("HA_HOST", "127.0.0.1")
    PORT = int(_env("HA_PORT", "8000"))
    # storage
    DB_PATH = Path(_env("HA_DB_PATH", str(ROOT / "backend" / "data" / "healthagent.db")))
    ARTIFACT_DIR = Path(_env("HA_ARTIFACT_DIR", str(ROOT / "ml" / "artifacts")))
    KB_DIR = Path(_env("HA_KB_DIR", str(ROOT / "kb")))
    WEB_DIR = Path(_env("HA_WEB_DIR", str(ROOT / "web")))
    # auth
    SESSION_DAYS = int(_env("HA_SESSION_DAYS", "7"))
    COOKIE_NAME = "ha_session"
    COOKIE_SECURE = _env("HA_COOKIE_SECURE", "0") == "1"
    MAX_LOGIN_FAILS = int(_env("HA_MAX_LOGIN_FAILS", "5"))
    LOGIN_LOCK_SECONDS = int(_env("HA_LOGIN_LOCK_SECONDS", "60"))
    # LLM (Ollama)
    OLLAMA_URL = _env("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    OLLAMA_MODEL = _env("OLLAMA_MODEL", "qwen2.5:3b-instruct")
    LLM_ENABLED = _env("HA_LLM_ENABLED", "1") == "1"
    LLM_NUM_CTX = int(_env("HA_LLM_NUM_CTX", "2048"))       # keep small: CPU + 16 GB RAM
    LLM_EXTRACT_TIMEOUT = float(_env("HA_LLM_EXTRACT_TIMEOUT", "90"))
    LLM_REPORT_TIMEOUT = float(_env("HA_LLM_REPORT_TIMEOUT", "240"))
    LLM_FIRST_TOKEN_TIMEOUT = float(_env("HA_LLM_FIRST_TOKEN_TIMEOUT", "120"))
    LLM_REPORT_TOKENS = int(_env("HA_LLM_REPORT_TOKENS", "220"))
    LLM_KEEP_ALIVE = _env("HA_LLM_KEEP_ALIVE", "30m")
    LLM_THREADS = int(_env("HA_LLM_THREADS", "0"))          # 0 = let Ollama decide
    # agent behaviour
    MAX_QUESTIONS = int(_env("HA_MAX_QUESTIONS", "5"))
    CONF_STOP = float(_env("HA_CONF_STOP", "0.70"))
    MIN_INFO_GAIN = float(_env("HA_MIN_INFO_GAIN", "0.03"))  # bits
    TOP_K = int(_env("HA_TOP_K", "3"))
    MAX_MESSAGE_CHARS = 1500


settings = Settings()
