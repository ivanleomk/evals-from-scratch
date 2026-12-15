import json
import os
from pathlib import Path
from typing import Any

# Default to the cheap Flash-Lite model so the entire tutorial stays well under $5.
# Override with GEMINI_MODEL if you want to compare against a larger model.
DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")

# Approximate pricing per 1M tokens (USD) for budget tracking.
PRICE_PER_1M_INPUT = float(os.getenv("PRICE_PER_1M_INPUT", "0.10"))
PRICE_PER_1M_OUTPUT = float(os.getenv("PRICE_PER_1M_OUTPUT", "0.40"))

ROOT_DIR = Path(__file__).resolve().parent
TASKS_PATH = ROOT_DIR / "tasks.json"
DEFAULT_SYSTEM_PROMPT_PATH = ROOT_DIR / "prompts" / "v0_baseline.txt"


def load_system_prompt(path: Path | None = None) -> tuple[str, str]:
    target = path or DEFAULT_SYSTEM_PROMPT_PATH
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
