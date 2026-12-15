#!/usr/bin/env bash
set -euo pipefail

mkdir -p /logs/verifier

python3 - <<'PY'
import json
import re
from html.parser import HTMLParser
from pathlib import Path

SLOP_PHRASES = [
    "delve", "unleash", "elevate your", "revolutionize", "game-changer",
    "seamless experience", "cutting-edge", "synergy", "lorem ipsum",
    "john doe", "jane doe", "your gateway to", "embark on a journey",
]
PURPLE_GRADIENTS = [
    r"linear-gradient\([^)]*(#6366f1|#8b5cf6|#7c3aed|#a855f7|#9333ea|purple|indigo|violet)",
    r"from-(indigo|purple|violet)-\d+.*to-(purple|pink|fuchsia|violet)-\d+",
]
EMOJI_BULLETS = ["🚀", "✨", "🔥", "💡", "🎯", "⚡", "🌟", "🎉", "💪"]
BAD_URLS = ["via.placeholder.com", "source.unsplash.com/random", "placehold.co"]
REQUIRED_KEYWORDS = ["soft-boiled", "poached", "scrambled", "omelette"]


class TagCollector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = set()
        self.text = []
        self._skip = False

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        self.tags.add(t)
        if t in {"script", "style"}:
            self._skip = True

    def handle_endtag(self, tag):
        if tag.lower() in {"script", "style"}:
            self._skip = False

    def handle_data(self, data):
        if not self._skip:
            self.text.append(data)


index_path = Path("/app/index.html")
if not index_path.exists():
    Path("/logs/verifier/reward.txt").write_text("0\n")
    raise SystemExit("missing /app/index.html")

html = index_path.read_text(encoding="utf-8")
parser = TagCollector()
parser.feed(html)
visible = " ".join(parser.text).lower()
low = html.lower()

checks = {
    "semantic_html": {"html", "head", "body", "title", "main"}.issubset(parser.tags),
    "task_content": all(kw in visible for kw in REQUIRED_KEYWORDS),
    "no_slop_copy": not any(p in visible for p in SLOP_PHRASES),
    "no_purple_gradient_slop": not any(re.search(p, low) for p in PURPLE_GRADIENTS),
    "no_emoji_slop": not any(e in html for e in EMOJI_BULLETS),
    "intentional_typography": "font-family" in low and "line-height" in low and "max-width" in low,
    "responsive_layout": (
        ('name="viewport"' in low or "name='viewport'" in low)
        and any(tok in low for tok in ["@media", "clamp(", "auto-fit", "auto-fill"])
    ),
    "real_interactivity": (
        "script" in parser.tags
        and ("addeventlistener" in low or "onclick" in low)
        and not re.search(r"\bTODO\b|placeholder text", html)
        and not any(u in low for u in BAD_URLS)
    ),
}

score = sum(1 for ok in checks.values() if ok)
max_score = len(checks)
reward = 1 if score == max_score else 0

Path("/logs/verifier/reward.txt").write_text(f"{reward}\n")
Path("/logs/verifier/scorecard.json").write_text(
    json.dumps({"score": score, "max_score": max_score, "checks": checks}, indent=2)
)

print(json.dumps({"reward": reward, "score": score, "max_score": max_score, "checks": checks}, indent=2))
if reward == 0:
    raise SystemExit(1)
PY
