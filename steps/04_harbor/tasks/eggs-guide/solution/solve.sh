#!/usr/bin/env bash
set -euo pipefail

cat <<'HTML' > /app/index.html
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Four Ways with an Egg</title>
  <style>
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      line-height: 1.6;
      max-width: 780px;
      margin: 0 auto;
      padding: 2rem 1.25rem;
      color: #171412;
      background: #ffffff;
    }
    @media (max-width: 640px) {
      body { padding: 1.25rem; }
    }
  </style>
</head>
<body>
  <main>
    <h1>Four Ways with an Egg</h1>
    <p>Soft-boiled (6:30 at 100C), poached (3:00 at 85C), scrambled (4:00 at 75C), and French omelette (2:15 at 135C).</p>
    <button id="start" type="button">Start 06:30 Timer</button>
    <span id="clock">06:30</span>
  </main>
  <script>
    let seconds = 390;
    document.getElementById("start").addEventListener("click", () => {
      seconds = Math.max(0, seconds - 1);
      const m = String(Math.floor(seconds / 60)).padStart(2, "0");
      const s = String(seconds % 60).padStart(2, "0");
      document.getElementById("clock").textContent = `${m}:${s}`;
    });
  </script>
</body>
</html>
HTML
