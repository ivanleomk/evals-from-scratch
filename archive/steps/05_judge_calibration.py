"""Step 05: Calibrating & Fine-Tuning a VLM Autorater Critic (Pointwise vs Pairwise).

Takes your human SxS preference votes (votes.jsonl) + raw HTML + rendered
screenshots and does two things:
1. Measures Human vs VLM Pairwise Judge agreement (calibration check).
2. Exports fine-tuning ready JSONL datasets (`dist/judge_sft_pairwise.jsonl`
   and `dist/judge_sft_pointwise.jsonl`) so you can SFT/LoRA a small, fast
   VLM critic aligned to your own taste (e.g. voice-dictated pointwise critiques
   or SxS pairwise votes).
"""

import argparse
import json
import sys
from pathlib import Path

from rich.console import Console
from rich.table import Table

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import ROOT_DIR
from elo import load_votes

console = Console()
DIST_DIR = ROOT_DIR / "dist"


def _resolve_run_dir(run_id: str) -> Path:
    cleaned = run_id.strip().strip("/")
    if cleaned.startswith("dist/"):
        cleaned = cleaned[len("dist/") :]
    return DIST_DIR / cleaned


def export_pairwise_sft(votes: list[dict], out_path: Path) -> int:
    """Export human SxS preference votes into pairwise VLM judge SFT examples."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with out_path.open("w", encoding="utf-8") as f:
        for v in votes:
            left_dir = _resolve_run_dir(v["left"])
            right_dir = _resolve_run_dir(v["right"])
            left_html = left_dir / "index.html"
            right_html = right_dir / "index.html"
            if not left_html.exists() or not right_html.exists():
                continue

            record = {
                "task_type": "pairwise_sxs_judge",
                "left_id": v["left"],
                "right_id": v["right"],
                "left_screenshot": str(left_dir / "judge_desktop.png"),
                "right_screenshot": str(right_dir / "judge_desktop.png"),
                "left_html_bytes": len(left_html.read_text(encoding="utf-8")),
                "right_html_bytes": len(right_html.read_text(encoding="utf-8")),
                "target": {
                    "winner": v["winner"],
                    "reason": v.get("note") or f"Human preference: {v['winner']}",
                },
                "source": v.get("source", "human"),
            }
            f.write(json.dumps(record) + "\n")
            count += 1
    return count


def export_pointwise_sft(run_dirs: list[Path], out_path: Path) -> int:
    """Export pointwise (screenshot + raw code + critique) records for critic SFT.

    In practice, pointwise labels are fastest to collect via voice dictation
    while browsing viewer.py (rich critique per site), whereas pairwise labels
    come directly from SxS preference clicks.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with out_path.open("w", encoding="utf-8") as f:
        for run_dir in run_dirs:
            traj_path = run_dir / "trajectory.json"
            html_path = run_dir / "index.html"
            if not traj_path.exists() or not html_path.exists():
                continue
            traj = json.loads(traj_path.read_text(encoding="utf-8"))
            record = {
                "task_type": "pointwise_critic",
                "run_id": traj.get("id", run_dir.name),
                "mode": traj.get("mode"),
                "prompt_name": traj.get("prompt_name"),
                "skill_name": traj.get("skill_name"),
                "screenshot": str(run_dir / "judge_desktop.png"),
                "code_snippet": html_path.read_text(encoding="utf-8")[:4000],
                "deterministic_grade": traj.get("grade"),
                "human_critique": "",  # Fill via voice dictation or review UI before SFT
            }
            f.write(json.dumps(record) + "\n")
            count += 1
    return count


def check_agreement(human_votes: list[dict], vlm_votes: list[dict]) -> None:
    vlm_by_pair = {(v["left"], v["right"]): v["winner"] for v in vlm_votes}
    matched = 0
    agreed = 0

    table = Table(title="Human vs VLM Pairwise Judge Agreement")
    table.add_column("Left")
    table.add_column("Right")
    table.add_column("Human")
    table.add_column("VLM")
    table.add_column("Match")

    for hv in human_votes:
        key = (hv["left"], hv["right"])
        if key not in vlm_by_pair:
            continue
        matched += 1
        ok = hv["winner"] == vlm_by_pair[key]
        if ok:
            agreed += 1
        table.add_row(
            hv["left"],
            hv["right"],
            hv["winner"],
            vlm_by_pair[key],
            "[green]YES[/green]" if ok else "[red]NO[/red]",
        )

    if matched == 0:
        console.print("[dim]No overlapping (human, vlm) pairs yet to compute agreement.[/dim]")
        return

    console.print(table)
    console.print(f"Agreement: [bold]{agreed}/{matched} ({100.0 * agreed / matched:.1f}%)[/bold]")


def main() -> None:
    parser = argparse.ArgumentParser(description="Step 05: Judge calibration & SFT dataset export")
    parser.add_argument("--out-dir", type=Path, default=DIST_DIR / "judge_datasets")
    args = parser.parse_args()

    all_votes = load_votes()
    human_votes = [v for v in all_votes if v.get("source", "human") == "human"]
    vlm_votes = [v for v in all_votes if v.get("source") == "vlm"]

    check_agreement(human_votes, vlm_votes)

    pw_path = args.out_dir / "judge_sft_pairwise.jsonl"
    pw_count = export_pairwise_sft(all_votes, pw_path)

    run_dirs = sorted({p.parent for p in DIST_DIR.rglob("trajectory.json")})
    pt_path = args.out_dir / "judge_sft_pointwise.jsonl"
    pt_count = export_pointwise_sft(run_dirs, pt_path)

    console.print(f"[green]Exported {pw_count} pairwise records[/green] -> {pw_path}")
    console.print(f"[green]Exported {pt_count} pointwise records[/green] -> {pt_path}")


if __name__ == "__main__":
    main()
