"""Step 03: Scripted eval runner + automated grading + trajectories.

Runs the full task suite in tasks.json across single_shot and agent modes,
grades every rollout with grader.py, and writes index.html + trajectory.json
under dist/eval_<run_id>/ so they show up directly in viewer.py.
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from importlib import import_module
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import DEFAULT_MODEL, ROOT_DIR, load_system_prompt, load_tasks
from grader import grade_workspace
from steps_01_helper import print_grade_summary

console = Console()


def inspect_trajectory(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    grade = data.get("grade")
    grade_str = f"score={grade['score']}/{grade['max_score']}  passed={grade['passed']}  " if grade else ""
    header = (
        f"mode={data['mode']}  task={data['task_id']}  model={data['model']}\n"
        f"{grade_str}turns={data['turns']}  cost=${data['cost_usd']:.5f}"
    )
    console.print(Panel(header, title=str(path)))

    if grade:
        failed = [c for c in grade["checks"] if not c["passed"]]
        if failed:
            console.print("[red]Failed checks:[/red]")
            for c in failed:
                console.print(f"  - {c['name']}: {c['detail']}")

    for turn in data.get("trajectory", []):
        console.print(f"\n[bold]Turn {turn['turn']}[/bold] ({turn['elapsed_s']}s)")
        if turn.get("assistant_text"):
            console.print(f"  assistant: {turn['assistant_text'][:300]}")
        for call in turn.get("tool_calls", []):
            console.print(f"  [cyan]tool[/cyan]: {call['name']}({list(call['arguments'].keys())})")
            console.print(f"    -> {call['result'][:200]}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Step 03: Scripted eval runner + grader")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--modes", nargs="+", default=["single_shot", "agent"], choices=["single_shot", "agent"])
    parser.add_argument(
        "--split",
        default="dev",
        choices=["dev", "test", "val", "all"],
        help="Dataset split to run (default: dev; hold out val for final results)",
    )
    parser.add_argument("--tasks", nargs="*", help="Optional subset of task IDs (overrides --split)")
    parser.add_argument("--system-prompt", type=Path, help="Path to system prompt file (default: prompts/v0_baseline.txt)")
    parser.add_argument("--max-turns", type=int, default=8)
    parser.add_argument("--inspect", type=Path, help="Inspect an existing trajectory.json file in the terminal")
    args = parser.parse_args()

    if args.inspect:
        inspect_trajectory(args.inspect)
        return

    step01 = import_module("01_single_shot")
    step02 = import_module("02_agent_loop")

    if args.tasks:
        all_tasks = [t for t in load_tasks("all") if t["id"] in set(args.tasks)]
    else:
        all_tasks = load_tasks(args.split)

    prompt_name, system_prompt = load_system_prompt(args.system_prompt)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    run_root = ROOT_DIR / "dist" / f"eval_{args.split}_{prompt_name}_{run_id}"

    results = []
    for mode in args.modes:
        for task in all_tasks:
            console.print(f"[bold]Running {mode} ({prompt_name}) on {task['id']}...[/bold]")
            workspace = run_root / task["id"] / mode
            if mode == "single_shot":
                rollout = step01.run_single_shot(
                    task["prompt"],
                    task["id"],
                    workspace,
                    model=args.model,
                    system_prompt=system_prompt,
                    prompt_name=prompt_name,
                )
            else:
                rollout = step02.run_agent(
                    task["prompt"],
                    task["id"],
                    workspace,
                    model=args.model,
                    max_turns=args.max_turns,
                    verbose=False,
                    system_prompt=system_prompt,
                    prompt_name=prompt_name,
                )

            grade = grade_workspace(workspace, task)
            rollout["grade"] = grade
            traj_payload = {**rollout, "grade": grade.model_dump()}
            (workspace / "trajectory.json").write_text(json.dumps(traj_payload, indent=2), encoding="utf-8")
            results.append(rollout)

    print_grade_summary(console, results)

    summary = Table(title=f"Run Summary (eval_{run_id})")
    summary.add_column("Mode")
    summary.add_column("Pass Rate")
    summary.add_column("Avg Score")
    summary.add_column("Total Cost ($)")

    for mode in args.modes:
        mode_results = [r for r in results if r["mode"] == mode]
        if not mode_results:
            continue
        passed = sum(1 for r in mode_results if r["grade"].passed)
        avg_score = sum(r["grade"].score for r in mode_results) / len(mode_results)
        total_cost = sum(r["cost_usd"] for r in mode_results)
        summary.add_row(
            mode,
            f"{passed}/{len(mode_results)}",
            f"{avg_score:.2f}/8",
            f"${total_cost:.5f}",
        )

    console.print(summary)
    console.print(f"Saved under: dist/eval_{run_id} — open with [bold]uv run python viewer.py[/bold]")


if __name__ == "__main__":
    main()
