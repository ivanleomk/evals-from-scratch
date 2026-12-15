#!/usr/bin/env bash
set -euo pipefail

mkdir -p /logs/verifier

python3 - <<'PY'
import json
from html.parser import HTMLParser
from pathlib import Path

index_path = Path("/app/index.html")
if not index_path.exists():
    Path("/logs/verifier/reward.txt").write_text("0\n")
    raise SystemExit("missing /app/index.html")

html = index_path.read_text(encoding="utf-8")
low = html.lower()

class TagCollector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = set()

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag.lower())

parser = TagCollector()
parser.feed(html)

checks = {
    "valid_html": {"html", "head", "body"}.issubset(parser.tags),
    "has_style_and_script": {"style", "script"}.issubset(parser.tags),
    "covers_four_methods": all(k in low for k in ["soft-boiled", "poached", "scrambled", "omelette"]),
}

reward = 1 if all(checks.values()) else 0
Path("/logs/verifier/reward.txt").write_text(f"{reward}\n")
Path("/logs/verifier/scorecard.json").write_text(json.dumps({"reward": reward, "checks": checks}, indent=2))
print(json.dumps({"reward": reward, "checks": checks}, indent=2))

if reward == 0:
    raise SystemExit(1)
PY
