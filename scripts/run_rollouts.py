"""Run rollouts over prompts.json and save index.html + ATIF trajectory.json under rollouts/<model_config>/<prompt>/.

Usage:
    uv run python scripts/run_rollouts.py --mode single_shot
    uv run python scripts/run_rollouts.py --mode agent --model gemini-4-hydrogen --system-prompt baseline --config-name baseline_hydrogen
    uv run python scripts/run_rollouts.py --mode agent --model gemini-4-hydrogen --system-prompt notion --with-browser --config-name notion_hydrogen
"""

import argparse
import base64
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
PROMPTS_DIR = ROOT / "prompts"
SKILLS_DIR = ROOT / "skills"
DEFAULT_PROMPTS_PATH = ROOT / "prompts.json"
DEFAULT_MODEL = "gemini-3.5-flash-lite"

VIEWPORTS = {
    "desktop": {"width": 1280, "height": 800},
    "mobile": {"width": 390, "height": 844},
}

TOOLS = [
    {
        "type": "function",
        "name": "read_file",
        "description": "Read a text file or image (.png, .jpg, .webp, .gif) relative to the workspace.",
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

BROWSER_TOOLS = [
    {
        "type": "function",
        "name": "browser_open",
        "description": "Open a URL (https://...) or local workspace file (e.g. index.html) in the persistent Chrome tab and return DOM metrics + a live PNG screenshot.",
        "parameters": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "URL (https://...) or relative workspace path (e.g. index.html)"},
                "viewport": {
                    "type": "string",
                    "enum": ["desktop", "mobile"],
                    "description": "desktop (1280x800) or mobile (390x844)",
                },
            },
            "required": ["url"],
        },
    },
    {
        "type": "function",
        "name": "browser_click",
        "description": "Click an element by CSS/Playwright selector in the open Chrome tab and return updated metrics + screenshot.",
        "parameters": {
            "type": "object",
            "properties": {"selector": {"type": "string"}},
            "required": ["selector"],
        },
    },
    {
        "type": "function",
        "name": "browser_drag",
        "description": "Drag an element (such as a slider or handle) by (dx, dy) pixels in the open Chrome tab and return updated metrics + screenshot.",
        "parameters": {
            "type": "object",
            "properties": {
                "selector": {"type": "string"},
                "dx": {"type": "number"},
                "dy": {"type": "number"},
            },
            "required": ["selector", "dx", "dy"],
        },
    },
]

console = Console()


def load_system_prompt(name_or_path: str | None) -> tuple[str, str]:
    if not name_or_path:
        target = PROMPTS_DIR / "baseline.txt"
    else:
        candidate = Path(name_or_path)
        if candidate.exists():
            target = candidate
        elif (PROMPTS_DIR / f"{name_or_path}.txt").exists():
            target = PROMPTS_DIR / f"{name_or_path}.txt"
        else:
            raise FileNotFoundError(f"System prompt not found: {name_or_path}")
    return target.stem, target.read_text(encoding="utf-8").strip()


def load_skill(name_or_path: str) -> tuple[str, str]:
    candidate = Path(name_or_path)
    if candidate.is_file():
        target = candidate
        name = candidate.parent.name if candidate.name == "SKILL.md" else candidate.stem
    elif (SKILLS_DIR / name_or_path / "SKILL.md").exists():
        target = SKILLS_DIR / name_or_path / "SKILL.md"
        name = name_or_path
    else:
        raise FileNotFoundError(f"Skill not found: {name_or_path}")
    text = target.read_text(encoding="utf-8").strip()
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            text = parts[2].strip()
    return name, f"\n\n## Active Skill: {name}\n{text}"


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


IMAGE_MIME_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}


def execute_local_tool(workspace: Path, name: str, args: dict[str, Any]) -> tuple[str, str | None, str | None]:
    if name == "read_file":
        target = _safe_path(workspace, args["path"])
        if not target.exists():
            return f"Error: not found: {args['path']}", None, None
        mime = IMAGE_MIME_TYPES.get(target.suffix.lower())
        if mime:
            raw = target.read_bytes()
            return f"Read image {args['path']} ({len(raw):,} bytes, {mime})", base64.b64encode(raw).decode("ascii"), mime
        return target.read_text(encoding="utf-8"), None, None

    if name == "write_file":
        target = _safe_path(workspace, args["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(args["content"], encoding="utf-8")
        return f"Wrote {len(args['content']):,} bytes to {args['path']}", None, None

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
        return f"exit={proc.returncode}\n{output[:4000]}", None, None

    return f"Error: unknown tool {name}", None, None


class BrowserSession:
    """Persistent headless Chrome session scoped to a single agent rollout."""

    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace
        self.console_errors: list[str] = []
        self.page_errors: list[str] = []
        self.shot_count = 0
        self._pw: Any = None
        self._browser: Any = None
        self.page: Any = None

    def __enter__(self) -> "BrowserSession":
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.launch(channel="chrome")
        except Exception:
            self._browser = self._pw.chromium.launch()
        self.page = self._browser.new_page(viewport=VIEWPORTS["desktop"])
        self.page.on("console", lambda m: self.console_errors.append(m.text) if m.type == "error" else None)
        self.page.on("pageerror", lambda e: self.page_errors.append(str(e)))
        return self

    def __exit__(self, *_: Any) -> None:
        if self._browser:
            self._browser.close()
        if self._pw:
            self._pw.stop()

    def _snapshot(self, label: str) -> tuple[str, str]:
        self.shot_count += 1
        metrics = self.page.evaluate("""() => ({
            title: document.title,
            viewport_width: window.innerWidth,
            scroll_width: document.documentElement.scrollWidth,
            horizontal_overflow_px: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
            interactive_elements: document.querySelectorAll('button, input, select, textarea, a').length,
        })""")
        shot_path = self.workspace / f"screenshot_{self.shot_count:02d}_{label}.png"
        png_bytes = self.page.screenshot(path=str(shot_path), full_page=False)
        metrics["console_errors"] = list(self.console_errors)
        metrics["page_errors"] = list(self.page_errors)
        metrics["screenshot"] = shot_path.name
        return json.dumps(metrics, indent=2), base64.b64encode(png_bytes).decode("ascii")

    def open(self, url: str = "index.html", viewport: str = "desktop") -> tuple[str, str | None]:
        if url.startswith(("http://", "https://", "file://")):
            target_url = url
        else:
            target = _safe_path(self.workspace, url)
            if not target.exists():
                return f"Error: file does not exist: {url}", None
            target_url = target.as_uri()
        self.console_errors.clear()
        self.page_errors.clear()
        self.page.set_viewport_size(VIEWPORTS.get(viewport, VIEWPORTS["desktop"]))
        self.page.goto(target_url, wait_until="networkidle")
        self.page.wait_for_timeout(300)
        return self._snapshot(viewport)

    def click(self, selector: str) -> tuple[str, str | None]:
        self.page.locator(selector).first.click(timeout=5000)
        self.page.wait_for_timeout(300)
        return self._snapshot("click")

    def drag(self, selector: str, dx: float = 80, dy: float = 0) -> tuple[str, str | None]:
        box = self.page.locator(selector).first.bounding_box(timeout=5000)
        if not box:
            return f"Error: element not visible for selector: {selector}", None
        cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        self.page.mouse.move(cx, cy)
        self.page.mouse.down()
        self.page.mouse.move(cx + dx, cy + dy, steps=8)
        self.page.mouse.up()
        self.page.wait_for_timeout(300)
        return self._snapshot("drag")


def run_single_shot(
    client: genai.Client,
    task: dict[str, Any],
    out_dir: Path,
    model: str,
    system_prompt: str,
    agent_name: str,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    prompt = (
        f"{task['prompt']}\n\n"
        "Return a single complete, self-contained HTML document (with inline CSS and JS) inside a ```html code block."
    )

    t0 = time.perf_counter()
    res = client.interactions.create(
        model=model,
        system_instruction=system_prompt,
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
        "agent": {"name": agent_name, "model_name": model},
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
    system_prompt: str,
    agent_name: str,
    with_browser: bool = False,
    max_turns: int | None = None,
) -> dict[str, Any]:
    if workspace.exists():
        shutil.rmtree(workspace)
    workspace.mkdir(parents=True, exist_ok=True)

    active_tools = TOOLS + (BROWSER_TOOLS if with_browser else [])
    full_system = system_prompt
    if with_browser:
        full_system += """

The workspace starts empty — write `index.html` directly with `write_file`, then verify it using `browser_open` (desktop & mobile), `browser_click`, and `browser_drag` (do not probe the shell for browsers or runtimes). Fix any bugs, overflow, or visual issues before finishing.
"""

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

    browser_cm = BrowserSession(workspace) if with_browser else None
    browser = browser_cm.__enter__() if browser_cm else None
    try:
        while True:
            turns += 1
            res = client.interactions.create(
                model=model,
                system_instruction=full_system if previous_id is None else None,
                input=next_input,
                previous_interaction_id=previous_id,
                tools=active_tools,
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
                preview = {k: (f"<{len(v):,} chars>" if k == "content" and isinstance(v, str) else v) for k, v in args.items()}
                console.print(f"  [dim]turn {turns}: {call.name}({preview})[/dim]")
                b64_img = None
                img_mime: str | None = "image/png"
                try:
                    if call.name == "browser_open" and browser:
                        output, b64_img = browser.open(args.get("url", "index.html"), args.get("viewport", "desktop"))
                    elif call.name == "browser_click" and browser:
                        output, b64_img = browser.click(args["selector"])
                    elif call.name == "browser_drag" and browser:
                        output, b64_img = browser.drag(args["selector"], args.get("dx", 80), args.get("dy", 0))
                    else:
                        output, b64_img, img_mime = execute_local_tool(workspace, call.name, args)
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
                        "content": output[:1000],
                    }
                )
                payload: Any = (
                    [{"type": "text", "text": output}, {"type": "image", "data": b64_img, "mime_type": img_mime or "image/png"}]
                    if b64_img
                    else output
                )
                tool_results.append(
                    {
                        "type": "function_result",
                        "call_id": call.id,
                        "name": call.name,
                        "result": payload,
                    }
                )

            step["tool_calls"] = atif_calls
            step["observation"] = {"results": atif_results}
            steps.append(step)

            if max_turns is not None and turns >= max_turns:
                break
            next_input = tool_results
    finally:
        if browser_cm:
            browser_cm.__exit__(None, None, None)

    elapsed_s = round(time.perf_counter() - t0, 2)
    trajectory = {
        "schema_version": "ATIF-v1.0",
        "session_id": f"{task['id']}-{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}",
        "agent": {"name": agent_name, "model_name": model},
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
        "mode": "agent_browser" if with_browser else "agent",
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
    parser.add_argument(
        "--system-prompt",
        default="baseline",
        help="Prompt name in prompts/ (e.g. baseline, notion) or path to a prompt file",
    )
    parser.add_argument("--skill", help="Optional skill name in skills/ (e.g. web-accessibility) or path to SKILL.md")
    parser.add_argument("--with-browser", action="store_true", help="Enable headless Chrome browser tools (agent mode)")
    parser.add_argument("--max-turns", type=int, default=None, help="Optional max turns cap for agent mode")
    parser.add_argument("--ids", nargs="*", help="Optional subset of prompt IDs to run")
    parser.add_argument("--config-name", help="Folder name under rollouts/ (default: <mode>_<prompt>_<model>)")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    client = genai.Client()

    prompt_name, system_prompt = load_system_prompt(args.system_prompt)
    skill_tag = ""
    if args.skill:
        skill_name, skill_block = load_skill(args.skill)
        system_prompt += skill_block
        skill_tag = f"_{skill_name}"

    tasks = json.loads(args.prompts.read_text(encoding="utf-8"))
    if args.ids:
        wanted = set(args.ids)
        tasks = [t for t in tasks if t["id"] in wanted]
        if not tasks:
            raise SystemExit(f"No prompts matched --ids {args.ids}")

    mode_tag = f"{args.mode}_browser" if (args.mode == "agent" and args.with_browser) else args.mode
    config_name = args.config_name or f"{mode_tag}_{prompt_name}{skill_tag}_{args.model}"
    run_root = ROOT / "rollouts" / config_name
    run_root.mkdir(parents=True, exist_ok=True)

    results = []
    for task in tasks:
        console.print(f"[bold]Running {mode_tag}[/bold] ({prompt_name} · {args.model}) on [cyan]{task['id']}[/cyan]...")
        task_dir = run_root / task["id"]
        if args.mode == "single_shot":
            record = run_single_shot(client, task, task_dir, model=args.model, system_prompt=system_prompt, agent_name=config_name)
        else:
            record = run_agent(
                client,
                task,
                task_dir,
                model=args.model,
                system_prompt=system_prompt,
                agent_name=config_name,
                with_browser=args.with_browser,
                max_turns=args.max_turns,
            )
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
