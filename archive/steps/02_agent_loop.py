"""Step 02: Agent loop rollout from scratch with the Gemini Interactions API.

Defines filesystem + shell tools, parses `function_call` steps, sends back
`function_result` payloads via `previous_interaction_id`, and saves a rollout
bundle (index.html + trajectory.json) for the Trajectory & SxS viewer.
"""

import argparse
import contextlib
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path
from typing import Any

from rich.console import Console

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import (
    DEFAULT_MODEL,
    ROOT_DIR,
    estimate_cost_usd,
    extract_usage,
    get_gemini_client,
    get_task,
    load_system_prompt,
)
from browser_tool import RolloutBrowser

console = Console()

TOOLS = [
    {
        "type": "function",
        "name": "list_files",
        "description": "List files in the current workspace directory.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "type": "function",
        "name": "read_file",
        "description": "Read a UTF-8 text file relative to the workspace.",
        "parameters": {
            "type": "object",
            "properties": {"path": {"type": "string", "description": "Relative file path"}},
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
                "path": {"type": "string", "description": "Relative file path"},
                "content": {"type": "string", "description": "Full file contents"},
            },
            "required": ["path", "content"],
        },
    },
    {
        "type": "function",
        "name": "edit_file",
        "description": "Replace an exact target string in an existing file.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old_text": {"type": "string"},
                "new_text": {"type": "string"},
            },
            "required": ["path", "old_text", "new_text"],
        },
    },
    {
        "type": "function",
        "name": "bash",
        "description": "Run a shell command inside the workspace directory.",
        "parameters": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    },
]

BROWSER_TOOL = {
    "type": "function",
    "name": "inspect_page",
    "description": "Render index.html in a live headless Chromium browser and return console errors, overflow, computed fonts, and layout metrics.",
    "parameters": {
        "type": "object",
        "properties": {
            "viewport": {
                "type": "string",
                "enum": ["desktop", "mobile"],
                "description": "Viewport size to test (desktop=1280x800, mobile=390x844).",
            }
        },
        "required": ["viewport"],
    },
}


def _safe_path(workspace: Path, rel_path: str) -> Path:
    target = (workspace / rel_path).resolve()
    if not str(target).startswith(str(workspace.resolve())):
        raise ValueError(f"Path escapes workspace: {rel_path}")
    return target


def execute_tool(
    workspace: Path,
    name: str,
    arguments: dict[str, Any],
    browser: RolloutBrowser | None = None,
) -> tuple[str, str | None, str | None]:
    if name == "inspect_page":
        if browser is None:
            return "Error: browser tool is not enabled for this rollout", None, None
        return browser.inspect_page(arguments.get("viewport", "desktop"))
    if name == "list_files":
        files = sorted(str(p.relative_to(workspace)) for p in workspace.rglob("*") if p.is_file())
        return ("\n".join(files) if files else "(empty workspace)"), None, None

    if name == "read_file":
        target = _safe_path(workspace, arguments["path"])
        if not target.exists():
            return f"Error: file not found: {arguments['path']}", None, None
        return target.read_text(encoding="utf-8"), None, None

    if name == "write_file":
        target = _safe_path(workspace, arguments["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(arguments["content"], encoding="utf-8")
        return f"Wrote {len(arguments['content'])} bytes to {arguments['path']}", None, None

    if name == "edit_file":
        target = _safe_path(workspace, arguments["path"])
        if not target.exists():
            return f"Error: file not found: {arguments['path']}", None, None
        text = target.read_text(encoding="utf-8")
        if arguments["old_text"] not in text:
            return "Error: old_text not found in file", None, None
        updated = text.replace(arguments["old_text"], arguments["new_text"], 1)
        target.write_text(updated, encoding="utf-8")
        return f"Updated {arguments['path']}", None, None

    if name == "bash":
        proc = subprocess.run(
            arguments["command"],
            shell=True,
            cwd=workspace,
            capture_output=True,
            text=True,
            timeout=20,
        )
        output = (proc.stdout + "\n" + proc.stderr).strip()
        return f"exit={proc.returncode}\n{output[:4000]}", None, None

    return f"Error: unknown tool {name}", None, None


def run_agent(
    prompt_text: str,
    task_id: str,
    workspace: Path,
    model: str = DEFAULT_MODEL,
    max_turns: int = 8,
    verbose: bool = True,
    system_prompt: str | None = None,
    prompt_name: str = "v0_baseline",
    with_browser: bool = False,
    skill_path: Path | None = None,
) -> dict[str, Any]:
    if workspace.exists():
        shutil.rmtree(workspace)
    workspace.mkdir(parents=True, exist_ok=True)

    if system_prompt is None:
        prompt_name, system_prompt = load_system_prompt()

    skill_name = skill_path.stem if skill_path else None
    skill_block = f"\n\n## Active Skill ({skill_name})\n{skill_path.read_text(encoding='utf-8').strip()}" if skill_path else ""

    active_tools = TOOLS + ([BROWSER_TOOL] if with_browser else [])
    browser_hint = (
        " After writing `index.html`, call `inspect_page` on desktop and mobile. "
        "You will receive the live rendered screenshot image and DOM metrics. "
        "Critique the screenshot brutally like a design director — fix any bland layout, weak contrast, clipping, "
        "missing visuals, or flat controls, then re-verify with `inspect_page`."
        if with_browser
        else ""
    )

    client = get_gemini_client()
    next_input: Any = (
        f"{system_prompt}{skill_block}\n\n"
        f"Use your tools to write `index.html` in the current workspace.{browser_hint}\n\n"
        f"Task:\n{prompt_text}"
    )
    previous_id: str | None = None
    trajectory_turns: list[dict[str, Any]] = []
    total_in = 0
    total_out = 0
    t0 = time.perf_counter()

    browser_cm = RolloutBrowser(workspace) if with_browser else contextlib.nullcontext(None)
    with browser_cm as browser:
        for turn_idx in range(1, max_turns + 1):
            turn_start = time.perf_counter()
            completion = client.interactions.create(
                model=model,
                input=next_input,
                previous_interaction_id=previous_id,
                tools=active_tools,
            )
            turn_elapsed = round(time.perf_counter() - turn_start, 2)
            previous_id = completion.id

            usage = extract_usage(completion)
            total_in += usage["input_tokens"]
            total_out += usage["output_tokens"]

            steps = completion.steps or []
            tool_calls = [step for step in steps if getattr(step, "type", None) == "function_call"]

            turn_record: dict[str, Any] = {
                "turn": turn_idx,
                "elapsed_s": turn_elapsed,
                "usage": usage,
                "assistant_text": (completion.output_text or "").strip(),
                "tool_calls": [],
            }

            if not tool_calls:
                trajectory_turns.append(turn_record)
                if verbose:
                    console.print(f"[dim]turn {turn_idx}: final response ({turn_elapsed}s)[/dim]")
                break

            tool_results = []
            for call in tool_calls:
                args = call.arguments or {}
                if verbose:
                    console.print(f"[cyan]turn {turn_idx}: {call.name}({list(args.keys())})[/cyan]")
                shot_name = None
                b64_png = None
                try:
                    result_text, shot_name, b64_png = execute_tool(workspace, call.name, args, browser=browser)
                except Exception as exc:
                    result_text = f"Error: {exc}"

                record_entry: dict[str, Any] = {
                    "id": call.id,
                    "name": call.name,
                    "arguments": args,
                    "result": result_text[:2000],
                }
                if shot_name:
                    record_entry["screenshot"] = shot_name
                turn_record["tool_calls"].append(record_entry)

                if b64_png:
                    payload: Any = [
                        {"type": "text", "text": result_text},
                        {"type": "image", "data": b64_png, "mime_type": "image/png"},
                    ]
                else:
                    payload = result_text

                tool_results.append(
                    {
                        "type": "function_result",
                        "call_id": call.id,
                        "name": call.name,
                        "result": payload,
                    }
                )

            trajectory_turns.append(turn_record)
            next_input = tool_results

    elapsed_s = round(time.perf_counter() - t0, 2)
    cost_usd = estimate_cost_usd(total_in, total_out)

    rollout = {
        "id": str(workspace.relative_to(ROOT_DIR / "dist")),
        "mode": "agent_browser" if with_browser else "agent",
        "prompt_name": prompt_name,
        "skill_name": skill_name,
        "task_id": task_id,
        "model": model,
        "prompt": prompt_text,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "turns": len(trajectory_turns),
        "elapsed_s": elapsed_s,
        "usage": {"input_tokens": total_in, "output_tokens": total_out},
        "cost_usd": cost_usd,
        "trajectory": trajectory_turns,
        "output_path": str(workspace / "index.html"),
    }

    (workspace / "trajectory.json").write_text(json.dumps(rollout, indent=2), encoding="utf-8")
    return rollout


def main() -> None:
    parser = argparse.ArgumentParser(description="Step 02: Agent rollout (+ optional SxS single-shot)")
    parser.add_argument("--task", default="eggs-guide", help="Task ID from tasks.json")
    parser.add_argument("--prompt", help="Optional custom prompt (overrides --task)")
    parser.add_argument("--system-prompt", type=Path, help="Path to system prompt file (default: prompts/v0_baseline.txt)")
    parser.add_argument("--skill", type=Path, help="Optional skill markdown file (e.g. skills/threejs.md)")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Gemini model ID")
    parser.add_argument("--max-turns", type=int, default=8)
    parser.add_argument("--with-single-shot", action="store_true", help="Also run a single-shot rollout for SxS")
    parser.add_argument("--with-browser", action="store_true", help="Spawn a local headless Chromium instance per rollout")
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

    if args.with_single_shot:
        step01 = import_module("01_single_shot")
        s_dir = ROOT_DIR / "dist" / task_id / f"single_shot_{prompt_name}_{ts}"
        s_rollout = step01.run_single_shot(
            prompt_text,
            task_id,
            s_dir,
            model=args.model,
            system_prompt=system_prompt,
            prompt_name=prompt_name,
        )
        console.print(f"[green]Saved single-shot[/green] dist/{s_rollout['id']} (${s_rollout['cost_usd']:.5f})")

    mode_prefix = "agent_browser" if args.with_browser else "agent"
    skill_tag = f"_{args.skill.stem}" if args.skill else ""
    a_dir = ROOT_DIR / "dist" / task_id / f"{mode_prefix}_{prompt_name}{skill_tag}_{ts}"
    a_rollout = run_agent(
        prompt_text,
        task_id,
        a_dir,
        model=args.model,
        max_turns=args.max_turns,
        system_prompt=system_prompt,
        prompt_name=prompt_name,
        with_browser=args.with_browser,
        skill_path=args.skill,
    )
    u = a_rollout["usage"]
    console.print(
        f"[green]Saved agent rollout[/green] dist/{a_rollout['id']}  "
        f"turns={a_rollout['turns']}  tokens={u['input_tokens']}in/{u['output_tokens']}out  "
        f"cost=${a_rollout['cost_usd']:.5f}  time={a_rollout['elapsed_s']}s"
    )
    if args.with_single_shot:
        console.print(
            f"Compare side-by-side: [bold]uv run python viewer.py "
            f"--left dist/{s_rollout['id']} --right dist/{a_rollout['id']}[/bold]"
        )
    else:
        console.print("Inspect it with: [bold]uv run python viewer.py[/bold]")


if __name__ == "__main__":
    main()
