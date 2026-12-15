"""Step 01: Single-shot rollout with the Gemini Interactions API.

Sends a single prompt to the cheap Flash-Lite model, extracts index.html,
and saves a rollout bundle (index.html + trajectory.json) for the viewer.
"""

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from google.genai import Client
from rich.console import Console

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import DEFAULT_MODEL, ROOT_DIR, estimate_cost_usd, extract_usage, get_task, load_system_prompt
from grader import extract_html_from_text

console = Console()


def run_single_shot(
    prompt_text: str,
    task_id: str,
    out_dir: Path,
    model: str = DEFAULT_MODEL,
    system_prompt: str | None = None,
    prompt_name: str = "v0_baseline",
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    client = Client()

    if system_prompt is None:
        prompt_name, system_prompt = load_system_prompt()

    prompt = f"""{system_prompt}

Task:
{prompt_text}

Return a single complete, self-contained HTML document (with inline CSS and JS) inside a ```html code block."""

    t0 = time.perf_counter()
    interaction = client.interactions.create(
        model=model,
        input=prompt,
    )
    elapsed_s = round(time.perf_counter() - t0, 2)

    raw_text = (interaction.output_text or "").strip()
    html = extract_html_from_text(raw_text)
    (out_dir / "index.html").write_text(html, encoding="utf-8")

    usage = extract_usage(interaction)
    cost_usd = estimate_cost_usd(usage["input_tokens"], usage["output_tokens"])

    rollout = {
        "id": str(out_dir.relative_to(ROOT_DIR / "dist")),
        "mode": "single_shot",
        "prompt_name": prompt_name,
        "task_id": task_id,
        "model": model,
        "prompt": prompt_text,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "turns": 1,
        "elapsed_s": elapsed_s,
        "usage": usage,
        "cost_usd": cost_usd,
        "trajectory": [
            {
                "turn": 1,
                "elapsed_s": elapsed_s,
                "usage": usage,
                "assistant_text": raw_text,
                "tool_calls": [],
            }
        ],
        "output_path": str(out_dir / "index.html"),
    }

    (out_dir / "trajectory.json").write_text(json.dumps(rollout, indent=2), encoding="utf-8")
    return rollout


def main() -> None:
    parser = argparse.ArgumentParser(description="Step 01: Single-shot rollout")
    parser.add_argument("--task", default="eggs-guide", help="Task ID from tasks.json")
    parser.add_argument("--prompt", help="Optional custom prompt (overrides --task)")
    parser.add_argument("--system-prompt", type=Path, help="Path to system prompt file (default: prompts/v0_baseline.txt)")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Gemini model ID")
    args = parser.parse_args()

    prompt_name, system_prompt = load_system_prompt(args.system_prompt)

    if args.prompt:
        task_id = "custom"
        prompt_text = args.prompt
    else:
        task = get_task(args.task)
        task_id = task["id"]
        prompt_text = task["prompt"]

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_dir = ROOT_DIR / "dist" / task_id / f"single_shot_{prompt_name}_{ts}"
    rollout = run_single_shot(
        prompt_text,
        task_id,
        out_dir,
        model=args.model,
        system_prompt=system_prompt,
        prompt_name=prompt_name,
    )

    u = rollout["usage"]
    console.print(
        f"[green]Saved rollout[/green] {rollout['id']}  "
        f"tokens={u['input_tokens']}in/{u['output_tokens']}out  "
        f"cost=${rollout['cost_usd']:.5f}  time={rollout['elapsed_s']}s"
    )
    console.print("Inspect it with: [bold]uv run python viewer.py[/bold]")


if __name__ == "__main__":
    main()
