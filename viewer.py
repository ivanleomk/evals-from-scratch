"""Prebuilt Trajectory + Side-by-Side (SxS) viewer for local dist/<path> rollouts.

Usage:
    uv run python viewer.py
    uv run python viewer.py --left dist/eggs-guide/single_shot_... --right dist/eggs-guide/agent_...
"""

import argparse
import json
import mimetypes
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from config import ROOT_DIR, load_tasks

DIST_DIR = ROOT_DIR / "dist"
VOTES_PATH = ROOT_DIR / "votes.jsonl"


def _task_split_map() -> dict[str, str]:
    try:
        return {t["id"]: t.get("split", "dev") for t in load_tasks("all")}
    except Exception:
        return {}


def load_votes() -> list[dict]:
    if not VOTES_PATH.exists():
        return []
    lines = [ln.strip() for ln in VOTES_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return [json.loads(ln) for ln in lines]


def save_vote(vote: dict) -> dict:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "left": vote.get("left", ""),
        "right": vote.get("right", ""),
        "winner": vote.get("winner", "tie"),
        "note": (vote.get("note") or "").strip(),
    }
    with VOTES_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    return entry


def _normalize_dist_id(raw: str | None) -> str:
    if not raw:
        return ""
    cleaned = raw.strip().strip("/")
    if cleaned.startswith("dist/"):
        cleaned = cleaned[len("dist/") :]
    return cleaned


def discover_runs() -> list[dict]:
    if not DIST_DIR.exists():
        return []

    split_map = _task_split_map()
    runs = []
    for index_file in sorted(DIST_DIR.rglob("index.html"), key=lambda p: p.stat().st_mtime, reverse=True):
        run_dir = index_file.parent
        rel_id = str(run_dir.relative_to(DIST_DIR))
        traj_path = run_dir / "trajectory.json"
        default_task = run_dir.parent.name if run_dir.parent != DIST_DIR else rel_id

        meta: dict = {
            "id": rel_id,
            "dist_path": f"dist/{rel_id}",
            "mode": "unknown",
            "task_id": default_task,
            "split": split_map.get(default_task, "custom"),
            "prompt_name": "",
            "skill_name": "",
            "model": "-",
            "turns": 0,
            "cost_usd": 0.0,
            "elapsed_s": 0.0,
            "has_trajectory": traj_path.exists(),
            "grade": None,
        }

        if traj_path.exists():
            try:
                data = json.loads(traj_path.read_text(encoding="utf-8"))
                t_id = data.get("task_id", meta["task_id"])
                meta.update(
                    {
                        "mode": data.get("mode", meta["mode"]),
                        "task_id": t_id,
                        "split": data.get("split") or split_map.get(t_id, "custom"),
                        "prompt_name": data.get("prompt_name", ""),
                        "skill_name": data.get("skill_name") or "",
                        "model": data.get("model", meta["model"]),
                        "turns": data.get("turns", 0),
                        "cost_usd": data.get("cost_usd", 0.0),
                        "elapsed_s": data.get("elapsed_s", 0.0),
                        "created_at": data.get("created_at", ""),
                        "grade": data.get("grade"),
                    }
                )
            except Exception:
                pass

        runs.append(meta)
    return runs


VIEWER_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>evals-from-scratch — Trajectory & SxS Viewer</title>
  <style>
    :root {
      --bg: #f6f5f2;
      --surface: #ffffff;
      --border: #e2dfd8;
      --ink: #1a1917;
      --muted: #6b6860;
      --accent: #0f4c5c;
      --pass: #1b6b3a;
      --fail: #a62626;
      --mono: ui-monospace, SFMono-Regular, Menlo, monospace;
      --sans: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: var(--sans);
      background: var(--bg);
      color: var(--ink);
      line-height: 1.45;
    }
    header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 1rem;
      padding: 0.75rem 1.25rem;
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      position: sticky;
      top: 0;
      z-index: 10;
    }
    .brand { font-weight: 650; font-size: 0.95rem; letter-spacing: -0.01em; }
    .tabs { display: flex; gap: 0.4rem; }
    .tab {
      border: 1px solid var(--border);
      background: var(--bg);
      color: var(--ink);
      padding: 0.35rem 0.8rem;
      border-radius: 6px;
      cursor: pointer;
      font-size: 0.85rem;
      font-weight: 500;
    }
    .tab.active { background: var(--accent); color: #fff; border-color: var(--accent); }
    .controls {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 0.75rem;
      padding: 0.75rem 1.25rem;
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      font-size: 0.85rem;
    }
    select, button {
      font-family: inherit;
      font-size: 0.85rem;
      padding: 0.35rem 0.55rem;
      border: 1px solid var(--border);
      border-radius: 6px;
      background: var(--surface);
      color: var(--ink);
    }
    select { max-width: 340px; }
    .sxs-grid {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 1rem;
      padding: 1rem 1.25rem;
      height: calc(100vh - 115px);
    }
    .pane {
      display: flex;
      flex-direction: column;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      overflow: hidden;
      min-height: 0;
    }
    .pane-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 0.5rem;
      padding: 0.55rem 0.85rem;
      border-bottom: 1px solid var(--border);
      background: #faf9f6;
      font-size: 0.8rem;
    }
    .pane-meta { color: var(--muted); font-family: var(--mono); font-size: 0.75rem; }
    .frame-wrap {
      flex: 1;
      display: flex;
      justify-content: center;
      background: #e9e7e1;
      overflow: auto;
    }
    iframe {
      width: 100%;
      height: 100%;
      border: 0;
      background: #fff;
      transition: width 0.15s ease;
    }
    iframe.mobile { width: 390px; border-left: 1px solid var(--border); border-right: 1px solid var(--border); }
    .traj-grid {
      display: grid;
      grid-template-columns: minmax(360px, 44%) 1fr;
      gap: 1rem;
      padding: 1rem 1.25rem;
      height: calc(100vh - 115px);
    }
    .traj-list {
      overflow: auto;
      padding: 0.9rem;
      display: flex;
      flex-direction: column;
      gap: 0.75rem;
    }
    .card {
      border: 1px solid var(--border);
      border-radius: 7px;
      padding: 0.7rem 0.85rem;
      background: #fcfbf9;
    }
    .card-title {
      display: flex;
      justify-content: space-between;
      font-weight: 600;
      font-size: 0.82rem;
      margin-bottom: 0.35rem;
    }
    pre {
      margin: 0.4rem 0 0;
      padding: 0.55rem;
      background: #f2f0eb;
      border-radius: 5px;
      overflow-x: auto;
      font-family: var(--mono);
      font-size: 0.74rem;
      white-space: pre-wrap;
      word-break: break-word;
    }
    details { margin-top: 0.45rem; }
    summary {
      cursor: pointer;
      font-family: var(--mono);
      font-size: 0.78rem;
      color: var(--accent);
    }
    .badge {
      display: inline-block;
      padding: 0.1rem 0.45rem;
      border-radius: 4px;
      font-size: 0.72rem;
      font-family: var(--mono);
      font-weight: 600;
    }
    .badge.pass { background: #e3f4ea; color: var(--pass); }
    .badge.fail { background: #fae6e6; color: var(--fail); }
    .empty { padding: 3rem; text-align: center; color: var(--muted); }
    .hidden { display: none !important; }
    .gallery-grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(460px, 1fr));
      gap: 1rem;
      padding: 1rem 1.25rem;
    }
    .gal-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 8px;
      overflow: hidden;
      display: flex;
      flex-direction: column;
    }
    .gal-preview {
      position: relative;
      height: 300px;
      background: #e9e7e1;
      overflow: hidden;
    }
    .gal-preview iframe {
      width: 1280px;
      height: 800px;
      transform: scale(0.375);
      transform-origin: top left;
      pointer-events: none;
      border: 0;
    }
    .gal-actions {
      display: flex;
      gap: 0.4rem;
      padding: 0.55rem 0.85rem;
      border-top: 1px solid var(--border);
      background: #faf9f6;
      align-items: center;
    }
    .gal-actions button, .gal-actions a {
      font-size: 0.78rem;
      padding: 0.25rem 0.55rem;
      border: 1px solid var(--border);
      border-radius: 5px;
      background: var(--surface);
      color: var(--ink);
      text-decoration: none;
      cursor: pointer;
    }
    .split-tag {
      font-family: var(--mono);
      font-size: 0.7rem;
      padding: 0.1rem 0.4rem;
      border-radius: 4px;
      text-transform: uppercase;
      background: #ebe8e0;
      color: var(--ink);
    }
    .split-tag.dev { background: #e6f0f4; color: #0f4c5c; }
    .split-tag.test { background: #f6eed9; color: #7c4d03; }
    .split-tag.val { background: #fae6e6; color: #8c1d1d; }
    @media (max-width: 900px) {
      .sxs-grid, .traj-grid, .gallery-grid { grid-template-columns: 1fr; height: auto; }
      iframe { min-height: 520px; }
    }
  </style>
</head>
<body>
  <header>
    <div class="brand">evals-from-scratch / viewer</div>
    <div class="tabs">
      <button id="tab-gallery" class="tab">Gallery (All)</button>
      <button id="tab-sxs" class="tab active">Side-by-Side (SxS)</button>
      <button id="tab-traj" class="tab">Trajectory</button>
    </div>
    <div>
      <button id="toggle-width">Viewport: Desktop</button>
      <button id="refresh-btn">Refresh</button>
    </div>
  </header>

  <section id="gallery-controls" class="controls hidden">
    <label>Split:
      <select id="split-filter">
        <option value="all">all splits</option>
        <option value="dev">dev (iterate)</option>
        <option value="test">test (candidates)</option>
        <option value="val">val (held-out final)</option>
      </select>
    </label>
    <label>Task: <select id="task-filter"></select></label>
    <span id="gallery-count" class="pane-meta"></span>
  </section>

  <section id="sxs-controls" class="controls">
    <label>Left: <select id="left-select"></select></label>
    <label>Right: <select id="right-select"></select></label>
    <div style="display:flex;align-items:center;gap:0.4rem;margin-left:auto;">
      <input id="vote-note" type="text" placeholder="Optional note..." style="font-size:0.82rem;padding:0.32rem 0.5rem;border:1px solid var(--border);border-radius:6px;width:180px;" />
      <button id="vote-left" style="cursor:pointer;">Left Wins</button>
      <button id="vote-tie" style="cursor:pointer;">Tie</button>
      <button id="vote-right" style="cursor:pointer;">Right Wins</button>
      <span id="vote-status" class="pane-meta" style="margin-left:0.35rem;"></span>
    </div>
  </section>

  <section id="traj-controls" class="controls hidden">
    <label>Rollout: <select id="traj-select"></select></label>
    <button id="toggle-source">View: Preview</button>
  </section>

  <div id="empty-state" class="empty hidden">
    No rollouts found in <code>dist/</code> yet.<br />
    Run <code>uv run python steps/01_single_shot.py</code> or <code>uv run python steps/02_agent_loop.py --with-single-shot</code> first.
  </div>

  <main id="gallery-view" class="gallery-grid hidden"></main>

  <main id="sxs-view" class="sxs-grid">
    <div class="pane">
      <div class="pane-head">
        <strong id="left-title">Left</strong>
        <span id="left-meta" class="pane-meta"></span>
      </div>
      <div class="frame-wrap"><iframe id="left-frame"></iframe></div>
    </div>
    <div class="pane">
      <div class="pane-head">
        <strong id="right-title">Right</strong>
        <span id="right-meta" class="pane-meta"></span>
      </div>
      <div class="frame-wrap"><iframe id="right-frame"></iframe></div>
    </div>
  </main>

  <main id="traj-view" class="traj-grid hidden">
    <div class="pane">
      <div class="pane-head">
        <strong id="traj-title">Trajectory</strong>
        <span id="traj-meta" class="pane-meta"></span>
      </div>
      <div id="traj-list" class="traj-list"></div>
    </div>
    <div class="pane">
      <div class="pane-head">
        <strong>Rendered Output</strong>
        <a id="traj-open" href="#" target="_blank" style="font-size:0.78rem;color:var(--accent);">Open in tab</a>
      </div>
      <div id="traj-preview-wrap" class="frame-wrap"><iframe id="traj-frame"></iframe></div>
      <pre id="traj-source" class="hidden" style="flex:1;margin:0;border-radius:0;overflow:auto;"></pre>
    </div>
  </main>

  <script>
    const INITIAL = __INITIAL_CONFIG__;
    let runs = [];
    let mobileMode = false;
    let sourceMode = false;

    const $ = (id) => document.getElementById(id);

    function formatMeta(r) {
      if (!r) return "";
      const parts = [r.mode, r.model, `${r.turns}t`, `$${Number(r.cost_usd || 0).toFixed(5)}`, `${r.elapsed_s || 0}s`];
      if (r.grade) parts.push(`score ${r.grade.score}/${r.grade.max_score}`);
      return parts.join(" · ");
    }

    function populateSelect(sel, selectedId) {
      sel.innerHTML = "";
      runs.forEach((r) => {
        const opt = document.createElement("option");
        opt.value = r.id;
        opt.textContent = `${r.dist_path} (${r.mode}, ${r.turns}t)`;
        if (r.id === selectedId) opt.selected = true;
        sel.appendChild(opt);
      });
    }

    function renderSxs() {
      const leftId = $("left-select").value;
      const rightId = $("right-select").value;
      const left = runs.find((r) => r.id === leftId);
      const right = runs.find((r) => r.id === rightId);

      if (left) {
        $("left-title").textContent = left.dist_path;
        $("left-meta").textContent = formatMeta(left);
        $("left-frame").src = `/preview/${encodeURI(left.id)}/index.html`;
      }
      if (right) {
        $("right-title").textContent = right.dist_path;
        $("right-meta").textContent = formatMeta(right);
        $("right-frame").src = `/preview/${encodeURI(right.id)}/index.html`;
      }
    }

    async function renderTrajectory() {
      const id = $("traj-select").value;
      const run = runs.find((r) => r.id === id);
      if (!run) return;

      $("traj-title").textContent = run.dist_path;
      $("traj-meta").textContent = formatMeta(run);
      const previewUrl = `/preview/${encodeURI(run.id)}/index.html`;
      $("traj-frame").src = previewUrl;
      $("traj-open").href = previewUrl;

      const list = $("traj-list");
      list.innerHTML = "<div style='color:var(--muted)'>Loading trajectory...</div>";

      const [trajRes, htmlRes] = await Promise.all([
        fetch(`/api/run?id=${encodeURIComponent(id)}`),
        fetch(previewUrl),
      ]);
      const htmlText = await htmlRes.text();
      $("traj-source").textContent = htmlText;

      if (!trajRes.ok) {
        list.innerHTML = "<div class='card'>No trajectory.json in this folder (HTML preview only).</div>";
        return;
      }

      const data = await trajRes.json();
      list.innerHTML = "";

      if (data.prompt) {
        const pCard = document.createElement("div");
        pCard.className = "card";
        pCard.innerHTML = `<div class="card-title"><span>Prompt</span><span>${data.task_id || ""}</span></div><pre></pre>`;
        pCard.querySelector("pre").textContent = data.prompt;
        list.appendChild(pCard);
      }

      if (data.grade && Array.isArray(data.grade.checks)) {
        const gCard = document.createElement("div");
        gCard.className = "card";
        const badge = data.grade.passed ? '<span class="badge pass">PASS</span>' : '<span class="badge fail">FAIL</span>';
        gCard.innerHTML = `<div class="card-title"><span>Grader (${data.grade.score}/${data.grade.max_score})</span>${badge}</div>`;
        data.grade.checks.forEach((c) => {
          const row = document.createElement("div");
          row.style.fontSize = "0.78rem";
          row.style.marginTop = "0.2rem";
          row.innerHTML = `<span class="badge ${c.passed ? "pass" : "fail"}">${c.passed ? "OK" : "FAIL"}</span> <code>${c.name}</code> — ${c.detail}`;
          gCard.appendChild(row);
        });
        list.appendChild(gCard);
      }

      (data.trajectory || []).forEach((t) => {
        const card = document.createElement("div");
        card.className = "card";
        const u = t.usage || {};
        card.innerHTML = `<div class="card-title"><span>Turn ${t.turn}</span><span class="pane-meta">${t.elapsed_s || 0}s · ${u.input_tokens || 0}in/${u.output_tokens || 0}out</span></div>`;
        if (t.assistant_text) {
          const pre = document.createElement("pre");
          pre.textContent = t.assistant_text.slice(0, 1200) + (t.assistant_text.length > 1200 ? "\\n...(truncated)" : "");
          card.appendChild(pre);
        }
        (t.tool_calls || []).forEach((tc) => {
          const det = document.createElement("details");
          const sum = document.createElement("summary");
          sum.textContent = `${tc.name}(${Object.keys(tc.arguments || {}).join(", ")})`;
          det.appendChild(sum);
          const argsPre = document.createElement("pre");
          argsPre.textContent = "ARGS:\\n" + JSON.stringify(tc.arguments || {}, null, 2);
          det.appendChild(argsPre);
          const resPre = document.createElement("pre");
          resPre.textContent = "RESULT:\\n" + (tc.result || "");
          det.appendChild(resPre);
          if (tc.screenshot) {
            const img = document.createElement("img");
            img.src = `/preview/${encodeURI(run.id)}/${encodeURI(tc.screenshot)}`;
            img.style.cssText = "max-width:100%;margin-top:0.5rem;border:1px solid var(--border);border-radius:6px;";
            det.appendChild(img);
          }
          card.appendChild(det);
        });
        list.appendChild(card);
      });
    }

    function renderGallery() {
      const splitVal = $("split-filter").value;
      const taskVal = $("task-filter").value;
      const filtered = runs.filter((r) => {
        if (splitVal !== "all" && r.split !== splitVal) return false;
        if (taskVal !== "all" && r.task_id !== taskVal) return false;
        return true;
      });

      $("gallery-count").textContent = `${filtered.length} of ${runs.length} generations`;
      const grid = $("gallery-view");
      grid.innerHTML = "";

      filtered.forEach((r) => {
        const card = document.createElement("div");
        card.className = "gal-card";
        const previewUrl = `/preview/${encodeURI(r.id)}/index.html`;
        card.innerHTML = `
          <div class="pane-head">
            <div style="display:flex;align-items:center;gap:0.4rem;min-width:0;">
              <span class="split-tag ${r.split}">${r.split}</span>
              <strong style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${r.dist_path}</strong>
            </div>
            <span class="pane-meta">${r.turns}t · $${Number(r.cost_usd || 0).toFixed(4)}</span>
          </div>
          <div class="gal-preview"><iframe loading="lazy" src="${previewUrl}"></iframe></div>
          <div class="gal-actions">
            <button data-act="left">Set Left</button>
            <button data-act="right">Set Right</button>
            <button data-act="traj">Trajectory</button>
            <a href="${previewUrl}" target="_blank" style="margin-left:auto;">Open</a>
          </div>
        `;
        card.querySelector('[data-act="left"]').addEventListener("click", () => {
          $("left-select").value = r.id;
          renderSxs();
          setTab("sxs");
        });
        card.querySelector('[data-act="right"]').addEventListener("click", () => {
          $("right-select").value = r.id;
          renderSxs();
          setTab("sxs");
        });
        card.querySelector('[data-act="traj"]').addEventListener("click", () => {
          $("traj-select").value = r.id;
          renderTrajectory();
          setTab("traj");
        });
        grid.appendChild(card);
      });
    }

    async function loadRuns() {
      const res = await fetch("/api/runs");
      runs = await res.json();

      const empty = runs.length === 0;
      $("empty-state").classList.toggle("hidden", !empty);
      if (empty) {
        $("gallery-view").classList.add("hidden");
        $("sxs-view").classList.add("hidden");
        $("traj-view").classList.add("hidden");
        return;
      }

      const tasks = Array.from(new Set(runs.map((r) => r.task_id))).sort();
      const taskSel = $("task-filter");
      taskSel.innerHTML = '<option value="all">all tasks</option>';
      tasks.forEach((t) => {
        const opt = document.createElement("option");
        opt.value = t;
        opt.textContent = t;
        taskSel.appendChild(opt);
      });

      const defaultLeft = INITIAL.left || runs[0].id;
      const defaultRight = INITIAL.right || (runs[1] ? runs[1].id : runs[0].id);
      const runParam = new URLSearchParams(window.location.search).get("run");

      populateSelect($("left-select"), defaultLeft);
      populateSelect($("right-select"), defaultRight);
      populateSelect($("traj-select"), runParam || defaultRight);

      renderGallery();
      renderSxs();
      renderTrajectory();
      const tabParam = new URLSearchParams(window.location.search).get("tab");
      if (tabParam === "trajectory") {
        setTab("traj");
      } else if (tabParam === "gallery") {
        setTab("gallery");
      }
    }

    function setTab(tab) {
      const isGal = tab === "gallery";
      const isSxs = tab === "sxs";
      const isTraj = tab === "traj";
      $("tab-gallery").classList.toggle("active", isGal);
      $("tab-sxs").classList.toggle("active", isSxs);
      $("tab-traj").classList.toggle("active", isTraj);
      $("gallery-controls").classList.toggle("hidden", !isGal);
      $("sxs-controls").classList.toggle("hidden", !isSxs);
      $("traj-controls").classList.toggle("hidden", !isTraj);
      if (runs.length > 0) {
        $("gallery-view").classList.toggle("hidden", !isGal);
        $("sxs-view").classList.toggle("hidden", !isSxs);
        $("traj-view").classList.toggle("hidden", !isTraj);
      }
    }

    $("tab-gallery").addEventListener("click", () => setTab("gallery"));
    $("tab-sxs").addEventListener("click", () => setTab("sxs"));
    $("tab-traj").addEventListener("click", () => setTab("traj"));
    $("split-filter").addEventListener("change", renderGallery);
    $("task-filter").addEventListener("change", renderGallery);
    $("left-select").addEventListener("change", renderSxs);
    $("right-select").addEventListener("change", renderSxs);
    $("traj-select").addEventListener("change", renderTrajectory);
    $("refresh-btn").addEventListener("click", loadRuns);

    $("toggle-width").addEventListener("click", () => {
      mobileMode = !mobileMode;
      $("toggle-width").textContent = mobileMode ? "Viewport: Mobile (390px)" : "Viewport: Desktop";
      ["left-frame", "right-frame", "traj-frame"].forEach((id) => {
        $(id).classList.toggle("mobile", mobileMode);
      });
    });

    $("toggle-source").addEventListener("click", () => {
      sourceMode = !sourceMode;
      $("toggle-source").textContent = sourceMode ? "View: Raw HTML" : "View: Preview";
      $("traj-preview-wrap").classList.toggle("hidden", sourceMode);
      $("traj-source").classList.toggle("hidden", !sourceMode);
    });

    async function castVote(winner) {
      const left = $("left-select").value;
      const right = $("right-select").value;
      const note = $("vote-note").value;
      const res = await fetch("/api/vote", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ left, right, winner, note }),
      });
      if (res.ok) {
        $("vote-note").value = "";
        const votes = await (await fetch("/api/votes")).json();
        $("vote-status").textContent = `Saved (${votes.length} total votes)`;
      }
    }

    $("vote-left").addEventListener("click", () => castVote("left"));
    $("vote-tie").addEventListener("click", () => castVote("tie"));
    $("vote-right").addEventListener("click", () => castVote("right"));

    loadRuns();
  </script>
</body>
</html>
"""


def make_handler(initial_left: str, initial_right: str):
    class ViewerHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            return

        def _send_json(self, payload: object, status: int = 200) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/":
                cfg = json.dumps({"left": initial_left, "right": initial_right})
                body = VIEWER_HTML.replace("__INITIAL_CONFIG__", cfg).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/api/runs":
                self._send_json(discover_runs())
                return

            if path == "/api/votes":
                self._send_json(load_votes())
                return

            if path == "/api/run":
                run_id = _normalize_dist_id(parse_qs(parsed.query).get("id", [""])[0])
                traj_file = (DIST_DIR / run_id / "trajectory.json").resolve()
                if not str(traj_file).startswith(str(DIST_DIR.resolve())) or not traj_file.exists():
                    self._send_json({"error": "trajectory not found"}, status=404)
                    return
                self._send_json(json.loads(traj_file.read_text(encoding="utf-8")))
                return

            if path.startswith("/preview/"):
                rel = unquote(path[len("/preview/") :])
                target = (DIST_DIR / rel).resolve()
                if not str(target).startswith(str(DIST_DIR.resolve())) or not target.is_file():
                    self.send_error(404, "Not found")
                    return
                mime, _ = mimetypes.guess_type(str(target))
                data = target.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", mime or "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

            self.send_error(404, "Not found")

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path != "/api/vote":
                self.send_error(404, "Not found")
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            payload = json.loads(raw)
            saved = save_vote(payload)
            self._send_json(saved, status=201)

    return ViewerHandler


def main() -> None:
    parser = argparse.ArgumentParser(description="Local Trajectory & Side-by-Side (SxS) viewer for dist/")
    parser.add_argument("--left", help="Left dist/<path> folder for SxS")
    parser.add_argument("--right", help="Right dist/<path> folder for SxS")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    left_id = _normalize_dist_id(args.left)
    right_id = _normalize_dist_id(args.right)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(left_id, right_id))
    print(f"Viewer running at http://127.0.0.1:{args.port} (serving {DIST_DIR})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
