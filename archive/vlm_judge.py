"""VLM-as-a-Judge for rendered website screenshots.

Renders any dist/<path> rollout in headless Chromium and grades it with Gemini
vision on a strict anti-slop visual craft rubric (penalizing both purple SaaS
slop AND generic beige serif-card editorial slop).

Supports:
  - Single/batch scoring:  uv run python vlm_judge.py --runs dist/eggs-guide/... dist/eggs-guide/...
  - Pairwise SxS judging:  uv run python vlm_judge.py --left dist/... --right dist/...
"""

import argparse
import base64
import json
import os
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel
from rich.console import Console
from rich.table import Table

from browser_tool import RolloutBrowser
from config import ROOT_DIR, get_gemini_client

JUDGE_MODEL = os.getenv("JUDGE_MODEL", "gemini-3.8-flash")
console = Console()


class VisualScore(BaseModel):
    visual_craft: int
    layout_hierarchy: int
    interactivity_polish: int
    anti_slop_originality: int
    total_score: int
    critique: str
    top_fixes: list[str]


class PairwiseVerdict(BaseModel):
    winner: Literal["left", "right", "tie"]
    reason: str
    left_weaknesses: list[str]
    right_weaknesses: list[str]


RUBRIC_PROMPT = """You are a demanding Staff Design Engineer judging a rendered website screenshot.
Be brutally honest. Do NOT inflate scores — a generic template deserves 4-5/10, not 8/10.

Penalize BOTH kinds of AI slop heavily:
1. Purple/indigo SaaS hero slop (generic gradients, rounded pill badges, emoji bullets, buzzwords).
2. Beige/ivory "CULINARY FIELD MANUAL · VOL. I" serif-card slop (washed-out cream background, plain Georgia text, thin hairline boxes, zero custom visuals/diagrams, sterile boring look).

Reward genuine craft:
- Distinctive, memorable art direction and color palette (high contrast, intentional mood)
- Bespoke inline SVG illustrations, diagrams, or visual indicators (e.g. egg cross-sections, heat gauges, tactile timer dial)
- Crisp above-the-fold composition with zero text clipping, awkward orphan wraps, or crowded navbars
- Tactile, inviting interactive controls that look designed by a real studio

Score each dimension 1-10 and return ONLY valid JSON matching this schema:
{
  "visual_craft": <1-10>,
  "layout_hierarchy": <1-10>,
  "interactivity_polish": <1-10>,
  "anti_slop_originality": <1-10>,
  "total_score": <sum 4-40>,
  "critique": "<2-3 blunt sentences on what works and what looks generic or broken>",
  "top_fixes": ["<concrete fix 1>", "<concrete fix 2>", "<concrete fix 3>"]
}"""

PAIRWISE_PROMPT = """You are a demanding Staff Design Engineer doing a Side-by-Side (SxS) preference vote.
Image 1 is LEFT. Image 2 is RIGHT.

Pick which website looks more bespoke, visually compelling, and well-crafted (penalizing both purple SaaS slop and bland beige serif-template slop).

Return ONLY valid JSON matching this schema:
{
  "winner": "left" | "right" | "tie",
  "reason": "<2 concise sentences explaining why>",
  "left_weaknesses": ["<weakness>"],
  "right_weaknesses": ["<weakness>"]
}"""


def _parse_json(raw: str) -> dict:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
    return json.loads(cleaned)


def _capture_desktop_b64(run_dir: Path) -> str:
    shot_path = run_dir / "judge_desktop.png"
    with RolloutBrowser(run_dir) as browser:
        browser.capture_screenshot(shot_path, viewport="desktop")
    return base64.b64encode(shot_path.read_bytes()).decode("ascii")


def judge_run(run_dir: Path, model: str = JUDGE_MODEL) -> VisualScore:
    b64 = _capture_desktop_b64(run_dir)
    client = get_gemini_client()
    res = client.interactions.create(
        model=model,
        input=[
            {"type": "text", "text": RUBRIC_PROMPT},
            {"type": "image", "data": b64, "mime_type": "image/png"},
        ],
    )
    data = _parse_json(res.output_text or "{}")
    data["total_score"] = (
        int(data["visual_craft"])
        + int(data["layout_hierarchy"])
        + int(data["interactivity_polish"])
        + int(data["anti_slop_originality"])
    )
    return VisualScore.model_validate(data)


def judge_pairwise(left_dir: Path, right_dir: Path, model: str = JUDGE_MODEL) -> PairwiseVerdict:
    left_b64 = _capture_desktop_b64(left_dir)
    right_b64 = _capture_desktop_b64(right_dir)
    client = get_gemini_client()
    res = client.interactions.create(
        model=model,
        input=[
            {"type": "text", "text": PAIRWISE_PROMPT},
            {"type": "image", "data": left_b64, "mime_type": "image/png"},
            {"type": "image", "data": right_b64, "mime_type": "image/png"},
        ],
    )
    return PairwiseVerdict.model_validate(_parse_json(res.output_text or "{}"))


def _resolve_dir(raw: str) -> Path:
    p = Path(raw)
    if p.exists():
        return p
    return ROOT_DIR / raw


def main() -> None:
    parser = argparse.ArgumentParser(description="VLM-as-a-Judge for rendered dist/<path> rollouts")
    parser.add_argument("--runs", nargs="*", help="One or more dist/<path> rollout folders to score")
    parser.add_argument("--left", help="Left dist/<path> for pairwise SxS")
    parser.add_argument("--right", help="Right dist/<path> for pairwise SxS")
    parser.add_argument("--model", default=JUDGE_MODEL)
    args = parser.parse_args()

    if args.left and args.right:
        verdict = judge_pairwise(_resolve_dir(args.left), _resolve_dir(args.right), model=args.model)
        console.print_json(verdict.model_dump_json(indent=2))
        return

    if not args.runs:
        raise SystemExit("Pass --runs <dir...> or --left <dir> --right <dir>")

    table = Table(title=f"VLM Judge Scores ({args.model})")
    table.add_column("Rollout")
    table.add_column("Craft")
    table.add_column("Layout")
    table.add_column("UI")
    table.add_column("Orig")
    table.add_column("Total")
    table.add_column("Critique")

    for r in args.runs:
        r_dir = _resolve_dir(r)
        score = judge_run(r_dir, model=args.model)
        table.add_row(
            r_dir.name,
            str(score.visual_craft),
            str(score.layout_hierarchy),
            str(score.interactivity_polish),
            str(score.anti_slop_originality),
            f"{score.total_score}/40",
            score.critique,
        )
    console.print(table)


if __name__ == "__main__":
    main()
