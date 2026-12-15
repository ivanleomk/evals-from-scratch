"""Step 01: Single-shot rollout with the Gemini Interactions API.

Sends a system prompt + task prompt in one call to the configured Gemini model,
extracts index.html, and saves a rollout bundle (index.html + trajectory.json)
under dist/<task_id>/ for inspection in viewer.py.
"""

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from rich.console import Console
from rich.table import Table

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import (
    DEFAULT_MODEL,
    ROOT_DIR,
    estimate_cost_usd,
    extract_usage,
    get_gemini_client,
    get_task,
    list_prompts,
    load_system_prompt,
    load_tasks,
)
from grader import extract_html_from_text

console = Console()

USER_PROMPT_TEMPLATE = """Task:
{task_prompt}

Return a single complete, self-contained HTML document (with inline CSS and JS) inside a ```html code block."""


def build_user_prompt(task_prompt: str) -> str:
    return USER_PROMPT_TEMPLATE.format(task_prompt=task_prompt.strip())


def run_single_shot(
    prompt_text: str,
    task_id: str,
    out_dir: Path,
    model: str = DEFAULT_MODEL,
    system_prompt: str | None = None,
    prompt_name: str = "v0_baseline",
) -> dict:
    client = get_gemini_client()
    out_dir.mkdir(parents=True, exist_ok=True)

    if system_prompt is None:
        prompt_name, system_prompt = load_system_prompt()

    user_prompt = build_user_prompt(prompt_text)

    t0 = time.perf_counter()
    interaction = client.interactions.create(
        model=model,
        system_instruction=system_prompt,
        input=user_prompt,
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


def _print_tasks() -> None:
    table = Table(title="Available Tasks (tasks.json)")
    table.add_column("ID")
    table.add_column("Split")
    table.add_column("Title")
    for task in load_tasks("all"):
        table.add_row(task["id"], task.get("split", "dev"), task["title"])
    console.print(table)


def _print_prompts() -> None:
    table = Table(title="Available System Prompts (prompts/)")
    table.add_column("Name")
    table.add_column("Path")
    table.add_column("Preview")
    for path in list_prompts():
        first_line = path.read_text(encoding="utf-8").strip().splitlines()[0]
        table.add_row(path.stem, str(path.relative_to(ROOT_DIR)), first_line[:90])
    console.print(table)


def main() -> None:
    parser = argparse.ArgumentParser(description="Step 01: Single-shot rollout")
    parser.add_argument("--task", default="eggs-guide", help="Task ID from tasks.json")
    parser.add_argument("--prompt", help="Optional custom prompt (overrides --task)")
    parser.add_argument(
        "--system-prompt",
        help="Prompt name (e.g. v0_baseline, v2_craft) or path to a prompt file",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Gemini model ID (default: {DEFAULT_MODEL})")
    parser.add_argument("--list-tasks", action="store_true", help="List available tasks and exit")
    parser.add_argument("--list-prompts", action="store_true", help="List available system prompts and exit")
    args = parser.parse_args()

    if args.list_tasks:
        _print_tasks()
        return
    if args.list_prompts:
        _print_prompts()
        return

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

    try:
        rollout = run_single_shot(
            prompt_text,
            task_id,
            out_dir,
            model=args.model,
            system_prompt=system_prompt,
            prompt_name=prompt_name,
        )
    except RuntimeError as exc:
        console.print(f"[red]Error:[/red]\n{exc}")
        sys.exit(1)

    u = rollout["usage"]
    console.print(
        f"[green]Saved rollout[/green] dist/{rollout['id']}  "
        f"prompt={prompt_name}  tokens={u['input_tokens']}in/{u['output_tokens']}out  "
        f"cost=${rollout['cost_usd']:.5f}  time={rollout['elapsed_s']}s"
    )
    console.print("Inspect it with: [bold]uv run python viewer.py[/bold]")


if __name__ == "__main__":
    main()
