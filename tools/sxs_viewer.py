"""Harbor-style light-mode Side-by-Side (SxS) viewer & voting UI for rollouts/.

Automatically groups rollouts by prompt hash (sha256 of steps[0].message in
trajectory.json) so you can compare any two runs across different configs or
UUID-suffixed folders without ever mismatching prompts.

Usage:
    uv run python tools/sxs_viewer.py
    uv run python tools/sxs_viewer.py --port 8788
"""

import argparse
import hashlib
import json
import mimetypes
import re
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
ROLLOUTS_DIR = ROOT / "rollouts"
VOTES_PATH = ROOT / "votes.jsonl"
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")


def _strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def _prompt_hash(prompt: str) -> str:
    return hashlib.sha256(prompt.strip().encode("utf-8")).hexdigest()[:8]


def _extract_prompt(traj: dict[str, Any]) -> str:
    for step in traj.get("steps", []):
        if step.get("source") == "user" and step.get("message"):
            return str(step["message"]).strip()
    return ""


def discover_rollouts() -> dict[str, Any]:
    """Scan rollouts/ for trajectory.json files and group them by prompt hash."""
    if not ROLLOUTS_DIR.exists():
        return {"prompts": [], "groups": {}}

    groups: dict[str, dict[str, Any]] = {}

    for traj_path in sorted(ROLLOUTS_DIR.rglob("trajectory.json")):
        run_dir = traj_path.parent
        rel_id = str(run_dir.relative_to(ROLLOUTS_DIR))
        html_path = run_dir / "index.html"
        try:
            data = json.loads(traj_path.read_text(encoding="utf-8"))
        except Exception:
            continue

        prompt = _extract_prompt(data)
        if not prompt:
            continue
        p_hash = _prompt_hash(prompt)
        fm = data.get("final_metrics") or {}
        ag = data.get("agent") or {}

        run_info = {
            "id": rel_id,
            "config": rel_id.split("/", 1)[0] if "/" in rel_id else rel_id,
            "folder": run_dir.name,
            "has_html": html_path.exists(),
            "steps": fm.get("total_steps", len(data.get("steps", []))),
            "tokens": (fm.get("total_prompt_tokens") or 0) + (fm.get("total_completion_tokens") or 0),
            "elapsed_s": fm.get("elapsed_s", 0),
            "model": ag.get("model_name", "-"),
        }

        if p_hash not in groups:
            # Strip optional _<6-char-uuid> suffix for a clean prompt label
            base_slug = re.sub(r"_[0-9a-f]{6}$", "", run_dir.name)
            snippet = prompt.replace("\n", " ")
            snippet = snippet[:72] + ("..." if len(snippet) > 72 else "")
            groups[p_hash] = {
                "hash": p_hash,
                "label": f"{base_slug} ({p_hash}) — {snippet}",
                "prompt": prompt,
                "runs": [],
            }
        groups[p_hash]["runs"].append(run_info)

    prompts = sorted(
        (
            {"hash": g["hash"], "label": g["label"], "count": len(g["runs"])}
            for g in groups.values()
        ),
        key=lambda x: (-x["count"], x["label"]),
    )
    return {"prompts": prompts, "groups": groups}


def _resolve_run_dir(run_id: str) -> Path | None:
    target = (ROLLOUTS_DIR / run_id).resolve()
    if not target.is_relative_to(ROLLOUTS_DIR.resolve()) or not target.is_dir():
        return None
    return target


def load_trajectory(run_id: str) -> dict[str, Any] | None:
    run_dir = _resolve_run_dir(run_id)
    traj_path = (run_dir / "trajectory.json") if run_dir else None
    if not traj_path or not traj_path.exists():
        return None
    data = json.loads(traj_path.read_text(encoding="utf-8"))
    for step in data.get("steps", []):
        obs = step.get("observation")
        if obs and isinstance(obs.get("results"), list):
            for res in obs["results"]:
                if isinstance(res.get("content"), str):
                    res["content"] = _strip_ansi(res["content"])
    return data


def load_votes() -> list[dict[str, Any]]:
    if not VOTES_PATH.exists():
        return []
    lines = [ln.strip() for ln in VOTES_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return [json.loads(ln) for ln in lines]


def save_vote(payload: dict[str, Any]) -> dict[str, Any]:
    entry = {
        "timestamp": datetime.now(UTC).isoformat(),
        "prompt_hash": payload.get("prompt_hash", ""),
        "left_run": payload.get("left_run", ""),
        "right_run": payload.get("right_run", ""),
        "winner": payload.get("winner", "tie"),
        "blind": bool(payload.get("blind", False)),
        "note": (payload.get("note") or "").strip(),
    }
    with VOTES_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harbor · SxS Comparison</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Google+Sans+Code:wght@300..700&display=swap" rel="stylesheet" />
  <style>
    :root {
      --bg: #ffffff;
      --fg: #09090b;
      --card: #ffffff;
      --sidebar: #fafafa;
      --step-head: #fafafa;
      --muted: #f4f4f5;
      --muted-fg: #71717a;
      --border: #e4e4e7;
      --hover: #f4f4f5;
      --primary: #18181b;
      --primary-fg: #fafafa;
      --code-bg: #fafafa;
      --font: "Google Sans Code", ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    }
    * { box-sizing: border-box; border-radius: 0 !important; }
    html, body {
      margin: 0;
      padding: 0;
      height: 100%;
      background: var(--bg);
      color: var(--fg);
      font-family: var(--font);
      font-size: 13px;
      line-height: 1.5;
      -webkit-font-smoothing: antialiased;
    }
    body {
      display: grid;
      grid-template-rows: 48px 54px 1fr 56px;
      overflow: hidden;
    }
    nav {
      border-bottom: 1px solid var(--border);
      background: var(--bg);
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 16px;
      gap: 12px;
    }
    .nav-left {
      display: flex;
      align-items: center;
      gap: 10px;
      min-width: 0;
    }
    .brand {
      font-weight: 700;
      font-size: 13px;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      white-space: nowrap;
    }
    .sep { color: var(--muted-fg); }
    .crumb {
      color: var(--muted-fg);
      font-size: 12px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .nav-right {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-shrink: 0;
    }
    .controls {
      border-bottom: 1px solid var(--border);
      background: var(--sidebar);
      padding: 0 16px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
    }
    .ctrl-group {
      display: flex;
      align-items: center;
      gap: 8px;
      min-width: 0;
    }
    label.micro {
      font-size: 10px;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--muted-fg);
      flex-shrink: 0;
    }
    select, input[type="text"] {
      font-family: var(--font);
      font-size: 12px;
      background: var(--bg);
      color: var(--fg);
      border: 1px solid var(--border);
      padding: 5px 8px;
      outline: none;
      max-width: 420px;
    }
    select:focus, input[type="text"]:focus { border-color: var(--primary); }
    button.btn {
      font-family: var(--font);
      font-size: 11px;
      background: var(--bg);
      color: var(--fg);
      border: 1px solid var(--border);
      padding: 6px 12px;
      cursor: pointer;
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }
    button.btn:hover { background: var(--hover); }
    button.btn.active, button.btn.primary {
      background: var(--primary);
      color: var(--primary-fg);
      border-color: var(--primary);
    }
    .split {
      display: grid;
      grid-template-columns: 1fr 1fr;
      overflow: hidden;
      height: 100%;
    }
    .pane {
      display: flex;
      flex-direction: column;
      overflow: hidden;
      border-right: 1px solid var(--border);
    }
    .pane:last-child { border-right: 0; }
    .pane-head {
      padding: 8px 14px;
      border-bottom: 1px solid var(--border);
      background: var(--step-head);
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 11px;
      gap: 12px;
    }
    .pane-title { font-weight: 600; color: var(--fg); }
    .pane-meta { color: var(--muted-fg); }
    .pane-body {
      flex: 1;
      overflow: auto;
      background: var(--bg);
    }
    iframe.preview {
      width: 100%;
      height: 100%;
      border: 0;
      display: block;
      background: #fff;
    }
    .traj-wrap {
      padding: 14px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .step-card {
      border: 1px solid var(--border);
      background: var(--card);
    }
    .step-header {
      padding: 6px 12px;
      border-bottom: 1px solid var(--border);
      background: var(--step-head);
      display: flex;
      justify-content: space-between;
      font-size: 11px;
      color: var(--muted-fg);
    }
    .source-tag {
      border: 1px solid var(--border);
      padding: 1px 5px;
      font-size: 10px;
      text-transform: uppercase;
      color: var(--fg);
      background: var(--bg);
      margin-left: 6px;
    }
    .step-message {
      padding: 10px 12px;
      white-space: pre-wrap;
      word-break: break-word;
      font-size: 12px;
      line-height: 1.55;
    }
    .activity-block { border-top: 1px solid var(--border); }
    .activity-block:first-child { border-top: 0; }
    .activity-toggle {
      width: 100%;
      background: transparent;
      border: 0;
      padding: 7px 12px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      cursor: pointer;
      color: var(--fg);
      font-family: var(--font);
      font-size: 12px;
      text-align: left;
    }
    .activity-toggle:hover { background: var(--hover); }
    .fn-name { font-weight: 600; flex-shrink: 0; }
    .arg-preview {
      color: var(--muted-fg);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      flex: 1;
      min-width: 0;
    }
    .activity-details {
      display: none;
      padding: 0 12px 10px;
      border-top: 1px solid var(--border);
      background: var(--code-bg);
    }
    .activity-block.open .activity-details { display: block; }
    .detail-label {
      font-size: 10px;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--muted-fg);
      padding: 8px 0 4px;
    }
    pre.code {
      margin: 0;
      padding: 8px 10px;
      background: var(--bg);
      border: 1px solid var(--border);
      font-family: var(--font);
      font-size: 11px;
      white-space: pre-wrap;
      word-break: break-word;
      max-height: 260px;
      overflow: auto;
    }
    footer.vote-bar {
      border-top: 1px solid var(--border);
      background: var(--sidebar);
      padding: 0 16px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    .vote-actions {
      display: flex;
      align-items: center;
      gap: 8px;
      flex: 1;
    }
    .note-input { flex: 1; max-width: 380px; }
    .vote-status { font-size: 11px; color: var(--muted-fg); }
    .empty { color: var(--muted-fg); padding: 40px 20px; text-align: center; font-size: 12px; }
  </style>
</head>
<body>
  <nav>
    <div class="nav-left">
      <div class="brand">Harbor · SxS</div>
      <span class="sep">/</span>
      <div class="crumb" id="crumb">matched by prompt hash</div>
    </div>
    <div class="nav-right">
      <button class="btn active" id="view-html" onclick="setView('html')">Preview</button>
      <button class="btn" id="view-traj" onclick="setView('traj')">Trajectories</button>
      <button class="btn" id="blind-btn" onclick="toggleBlind()">Blind: Off</button>
    </div>
  </nav>

  <div class="controls">
    <div class="ctrl-group">
      <label class="micro" for="sel-prompt">Prompt</label>
      <select id="sel-prompt" onchange="onPromptChange()"></select>
    </div>
    <div class="ctrl-group">
      <label class="micro" for="sel-left">Left</label>
      <select id="sel-left" onchange="render()"></select>
      <span class="sep">vs</span>
      <label class="micro" for="sel-right">Right</label>
      <select id="sel-right" onchange="render()"></select>
    </div>
  </div>

  <div class="split">
    <section class="pane">
      <div class="pane-head">
        <span class="pane-title" id="left-title">Left</span>
        <span class="pane-meta" id="left-meta"></span>
      </div>
      <div class="pane-body" id="left-body"><div class="empty">No rollout selected.</div></div>
    </section>
    <section class="pane">
      <div class="pane-head">
        <span class="pane-title" id="right-title">Right</span>
        <span class="pane-meta" id="right-meta"></span>
      </div>
      <div class="pane-body" id="right-body"><div class="empty">No rollout selected.</div></div>
    </section>
  </div>

  <footer class="vote-bar">
    <div class="vote-actions">
      <button class="btn" onclick="castVote('left')">Left is Better</button>
      <button class="btn" onclick="castVote('tie')">Tie</button>
      <button class="btn" onclick="castVote('right')">Right is Better</button>
      <input class="note-input" type="text" id="vote-note" placeholder="Optional note (e.g. cleaner Notion layout, working timer)..." />
    </div>
    <div class="vote-status" id="vote-status">0 votes saved to votes.jsonl</div>
  </footer>

  <script>
    let data = { prompts: [], groups: {} };
    let viewMode = "html";
    let blindMode = false;
    let blindSwap = false;
    let voteCount = 0;

    function esc(v) {
      return String(v ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    }

    async function init() {
      const [rRes, vRes] = await Promise.all([fetch("/api/rollouts"), fetch("/api/votes")]);
      data = await rRes.json();
      const votes = await vRes.json();
      voteCount = votes.length;
      updateVoteStatus();

      const selPrompt = document.getElementById("sel-prompt");
      selPrompt.innerHTML = data.prompts.map(
        p => `<option value="${esc(p.hash)}">[${p.count} runs] ${esc(p.label)}</option>`
      ).join("");
      onPromptChange();
    }

    function onPromptChange() {
      const pHash = document.getElementById("sel-prompt").value;
      const group = data.groups[pHash];
      const runs = group ? group.runs : [];
      const selLeft = document.getElementById("sel-left");
      const selRight = document.getElementById("sel-right");
      const opts = runs.map(r => `<option value="${esc(r.id)}">${esc(r.id)}</option>`).join("");
      selLeft.innerHTML = opts;
      selRight.innerHTML = opts;
      if (runs.length > 1) selRight.selectedIndex = 1;
      render();
    }

    function updateVoteStatus(flash) {
      const el = document.getElementById("vote-status");
      el.textContent = flash ? `${flash} · ${voteCount} total in votes.jsonl` : `${voteCount} votes saved to votes.jsonl`;
    }

    function setView(mode) {
      viewMode = mode;
      document.getElementById("view-html").classList.toggle("active", mode === "html");
      document.getElementById("view-traj").classList.toggle("active", mode === "traj");
      render();
    }

    function toggleBlind() {
      blindMode = !blindMode;
      blindSwap = blindMode ? Math.random() < 0.5 : false;
      document.getElementById("blind-btn").textContent = blindMode ? "Blind: On" : "Blind: Off";
      document.getElementById("blind-btn").classList.toggle("active", blindMode);
      render();
    }

    function activeRuns() {
      const a = document.getElementById("sel-left").value;
      const b = document.getElementById("sel-right").value;
      return blindMode && blindSwap ? [b, a] : [a, b];
    }

    async function render() {
      const pHash = document.getElementById("sel-prompt").value;
      const group = data.groups[pHash];
      const [leftId, rightId] = activeRuns();
      document.getElementById("crumb").textContent = pHash ? `prompt ${pHash}` : "rollouts";

      const runsById = {};
      for (const r of (group?.runs || [])) runsById[r.id] = r;

      await Promise.all([
        renderPane("left", runsById[leftId], blindMode ? "Model A (Left)" : leftId),
        renderPane("right", runsById[rightId], blindMode ? "Model B (Right)" : rightId),
      ]);
    }

    async function renderPane(side, info, label) {
      const titleEl = document.getElementById(`${side}-title`);
      const metaEl = document.getElementById(`${side}-meta`);
      const bodyEl = document.getElementById(`${side}-body`);
      titleEl.textContent = label || side;

      if (!info) {
        metaEl.textContent = "missing";
        bodyEl.innerHTML = `<div class="empty">No rollout selected.</div>`;
        return;
      }

      metaEl.textContent = blindMode
        ? `${info.steps} steps · ${info.elapsed_s}s`
        : `${info.model} · ${info.steps} steps · ${info.tokens.toLocaleString()} tok · ${info.elapsed_s}s`;

      if (viewMode === "html") {
        if (!info.has_html) {
          bodyEl.innerHTML = `<div class="empty">No index.html in ${esc(info.id)}.</div>`;
        } else {
          bodyEl.innerHTML = `<iframe class="preview" src="/preview?run=${encodeURIComponent(info.id)}"></iframe>`;
        }
        return;
      }

      const res = await fetch(`/api/trajectory?run=${encodeURIComponent(info.id)}`);
      if (!res.ok) {
        bodyEl.innerHTML = `<div class="empty">No trajectory.json found.</div>`;
        return;
      }
      const traj = await res.json();
      bodyEl.innerHTML = renderTrajectoryHtml(traj);
    }

    function toggleBlock(el) {
      const blk = el.closest(".activity-block");
      blk.classList.toggle("open");
      el.querySelector(".chevron").textContent = blk.classList.contains("open") ? "▴" : "▾";
    }

    function renderTrajectoryHtml(traj) {
      const cards = (traj.steps || []).map(step => {
        const resultsByCall = {};
        for (const r of (step.observation?.results || [])) resultsByCall[r.source_call_id] = r.content;
        let body = "";
        if (step.message) body += `<div class="step-message">${esc(step.message)}</div>`;
        if (step.tool_calls?.length) {
          body += step.tool_calls.map(tc => {
            const obs = resultsByCall[tc.tool_call_id];
            const firstKey = Object.keys(tc.arguments || {})[0];
            const firstVal = firstKey ? String(tc.arguments[firstKey]).slice(0, 60) : "";
            return `
              <div class="activity-block">
                <button class="activity-toggle" onclick="toggleBlock(this)">
                  <span class="fn-name">${esc(tc.function_name)}</span>
                  <span class="arg-preview">${esc(firstKey ? `${firstKey}: ${firstVal}` : "")}</span>
                  <span class="chevron">▾</span>
                </button>
                <div class="activity-details">
                  <div class="detail-label">Arguments</div>
                  <pre class="code">${esc(JSON.stringify(tc.arguments, null, 2))}</pre>
                  ${obs !== undefined ? `<div class="detail-label">Observation</div><pre class="code">${esc(obs)}</pre>` : ""}
                </div>
              </div>
            `;
          }).join("");
        }
        const m = step.metrics;
        const tok = m ? `${m.prompt_tokens || 0} in · ${m.completion_tokens || 0} out` : "";
        return `
          <div class="step-card">
            <div class="step-header">
              <span><strong>STEP ${step.step_id}</strong><span class="source-tag">${esc(step.source)}</span></span>
              <span>${esc(tok)}</span>
            </div>
            <div>${body}</div>
          </div>
        `;
      }).join("");
      return `<div class="traj-wrap">${cards}</div>`;
    }

    async function castVote(side) {
      const pHash = document.getElementById("sel-prompt").value;
      const [leftId, rightId] = activeRuns();
      const winner = side === "left" ? leftId : (side === "right" ? rightId : "tie");
      const note = document.getElementById("vote-note").value;
      await fetch("/api/vote", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt_hash: pHash,
          left_run: leftId,
          right_run: rightId,
          winner,
          blind: blindMode,
          note,
        }),
      });
      document.getElementById("vote-note").value = "";
      voteCount += 1;
      updateVoteStatus(`Saved vote (${winner})`);
      if (blindMode) {
        blindSwap = Math.random() < 0.5;
        render();
      }
    }

    init();
  </script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/api/rollouts":
            self._send_json(discover_rollouts())
            return

        if parsed.path == "/api/votes":
            self._send_json(load_votes())
            return

        if parsed.path == "/api/trajectory":
            qs = parse_qs(parsed.query)
            run_id = unquote(qs.get("run", [""])[0])
            traj = load_trajectory(run_id)
            if not traj:
                self._send_json({"error": "not found"}, status=404)
                return
            self._send_json(traj)
            return

        if parsed.path == "/preview":
            qs = parse_qs(parsed.query)
            run_id = unquote(qs.get("run", [""])[0])
            run_dir = _resolve_run_dir(run_id)
            html_path = (run_dir / "index.html") if run_dir else None
            if not html_path or not html_path.exists():
                self.send_error(404, "index.html not found")
                return
            body = html_path.read_bytes()
            mime, _ = mimetypes.guess_type(str(html_path))
            self.send_response(200)
            self.send_header("Content-Type", mime or "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_error(404)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/api/vote":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        saved = save_vote(payload)
        self._send_json(saved, status=201)


def main() -> None:
    parser = argparse.ArgumentParser(description="Harbor-style light-mode Side-by-Side (SxS) viewer for rollouts/")
    parser.add_argument("--port", type=int, default=8788, help="Port to serve on (default: 8788)")
    args = parser.parse_args()

    info = discover_rollouts()
    print(f"Discovered {len(info['prompts'])} unique prompt(s) in rollouts/")
    print(f"Harbor SxS Viewer running at http://127.0.0.1:{args.port} (Ctrl+C to stop)")

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
