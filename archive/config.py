import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google.genai import Client

ROOT_DIR = Path(__file__).resolve().parent
PROMPTS_DIR = ROOT_DIR / "prompts"
TASKS_PATH = ROOT_DIR / "tasks.json"
DEFAULT_SYSTEM_PROMPT_PATH = PROMPTS_DIR / "v0_baseline.txt"

_PLACEHOLDER_KEYS = {
    "",
    "your-key",
    "your-gemini-api-key",
    "replace-me",
    "changeme",
}

# Load .env before reading model/pricing defaults (existing shell env vars take precedence).
load_dotenv(ROOT_DIR / ".env")

# Default to the cheap Flash-Lite model so the entire tutorial stays well under $5.
# Override with GEMINI_MODEL if you want to compare against a larger model.
DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")

# Approximate pricing per 1M tokens (USD) for budget tracking.
PRICE_PER_1M_INPUT = float(os.getenv("PRICE_PER_1M_INPUT", "0.10"))
PRICE_PER_1M_OUTPUT = float(os.getenv("PRICE_PER_1M_OUTPUT", "0.40"))


def mask_api_key(api_key: str) -> str:
    if len(api_key) < 10:
        return "****"
    return f"{api_key[:4]}...{api_key[-4:]}"


def get_gemini_api_key() -> str:
    """Return a configured Gemini API key or raise an actionable setup error."""
    load_dotenv(ROOT_DIR / ".env")
    api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    lowered = api_key.lower()
    if lowered in _PLACEHOLDER_KEYS or lowered.startswith("your-") or lowered.startswith("<your"):
        raise RuntimeError(
            "GEMINI_API_KEY is not set (or is still using a placeholder value).\n\n"
            "Set it in one of two ways:\n"
            "  1. Copy .env.example to .env and set GEMINI_API_KEY=\"your-key\"\n"
            "  2. Or export it in your shell: export GEMINI_API_KEY=\"your-key\"\n\n"
            "Get a key at: https://aistudio.google.com/apikey\n"
            "Then verify your setup with: uv run python check_setup.py"
        )
    return api_key


def get_gemini_client() -> Client:
    """Return a google-genai Client after verifying GEMINI_API_KEY is configured."""
    return Client(api_key=get_gemini_api_key())


def list_prompts() -> list[Path]:
    if not PROMPTS_DIR.exists():
        return []
    return sorted(PROMPTS_DIR.glob("*.txt"))


def load_system_prompt(path_or_name: Path | str | None = None) -> tuple[str, str]:
    if path_or_name is None:
        target = DEFAULT_SYSTEM_PROMPT_PATH
    else:
        candidate = Path(path_or_name)
        if candidate.exists():
            target = candidate
        elif (PROMPTS_DIR / f"{path_or_name}.txt").exists():
            target = PROMPTS_DIR / f"{path_or_name}.txt"
        elif (PROMPTS_DIR / str(path_or_name)).exists():
            target = PROMPTS_DIR / str(path_or_name)
        else:
            available = ", ".join(p.stem for p in list_prompts()) or "(none)"
            raise FileNotFoundError(
                f"System prompt not found: {path_or_name}. Available prompts: {available}"
            )
    return target.stem, target.read_text(encoding="utf-8").strip()


def load_tasks(split: str | None = None) -> list[dict[str, Any]]:
    tasks = json.loads(TASKS_PATH.read_text(encoding="utf-8"))
    if split and split != "all":
        return [t for t in tasks if t.get("split") == split]
    return tasks


def get_task(task_id: str) -> dict[str, Any]:
    for task in load_tasks():
        if task["id"] == task_id:
            return task
    raise ValueError(f"Unknown task_id: {task_id}")


def extract_usage(interaction: Any) -> dict[str, int]:
    usage = getattr(interaction, "usage", None)
    if not usage:
        return {"input_tokens": 0, "output_tokens": 0}

    input_tokens = getattr(usage, "total_input_tokens", None)
    if input_tokens is None:
        input_tokens = getattr(usage, "input_tokens", 0) or 0

    output_tokens = getattr(usage, "total_output_tokens", None)
    if output_tokens is None:
        output_tokens = getattr(usage, "output_tokens", 0) or 0

    return {
        "input_tokens": int(input_tokens),
        "output_tokens": int(output_tokens),
    }


def estimate_cost_usd(input_tokens: int, output_tokens: int) -> float:
    in_cost = (input_tokens / 1_000_000) * PRICE_PER_1M_INPUT
    out_cost = (output_tokens / 1_000_000) * PRICE_PER_1M_OUTPUT
    return round(in_cost + out_cost, 6)
