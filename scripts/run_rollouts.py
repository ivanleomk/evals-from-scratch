"""Run rollouts over prompts.json and save index.html + ATIF trajectory.json under rollouts/<model_config>/<prompt>/.

Usage:
    uv run python scripts/run_rollouts.py --mode single_shot
    uv run python scripts/run_rollouts.py --mode agent
    uv run python scripts/run_rollouts.py --mode agent --model gemini-4-hydrogen
    uv run python scripts/run_rollouts.py --mode agent --config-name agent_hydrogen --ids eggs-guide
"""

import argparse
import json
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai.interactions import FunctionCallStep
from rich.console import Console
from rich.table import Table

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROMPTS_PATH = ROOT / "prompts.json"
DEFAULT_MODEL = "gemini-3.5-flash-lite"

SINGLE_SHOT_SYSTEM_PROMPT = (
    "You are a frontend engineer. Build a nice, beautiful single-page website in `index.html`."
)
AGENT_SYSTEM_PROMPT = (
    "You're an expert frontend engineer. You have access to `read_file`, `write_file`, and `bash`. "
    "Write a complete, self-contained interactive website in `index.html` inside the current workspace."
)

TOOLS = [
    {
        "type": "function",
        "name": "read_file",
        "description": "Read a UTF-8 text file relative to the workspace.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string"}},
            "required": ["path"],
        },
    },
    {
        "type": "function",
        "name": "write_file",
        "description": "Create or overwrite a UTF-8 text file relative to the workspace.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "content": {"type": "string"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "type": "function",
        "name": "bash",
        "description": "Run a shell command inside the workspace directory and return stdout/stderr.",
        "parameters": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    },
]

console = Console()


def extract_html(text: str) -> str:
    match = re.search(r"```html\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    doc = re.search(r"(<!DOCTYPE html.*</html>)", text, flags=re.DOTALL | re.IGNORECASE)
    return doc.group(1).strip() if doc else text.strip()


def _safe_path(workspace: Path, rel_path: str) -> Path:
    target = (workspace / rel_path).resolve()
    if not target.is_relative_to(workspace.resolve()):
        raise ValueError(f"Path escapes workspace: {rel_path}")
    return target


def execute_tool(workspace: Path, name: str, args: dict[str, Any]) -> str:
    if name == "read_file":
        target = _safe_path(workspace, args["path"])
        return target.read_text(encoding="utf-8") if target.exists() else f"Error: not found: {args['path']}"

    if name == "write_file":
        target = _safe_path(workspace, args["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(args["content"], encoding="utf-8")
        return f"Wrote {len(args['content']):,} bytes to {args['path']}"

    if name == "bash":
        proc = subprocess.run(
            args["command"],
            shell=True,
            cwd=workspace,
            capture_output=True,
            text=True,
            timeout=15,
        )
        output = (proc.stdout + "\n" + proc.stderr).strip()
        return f"exit={proc.returncode}\n{output[:4000]}"

    return f"Error: unknown tool {name}"


def run_single_shot(client: genai.Client, task: dict[str, Any], out_dir: Path, model: str) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    prompt = (
        f"{task['prompt']}\n\n"
        "Return a single complete, self-contained HTML document (with inline CSS and JS) inside a ```html code block."
    )

    t0 = time.perf_counter()
    res = client.interactions.create(
        model=model,
        system_instruction=SINGLE_SHOT_SYSTEM_PROMPT,
        input=[{"type": "text", "text": prompt}],
    )
    elapsed_s = round(time.perf_counter() - t0, 2)

    site_html = extract_html(res.output_text or "")
    index_path = out_dir / "index.html"
    index_path.write_text(site_html, encoding="utf-8")

    prompt_tokens = getattr(res.usage, "total_input_tokens", 0) or 0
    completion_tokens = getattr(res.usage, "total_output_tokens", 0) or 0
    now = datetime.now(timezone.utc).isoformat()
    trajectory = {
        "schema_version": "ATIF-v1.0",
        "session_id": f"{task['id']}-{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}",
        "agent": {"name": "single-shot", "model_name": model},
        "steps": [
            {"step_id": 1, "timestamp": now, "source": "user", "message": task["prompt"]},
            {
                "step_id": 2,
                "timestamp": now,
                "source": "agent",
                "model_name": model,
                "message": (res.output_text or "").strip(),
                "metrics": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
            },
        ],
        "final_metrics": {
            "total_prompt_tokens": prompt_tokens,
            "total_completion_tokens": completion_tokens,
            "total_steps": 2,
            "elapsed_s": elapsed_s,
        },
    }
    (out_dir / "trajectory.json").write_text(json.dumps(trajectory, indent=2), encoding="utf-8")

    return {
        "id": task["id"],
        "mode": "single_shot",
        "model": model,
        "turns": 1,
        "elapsed_s": elapsed_s,
        "input_tokens": prompt_tokens,
        "output_tokens": completion_tokens,
        "bytes": len(site_html),
        "output_path": str(index_path.relative_to(ROOT)),
    }


def run_agent(
    client: genai.Client,
    task: dict[str, Any],
    workspace: Path,
    model: str,
    max_turns: int | None = None,
) -> dict[str, Any]:
    if workspace.exists():
        shutil.rmtree(workspace)
    workspace.mkdir(parents=True, exist_ok=True)

    steps: list[dict[str, Any]] = [
        {
            "step_id": 1,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "source": "user",
            "message": task["prompt"],
        }
    ]
    next_input: Any = [{"type": "text", "text": task["prompt"]}]
    previous_id: str | None = None
    total_in = total_out = 0
    turns = 0
    t0 = time.perf_counter()

    while True:
        turns += 1
        res = client.interactions.create(
            model=model,
            system_instruction=AGENT_SYSTEM_PROMPT if previous_id is None else None,
            input=next_input,
            previous_interaction_id=previous_id,
            tools=TOOLS,
        )
        previous_id = res.id
        prompt_tokens = (res.usage.total_input_tokens or 0) if res.usage else 0
        completion_tokens = (res.usage.total_output_tokens or 0) if res.usage else 0
        total_in += prompt_tokens
        total_out += completion_tokens

        step: dict[str, Any] = {
            "step_id": len(steps) + 1,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "source": "agent",
            "model_name": model,
            "message": (res.output_text or "").strip(),
            "metrics": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
        }

        tool_calls = [s for s in (res.steps or []) if isinstance(s, FunctionCallStep)]
        if not tool_calls:
            steps.append(step)
            break

        atif_calls = []
        atif_results = []
        tool_results = []
        for call in tool_calls:
            args = call.arguments or {}
            try:
                output = execute_tool(workspace, call.name, args)
            except Exception as exc:
                output = f"Error: {exc}"
            atif_calls.append(
                {
                    "tool_call_id": call.id,
                    "function_name": call.name,
                    "arguments": args,
                }
            )
            atif_results.append(
                {
                    "source_call_id": call.id,
                    "content": output[:500],
                }
            )
            tool_results.append(
                {
                    "type": "function_result",
                    "call_id": call.id,
                    "name": call.name,
                    "result": output,
                }
            )

        step["tool_calls"] = atif_calls
        step["observation"] = {"results": atif_results}
        steps.append(step)

        if max_turns is not None and turns >= max_turns:
            break
        next_input = tool_results

    elapsed_s = round(time.perf_counter() - t0, 2)
    trajectory = {
        "schema_version": "ATIF-v1.0",
        "session_id": f"{task['id']}-{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}",
        "agent": {"name": "first-agent", "model_name": model},
        "steps": steps,
        "final_metrics": {
            "total_prompt_tokens": total_in,
            "total_completion_tokens": total_out,
            "total_steps": len(steps),
            "elapsed_s": elapsed_s,
        },
    }
    (workspace / "trajectory.json").write_text(json.dumps(trajectory, indent=2), encoding="utf-8")

    index_path = workspace / "index.html"
    size_bytes = index_path.stat().st_size if index_path.exists() else 0

    return {
        "id": task["id"],
        "mode": "agent",
        "model": model,
        "turns": turns,
        "elapsed_s": elapsed_s,
        "input_tokens": total_in,
        "output_tokens": total_out,
        "bytes": size_bytes,
        "output_path": str(index_path.relative_to(ROOT)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run rollouts over prompts.json and save under rollouts/<model_config>/<prompt>/"
    )
    parser.add_argument("--prompts", type=Path, default=DEFAULT_PROMPTS_PATH, help="Path to prompts.json")
    parser.add_argument("--mode", choices=["single_shot", "agent"], default="single_shot", help="Rollout mode")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Gemini model ID (default: {DEFAULT_MODEL})")
    parser.add_argument("--max-turns", type=int, default=None, help="Optional max turns cap for agent mode")
    parser.add_argument("--ids", nargs="*", help="Optional subset of prompt IDs to run")
    parser.add_argument(
        "--config-name",
        help="Folder name under rollouts/ (default: <mode>_<model>)",
    )
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    client = genai.Client()

    tasks = json.loads(args.prompts.read_text(encoding="utf-8"))
    if args.ids:
        wanted = set(args.ids)
        tasks = [t for t in tasks if t["id"] in wanted]
        if not tasks:
            raise SystemExit(f"No prompts matched --ids {args.ids}")

    config_name = args.config_name or f"{args.mode}_{args.model}"
    run_root = ROOT / "rollouts" / config_name
    run_root.mkdir(parents=True, exist_ok=True)

    results = []
    for task in tasks:
        console.print(f"[bold]Running {args.mode}[/bold] ({args.model}) on [cyan]{task['id']}[/cyan]...")
        task_dir = run_root / task["id"]
        if args.mode == "single_shot":
            record = run_single_shot(client, task, task_dir, model=args.model)
        else:
            record = run_agent(client, task, task_dir, model=args.model, max_turns=args.max_turns)
        results.append(record)

    table = Table(title=f"Rollouts ({run_root.relative_to(ROOT)})")
    table.add_column("ID")
    table.add_column("Mode")
    table.add_column("Turns")
    table.add_column("Tokens (in/out)")
    table.add_column("Bytes")
    table.add_column("Time (s)")
    table.add_column("Output")

    for r in results:
        table.add_row(
            r["id"],
            r["mode"],
            str(r["turns"]),
            f"{r['input_tokens']}/{r['output_tokens']}",
            f"{r['bytes']:,}",
            f"{r['elapsed_s']:.2f}",
            r["output_path"],
        )

    console.print(table)


if __name__ == "__main__":
    main()
