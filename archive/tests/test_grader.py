from config import get_task
from grader import extract_html_from_text, grade_html


GOOD_EGGS_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Cooking Eggs — Field Guide</title>
  <style>
    body {
      font-family: Georgia, serif;
      line-height: 1.6;
      max-width: 720px;
      margin: 0 auto;
      padding: 2rem 1rem;
      background: #faf8f4;
      color: #1c1917;
    }
    @media (max-width: 600px) {
      body { padding: 1rem; }
    }
  </style>
</head>
<body>
  <main>
    <h1>Cooking Eggs</h1>
    <p>Soft-boiled, poached, scrambled, and French omelette reference.</p>
    <button id="start">Start 6:00 Timer</button>
    <span id="clock">06:00</span>
  </main>
  <script>
    document.getElementById("start").addEventListener("click", () => {
      document.getElementById("clock").textContent = "05:59";
    });
  </script>
</body>
</html>"""

SLOP_HTML = """<!DOCTYPE html>
<html>
<head><title>Eggs</title>
<style>
  .hero { background: linear-gradient(135deg, #6366f1, #a855f7); }
</style>
</head>
<body>
  <div class="hero">
    <h1>🚀 Elevate Your Egg Game</h1>
    <p>Delve into a seamless experience for soft-boiled eggs. TODO: add timer.</p>
  </div>
</body>
</html>"""


def test_good_html_passes() -> None:
    task = get_task("eggs-guide")
    result = grade_html(GOOD_EGGS_HTML, task)
    assert result.passed is True
    assert result.score == result.max_score


def test_slop_html_fails_expected_checks() -> None:
    task = get_task("eggs-guide")
    result = grade_html(SLOP_HTML, task)
    assert result.passed is False
    failed = {c.name for c in result.checks if not c.passed}
    assert "no_slop_copy" in failed
    assert "no_purple_gradient_slop" in failed
    assert "no_emoji_slop" in failed
    assert "real_interactivity" in failed


def test_extract_html_from_fenced_block() -> None:
    raw = f"Here you go:\n```html\n{GOOD_EGGS_HTML}\n```"
    assert extract_html_from_text(raw).startswith("<!DOCTYPE html>")
