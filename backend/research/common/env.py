"""Read research/.env (KEY=VALUE lines) into the environment.

The OpenAI key lives ONLY in research/.env, which git ignores (backend/.gitignore:
".env"). Never write the key in code, in a notebook, or in a document.
"""
import os
from pathlib import Path

RESEARCH_DIR = Path(__file__).resolve().parent.parent


def load_env() -> None:
    path = RESEARCH_DIR / ".env"
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def openai_key() -> str:
    load_env()
    key = os.environ.get("OPENAI_API_KEY", "")
    if not key:
        raise SystemExit("Chưa có OPENAI_API_KEY. Tạo file backend/research/.env có dòng: OPENAI_API_KEY=sk-...")
    return key
