"""Compute Arena Elo / Plackett-Luce ratings from SxS preference votes (votes.jsonl).

Uses the open-source `openskill` package (Plackett-Luce Bayesian rating model)
so every system gets both a skill estimate (Elo / mu) and uncertainty (sigma).

Usage:
    # Compute leaderboard from existing votes.jsonl
    uv run python elo.py

    # Run VLM pairwise votes across rollouts first, then compute Elo
    uv run python elo.py --auto-vote dist/eggs-guide/single_shot_... dist/eggs-guide/agent_...
"""

import argparse
import itertools
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from openskill.models import PlackettLuce
from rich.console import Console
from rich.table import Table

from config import ROOT_DIR

VOTES_PATH = ROOT_DIR / "votes.jsonl"
console = Console()


def load_votes(path: Path = VOTES_PATH, source: str | None = None) -> list[dict]:
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if source:
        return [r for r in rows if r.get("source", "human") == source]
    return rows


def append_vote(left: str, right: str, winner: str, note: str = "", source: str = "human") -> dict:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "left": left,
        "right": right,
        "winner": winner,
        "note": note,
        "source": source,
    }
    with VOTES_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def compute_leaderboard(votes: list[dict]) -> list[dict]:
    model = PlackettLuce()
    ratings: dict[str, object] = {}
    records = defaultdict(lambda: {"wins": 0, "losses": 0, "ties": 0})

    for vote in votes:
        left = vote["left"]
        right = vote["right"]
        winner = vote["winner"]

        if left not in ratings:
            ratings[left] = model.rating(name=left)
        if right not in ratings:
            ratings[right] = model.rating(name=right)

        r_left = ratings[left]
        r_right = ratings[right]

        if winner == "left":
            [[r_left], [r_right]] = model.rate([[r_left], [r_right]], ranks=[1, 2])
            records[left]["wins"] += 1
            records[right]["losses"] += 1
        elif winner == "right":
            [[r_left], [r_right]] = model.rate([[r_left], [r_right]], ranks=[2, 1])
            records[right]["wins"] += 1
            records[left]["losses"] += 1
        else:
            [[r_left], [r_right]] = model.rate([[r_left], [r_right]], ranks=[1, 1])
            records[left]["ties"] += 1
            records[right]["ties"] += 1

        ratings[left] = r_left
        ratings[right] = r_right

    board = []
    for name, r in ratings.items():
        # Map Plackett-Luce mu (default 25.0) onto a familiar ~1200 Elo scale
        elo = round(1200 + 25 * (r.mu - 25.0), 1)
        rec = records[name]
        board.append(
            {
                "name": name,
                "elo": elo,
                "mu": round(r.mu, 2),
                "sigma": round(r.sigma, 2),
                "ordinal": round(r.ordinal(), 2),
                **rec,
            }
        )

    board.sort(key=lambda row: row["elo"], reverse=True)
    return board


def auto_vote_pairs(run_dirs: list[str], swap_check: bool = False) -> None:
    from vlm_judge import judge_pairwise

    def _norm(raw: str) -> str:
        s = raw.strip().strip("/")
        return s[len("dist/") :] if s.startswith("dist/") else s

    for a, b in itertools.combinations(run_dirs, 2):
        a_dir = Path(a) if Path(a).exists() else ROOT_DIR / a
        b_dir = Path(b) if Path(b).exists() else ROOT_DIR / b
        a_id, b_id = _norm(a), _norm(b)

        console.print(f"[cyan]Judging[/cyan] {a_id}  vs  {b_id} ...")
        verdict = judge_pairwise(a_dir, b_dir)
        winner = verdict.winner
        note = verdict.reason

        if swap_check:
            rev = judge_pairwise(b_dir, a_dir)
            rev_mapped = {"left": "right", "right": "left", "tie": "tie"}[rev.winner]
            if rev_mapped != winner:
                winner = "tie"
                note = f"Position-bias disagreement ({verdict.winner} vs swapped {rev.winner}); marked tie."

        append_vote(a_id, b_id, winner, note=note, source="vlm")
        console.print(f"  -> winner=[bold]{winner}[/bold] ({note[:110]})")


def print_leaderboard(board: list[dict], title: str = "Arena Leaderboard (OpenSkill Plackett-Luce)") -> None:
    if not board:
        console.print("No votes found in votes.jsonl yet. Vote in viewer.py or run with --auto-vote.")
        return

    table = Table(title=title)
    table.add_column("#", justify="right")
    table.add_column("Rollout / System")
    table.add_column("Elo", justify="right")
    table.add_column("mu ± sigma", justify="right")
    table.add_column("W-L-T", justify="right")

    for idx, row in enumerate(board, 1):
        table.add_row(
            str(idx),
            row["name"],
            f"{row['elo']:.1f}",
            f"{row['mu']:.2f} ± {row['sigma']:.2f}",
            f"{row['wins']}-{row['losses']}-{row['ties']}",
        )
    console.print(table)


def main() -> None:
    parser = argparse.ArgumentParser(description="Compute Elo ratings from SxS votes")
    parser.add_argument("--source", choices=["human", "vlm"], help="Filter votes by source")
    parser.add_argument("--auto-vote", nargs="+", help="Run pairwise VLM judge across these dist/<path> rollouts")
    parser.add_argument("--swap-check", action="store_true", help="Judge both (A,B) and (B,A) to catch position bias")
    args = parser.parse_args()

    if args.auto_vote:
        auto_vote_pairs(args.auto_vote, swap_check=args.swap_check)

    votes = load_votes(source=args.source)
    board = compute_leaderboard(votes)
    suffix = f" ({args.source} votes, n={len(votes)})" if args.source else f" (all votes, n={len(votes)})"
    print_leaderboard(board, title=f"Arena Leaderboard{suffix}")


if __name__ == "__main__":
    main()
