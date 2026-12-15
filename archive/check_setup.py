"""Verify GEMINI_API_KEY (.env or shell) by listing available Gemini models.

Usage:
    uv run python check_setup.py
    uv run python check_setup.py --model gemini-4-hydrogen
"""

import argparse
import sys
import time
from typing import Any

from dotenv import load_dotenv
from rich.console import Console

from config import DEFAULT_MODEL, ROOT_DIR, get_gemini_api_key, get_gemini_client, mask_api_key

console = Console()


def check_gemini_setup(model: str = DEFAULT_MODEL) -> dict[str, Any]:
    """Load .env, validate GEMINI_API_KEY, and verify it via client.models.list()."""
    load_dotenv(ROOT_DIR / ".env")
    api_key = get_gemini_api_key()
    client = get_gemini_client()

    t0 = time.perf_counter()
    models = [m.name.removeprefix("models/") for m in client.models.list() if getattr(m, "name", None)]
    elapsed_s = round(time.perf_counter() - t0, 2)

    return {
        "ok": True,
        "masked_key": mask_api_key(api_key),
        "model": model,
        "model_available": model in models,
        "model_count": len(models),
        "elapsed_s": elapsed_s,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify GEMINI_API_KEY via Gemini models.list()")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Model ID to check (default: {DEFAULT_MODEL})")
    args = parser.parse_args()

    try:
        info = check_gemini_setup(model=args.model)
    except RuntimeError as exc:
        console.print(f"[red]Setup check failed:[/red]\n{exc}")
        sys.exit(1)
    except Exception as exc:
        console.print(f"[red]Gemini API check failed:[/red] {exc}")
        console.print("\nCheck that your GEMINI_API_KEY is valid at https://aistudio.google.com/apikey")
        sys.exit(1)

    console.print(
        f"[green]✓ GEMINI_API_KEY valid[/green] ({info['masked_key']}) — "
        f"{info['model_count']} models accessible ({info['elapsed_s']}s)"
    )
    if info["model_available"]:
        console.print(f"[green]✓ Model available:[/green] {info['model']}")
    else:
        console.print(
            f"[yellow]! Model {info['model']!r} not in models.list()[/yellow] "
            "(override with GEMINI_MODEL in .env or --model)"
        )


if __name__ == "__main__":
    main()
