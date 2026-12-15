import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from pydantic import BaseModel

SLOP_PHRASES = [
    "delve",
    "unleash",
    "elevate your",
    "revolutionize",
    "game-changer",
    "seamless experience",
    "cutting-edge",
    "synergy",
    "lorem ipsum",
    "john doe",
    "jane doe",
    "your gateway to",
    "embark on a journey",
]

PURPLE_GRADIENT_PATTERNS = [
    r"linear-gradient\([^)]*(#6366f1|#8b5cf6|#7c3aed|#a855f7|#9333ea|purple|indigo|violet)",
    r"from-(indigo|purple|violet)-\d+.*to-(purple|pink|fuchsia|violet)-\d+",
]

EMOJI_BULLETS = ["🚀", "✨", "🔥", "💡", "🎯", "⚡", "🌟", "🎉", "💪"]

BROKEN_PLACEHOLDER_URLS = [
    "via.placeholder.com",
    "source.unsplash.com/random",
    "placehold.co",
]


class CheckResult(BaseModel):
    name: str
    passed: bool
    detail: str


class GradeResult(BaseModel):
    passed: bool
    score: int
    max_score: int
    checks: list[CheckResult]


class _TagCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: set[str] = set()
        self.text_chunks: list[str] = []
        self._in_ignored = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        self.tags.add(tag_lower)
        if tag_lower in {"script", "style"}:
            self._in_ignored = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style"}:
            self._in_ignored = False

    def handle_data(self, data: str) -> None:
        if not self._in_ignored:
            self.text_chunks.append(data)


def extract_html_from_text(raw: str) -> str:
    fenced = re.search(r"```html\s*(.*?)```", raw, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        return fenced.group(1).strip()

    generic = re.search(r"```\s*(<!DOCTYPE html.*?)```", raw, flags=re.DOTALL | re.IGNORECASE)
    if generic:
        return generic.group(1).strip()

    doc_match = re.search(r"(<!DOCTYPE html.*</html>)", raw, flags=re.DOTALL | re.IGNORECASE)
    if doc_match:
        return doc_match.group(1).strip()

    return raw.strip()


def grade_html(html: str, task: dict[str, Any]) -> GradeResult:
    if not html or not html.strip():
        return GradeResult(
            passed=False,
            score=0,
            max_score=8,
            checks=[CheckResult(name="file_exists", passed=False, detail="Empty or missing HTML")],
        )

    parser = _TagCollector()
    parser.feed(html)
    visible_text = " ".join(parser.text_chunks).lower()
    html_lower = html.lower()

    checks: list[CheckResult] = []

    # 1. Valid semantic HTML structure
    required_tags = {"html", "head", "body", "title", "main"}
    missing_tags = sorted(required_tags - parser.tags)
    checks.append(
        CheckResult(
            name="semantic_html",
            passed=len(missing_tags) == 0,
            detail="OK" if not missing_tags else f"Missing tags: {', '.join(missing_tags)}",
        )
    )

    # 2. Task-specific required content
    required_keywords = [kw.lower() for kw in task.get("required_keywords", [])]
    missing_kw = [kw for kw in required_keywords if kw not in visible_text]
    checks.append(
        CheckResult(
            name="task_content",
            passed=len(missing_kw) == 0,
            detail="OK" if not missing_kw else f"Missing keywords: {', '.join(missing_kw)}",
        )
    )

    # 3. No AI slop copy
    found_slop = [phrase for phrase in SLOP_PHRASES if phrase in visible_text]
    checks.append(
        CheckResult(
            name="no_slop_copy",
            passed=len(found_slop) == 0,
            detail="OK" if not found_slop else f"Found slop phrases: {', '.join(found_slop)}",
        )
    )

    # 4. No default purple/indigo gradient slop
    purple_hits = [p for p in PURPLE_GRADIENT_PATTERNS if re.search(p, html_lower)]
    checks.append(
        CheckResult(
            name="no_purple_gradient_slop",
            passed=len(purple_hits) == 0,
            detail="OK" if not purple_hits else "Detected cliché purple/indigo gradient",
        )
    )

    # 5. No emoji bullet slop
    emoji_hits = [e for e in EMOJI_BULLETS if e in html]
    checks.append(
        CheckResult(
            name="no_emoji_slop",
            passed=len(emoji_hits) == 0,
            detail="OK" if not emoji_hits else f"Found cliché emojis: {' '.join(emoji_hits)}",
        )
    )

    # 6. Intentional typography & readable measure
    has_font = "font-family" in html_lower
    has_measure = "max-width" in html_lower and "line-height" in html_lower
    checks.append(
        CheckResult(
            name="intentional_typography",
            passed=has_font and has_measure,
            detail="OK" if (has_font and has_measure) else "Expected explicit font-family, line-height, and max-width",
        )
    )

    # 7. Responsive layout
    has_viewport = 'name="viewport"' in html_lower or "name='viewport'" in html_lower
    has_responsive_css = any(token in html_lower for token in ["@media", "clamp(", "auto-fit", "auto-fill"])
    checks.append(
        CheckResult(
            name="responsive_layout",
            passed=has_viewport and has_responsive_css,
            detail="OK" if (has_viewport and has_responsive_css) else "Missing viewport meta or responsive CSS",
        )
    )

    # 8. Working inline interactivity & no fake placeholder URLs / TODOs
    needs_js = task.get("requires_interactivity", False)
    has_script = "script" in parser.tags and ("addeventlistener" in html_lower or "onclick" in html_lower)
    has_todo = bool(re.search(r"\bTODO\b|placeholder text", html))
    bad_urls = [u for u in BROKEN_PLACEHOLDER_URLS if u in html_lower]
    interactivity_ok = (not needs_js or has_script) and not has_todo and not bad_urls
    detail_parts = []
    if needs_js and not has_script:
        detail_parts.append("missing interactive <script> event listeners")
    if has_todo:
        detail_parts.append("contains TODO/placeholder text")
    if bad_urls:
        detail_parts.append(f"contains fake placeholder URLs: {', '.join(bad_urls)}")
    checks.append(
        CheckResult(
            name="real_interactivity",
            passed=interactivity_ok,
            detail="OK" if interactivity_ok else "; ".join(detail_parts),
        )
    )

    score = sum(1 for c in checks if c.passed)
    max_score = len(checks)
    return GradeResult(
        passed=score == max_score,
        score=score,
        max_score=max_score,
        checks=checks,
    )


def grade_workspace(workspace: Path, task: dict[str, Any]) -> GradeResult:
    index_path = workspace / "index.html"
    if not index_path.exists():
        return GradeResult(
            passed=False,
            score=0,
            max_score=8,
            checks=[CheckResult(name="file_exists", passed=False, detail="index.html not found")],
        )
    return grade_html(index_path.read_text(encoding="utf-8"), task)
