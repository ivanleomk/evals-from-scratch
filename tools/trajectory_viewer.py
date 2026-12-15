"""Harbor-style light-mode local viewer for ATIF trajectory JSON files.

Usage:
    uv run python tools/trajectory_viewer.py
    uv run python tools/trajectory_viewer.py trajectories/sample.json
    uv run python tools/trajectory_viewer.py rollouts/ --port 8787
"""

import argparse
import json
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent.parent
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")


def _strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def _is_atif(path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return isinstance(data, dict) and isinstance(data.get("steps"), list)
    except Exception:
        return False


def discover_trajectories(target: Path | None = None) -> list[Path]:
    if target is not None:
        resolved = target.resolve()
        if resolved.is_file():
            return [resolved]
        if resolved.is_dir():
            return sorted(
                (p for p in resolved.rglob("*.json") if _is_atif(p)),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
        return []

    found: list[Path] = []
    for folder in (ROOT / "rollouts", ROOT / "trajectories"):
        if folder.exists():
            found.extend(p for p in folder.rglob("*.json") if _is_atif(p))
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)


def summarize_file(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    try:
        rel = str(path.relative_to(ROOT))
    except ValueError:
        rel = str(path)
    agent = data.get("agent") or {}
    metrics = data.get("final_metrics") or {}
    has_html = (path.parent / "index.html").exists()
    return {
        "id": rel,
        "label": rel,
        "session_id": data.get("session_id", path.stem),
        "schema_version": data.get("schema_version", "ATIF"),
        "agent_name": agent.get("name", "agent"),
        "model_name": agent.get("model_name", "-"),
        "total_steps": metrics.get("total_steps", len(data.get("steps", []))),
        "prompt_tokens": metrics.get("total_prompt_tokens", 0),
        "completion_tokens": metrics.get("total_completion_tokens", 0),
        "elapsed_s": metrics.get("elapsed_s", 0),
        "has_html": has_html,
    }


def load_trajectory(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    for step in data.get("steps", []):
        obs = step.get("observation")
        if obs and isinstance(obs.get("results"), list):
            for res in obs["results"]:
                if isinstance(res.get("content"), str):
                    res["content"] = _strip_ansi(res["content"])
    return data


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Harbor · ATIF Trajectory Viewer</title>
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
      --user-bg: #fafafa;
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
      grid-template-columns: 280px 1fr;
      grid-template-rows: 48px 1fr;
      overflow: hidden;
    }
    nav {
      grid-column: 1 / -1;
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
    button.btn {
      font-family: var(--font);
      font-size: 11px;
      background: var(--bg);
      color: var(--fg);
      border: 1px solid var(--border);
      padding: 5px 10px;
      cursor: pointer;
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }
    button.btn:hover { background: var(--hover); }

    aside {
      background: var(--sidebar);
      border-right: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }
    .aside-head {
      padding: 10px 14px;
      border-bottom: 1px solid var(--border);
      font-size: 11px;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--muted-fg);
      display: flex;
      justify-content: space-between;
    }
    .run-list {
      flex: 1;
      overflow-y: auto;
    }
    .run-item {
      padding: 10px 14px;
      border-bottom: 1px solid var(--border);
      cursor: pointer;
      display: block;
      width: 100%;
      text-align: left;
      background: transparent;
      color: var(--fg);
      border-left: 2px solid transparent;
      border-top: 0;
      border-right: 0;
      font-family: var(--font);
    }
    .run-item:hover { background: var(--hover); }
    .run-item.active {
      background: var(--muted);
      border-left-color: var(--primary);
    }
    .run-path {
      font-size: 12px;
      font-weight: 500;
      word-break: break-all;
      margin-bottom: 4px;
    }
    .run-meta {
      font-size: 11px;
      color: var(--muted-fg);
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
    }

    main {
      display: flex;
      flex-direction: column;
      overflow: hidden;
      background: var(--bg);
    }
    .trial-header {
      border-bottom: 1px solid var(--border);
      padding: 14px 24px 0;
      background: var(--bg);
    }
    .trial-top {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }
    .trial-title {
      font-size: 15px;
      font-weight: 600;
    }
    .metrics-bar {
      display: flex;
      gap: 18px;
      flex-wrap: wrap;
      font-size: 11px;
      color: var(--muted-fg);
      margin-top: 4px;
    }
    .metrics-bar strong {
      color: var(--fg);
      font-weight: 500;
    }
    .tab-row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
    }
    .tabs { display: flex; }
    .tab {
      font-family: var(--font);
      font-size: 12px;
      padding: 8px 14px;
      background: transparent;
      color: var(--muted-fg);
      border: 0;
      border-bottom: 2px solid transparent;
      cursor: pointer;
    }
    .tab:hover { color: var(--fg); }
    .tab.active {
      color: var(--fg);
      border-bottom-color: var(--fg);
      font-weight: 500;
    }
    .toolbar {
      display: flex;
      gap: 6px;
      padding-bottom: 6px;
    }

    .scroll-area {
      flex: 1;
      overflow-y: auto;
      padding: 20px 24px 56px;
    }
    .timeline {
      max-width: 980px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }

    .step-card {
      border: 1px solid var(--border);
      background: var(--card);
    }
    .step-card.user {
      background: var(--user-bg);
    }
    .step-header {
      padding: 8px 14px;
      border-bottom: 1px solid var(--border);
      background: var(--step-head);
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      font-size: 11px;
      color: var(--muted-fg);
    }
    .step-header-left {
      display: flex;
      align-items: center;
      gap: 10px;
    }
    .step-num {
      color: var(--fg);
      font-weight: 600;
    }
    .source-tag {
      border: 1px solid var(--border);
      padding: 1px 6px;
      font-size: 10px;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--fg);
      background: var(--bg);
    }
    .step-body {
      display: flex;
      flex-direction: column;
    }
    .step-message {
      padding: 12px 14px;
      word-break: break-word;
      font-size: 13px;
      line-height: 1.65;
    }
    .step-message p { margin: 0 0 10px; }
    .step-message p:last-child { margin-bottom: 0; }
    .step-message h1, .step-message h2, .step-message h3, .step-message h4 {
      margin: 14px 0 8px;
      font-weight: 700;
      line-height: 1.35;
    }
    .step-message h1:first-child, .step-message h2:first-child, .step-message h3:first-child { margin-top: 0; }
    .step-message h1 { font-size: 16px; }
    .step-message h2 { font-size: 14px; }
    .step-message h3, .step-message h4 { font-size: 13px; }
    .step-message ul, .step-message ol {
      margin: 0 0 10px;
      padding-left: 20px;
    }
    .step-message li { margin: 3px 0; }
    .step-message code {
      background: var(--muted);
      border: 1px solid var(--border);
      padding: 1px 4px;
      font-size: 12px;
    }
    .step-message pre {
      margin: 8px 0 10px;
      padding: 10px 12px;
      background: var(--code-bg);
      border: 1px solid var(--border);
      overflow-x: auto;
    }
    .step-message pre code {
      background: transparent;
      border: 0;
      padding: 0;
    }
    .step-message a { color: var(--fg); text-decoration: underline; }
    .step-message strong { font-weight: 600; }
    .step-message + .activity-block {
      border-top: 1px solid var(--border);
    }

    .activity-block {
      border-top: 1px solid var(--border);
    }
    .activity-block:first-child {
      border-top: 0;
    }
    .activity-toggle {
      width: 100%;
      background: transparent;
      border: 0;
      padding: 8px 14px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      cursor: pointer;
      color: var(--fg);
      font-family: var(--font);
      font-size: 12px;
      text-align: left;
    }
    .activity-toggle:hover { background: var(--hover); }
    .activity-summary {
      display: flex;
      align-items: center;
      gap: 12px;
      min-width: 0;
      flex: 1;
    }
    .fn-name {
      font-weight: 600;
      color: var(--fg);
      flex-shrink: 0;
    }
    .arg-preview {
      color: var(--muted-fg);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      min-width: 0;
    }
    .chevron {
      color: var(--muted-fg);
      font-size: 11px;
      flex-shrink: 0;
    }
    .activity-details {
      display: none;
      padding: 0 14px 12px;
      border-top: 1px solid var(--border);
      background: var(--code-bg);
    }
    .activity-block.open .activity-details { display: block; }
    .detail-label {
      font-size: 10px;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--muted-fg);
      padding: 10px 0 4px;
    }
    pre.code {
      margin: 0;
      padding: 10px 12px;
      background: var(--bg);
      border: 1px solid var(--border);
      font-family: var(--font);
      font-size: 12px;
      line-height: 1.5;
      white-space: pre-wrap;
      word-break: break-word;
      max-height: 360px;
      overflow: auto;
    }
    iframe.preview {
      width: 100%;
      height: calc(100vh - 155px);
      border: 1px solid var(--border);
      background: #fff;
    }
    .empty {
      color: var(--muted-fg);
      padding: 40px 20px;
      text-align: center;
      font-size: 12px;
    }
  </style>
</head>
<body>
  <nav>
    <div class="nav-left">
      <div class="brand">Harbor · ATIF</div>
      <span class="sep">/</span>
      <div class="crumb" id="crumb">trajectories</div>
    </div>
    <div class="crumb" id="nav-schema">ATIF-v1.0</div>
  </nav>

  <aside>
    <div class="aside-head">
      <span>Trajectories</span>
      <span id="run-count">0</span>
    </div>
    <div class="run-list" id="run-list"></div>
  </aside>

  <main>
    <div class="trial-header">
      <div class="trial-top">
        <div>
          <div class="trial-title" id="trial-title">Select a trajectory</div>
          <div class="metrics-bar" id="metrics-bar"></div>
        </div>
      </div>
      <div class="tab-row">
        <div class="tabs">
          <button class="tab active" id="tab-traj" onclick="setTab('traj')">Trajectory</button>
          <button class="tab" id="tab-json" onclick="setTab('json')">Raw JSON</button>
          <button class="tab" id="tab-html" onclick="setTab('html')" style="display:none;">Preview index.html</button>
        </div>
        <div class="toolbar" id="traj-toolbar">
          <button class="btn" id="expand-btn" onclick="toggleExpandAll()">Expand All</button>
        </div>
      </div>
    </div>
    <div class="scroll-area" id="scroll-area">
      <div class="empty">No trajectory selected.</div>
    </div>
  </main>

  <script>
    const PREVIEW_KEYS = ["command", "path", "file_path", "query", "url", "pattern"];
    let runs = [];
    let currentRun = null;
    let currentTraj = null;
    let currentTab = "traj";
    let allExpanded = false;

    function esc(v) {
      return String(v ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }

    function renderInline(text) {
      return esc(text)
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
        .replace(/\*([^*]+)\*/g, "<em>$1</em>")
        .replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g, '<a href="$2" target="_blank" rel="noreferrer">$1</a>');
    }

    function renderMarkdown(md) {
      const src = String(md ?? "").replace(/\r\n/g, "\n");
      const blocks = [];
      const codeBlocks = [];
      const withTokens = src.replace(/```(\w*)\n([\s\S]*?)```/g, (_, _lang, code) => {
        const idx = codeBlocks.length;
        codeBlocks.push(`<pre><code>${esc(code.replace(/\n$/, ""))}</code></pre>`);
        return `\n@@CODE_${idx}@@\n`;
      });

      const lines = withTokens.split("\n");
      let i = 0;
      while (i < lines.length) {
        const line = lines[i];
        const trimmed = line.trim();
        if (!trimmed) { i++; continue; }

        const codeMatch = trimmed.match(/^@@CODE_(\d+)@@$/);
        if (codeMatch) {
          blocks.push(codeBlocks[Number(codeMatch[1])]);
          i++;
          continue;
        }

        const heading = trimmed.match(/^(#{1,4})\s+(.*)$/);
        if (heading) {
          const lvl = heading[1].length;
          blocks.push(`<h${lvl}>${renderInline(heading[2])}</h${lvl}>`);
          i++;
          continue;
        }

        if (/^\s*[-*]\s+/.test(line)) {
          const items = [];
          while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
            items.push(`<li>${renderInline(lines[i].replace(/^\s*[-*]\s+/, ""))}</li>`);
            i++;
          }
          blocks.push(`<ul>${items.join("")}</ul>`);
          continue;
        }

        if (/^\s*\d+\.\s+/.test(line)) {
          const items = [];
          while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
            items.push(`<li>${renderInline(lines[i].replace(/^\s*\d+\.\s+/, ""))}</li>`);
            i++;
          }
          blocks.push(`<ol>${items.join("")}</ol>`);
          continue;
        }

        const para = [];
        while (
          i < lines.length &&
          lines[i].trim() &&
          !/^@@CODE_\d+@@$/.test(lines[i].trim()) &&
          !/^#{1,4}\s+/.test(lines[i].trim()) &&
          !/^\s*[-*]\s+/.test(lines[i]) &&
          !/^\s*\d+\.\s+/.test(lines[i])
        ) {
          para.push(renderInline(lines[i].trim()));
          i++;
        }
        blocks.push(`<p>${para.join("<br>")}</p>`);
      }
      return blocks.join("");
    }

    function toolPreview(tc) {
      const args = tc.arguments || {};
      const keys = [...PREVIEW_KEYS.filter(k => k in args), ...Object.keys(args).filter(k => !PREVIEW_KEYS.includes(k))];
      for (const k of keys) {
        const val = args[k];
        if (typeof val === "string" && val.trim()) {
          const flat = val.trim().replace(/\s+/g, " ");
          const short = flat.length > 90 ? flat.slice(0, 87) + "..." : flat;
          return `${k}: ${JSON.stringify(short)}`;
        }
        if (typeof val === "number" || typeof val === "boolean") return `${k}: ${val}`;
      }
      const n = Object.keys(args).length;
      return n ? `${n} args` : "";
    }

    function fmtTime(iso) {
      if (!iso) return "";
      const d = new Date(iso);
      return Number.isNaN(d.getTime()) ? iso : d.toLocaleTimeString(undefined, { hour12: false });
    }

    async function init() {
      const res = await fetch("/api/list");
      runs = await res.json();
      document.getElementById("run-count").textContent = runs.length;
      renderSidebar();
      if (runs.length) selectRun(runs[0].id);
    }

    function renderSidebar() {
      const el = document.getElementById("run-list");
      if (!runs.length) {
        el.innerHTML = `<div class="empty">No ATIF JSON files found.</div>`;
        return;
      }
      el.innerHTML = runs.map(r => `
        <button class="run-item ${currentRun && currentRun.id === r.id ? "active" : ""}" onclick="selectRun('${esc(r.id)}')">
          <div class="run-path">${esc(r.label)}</div>
          <div class="run-meta">
            <span>${esc(r.model_name)}</span>
            <span>${r.total_steps} steps</span>
            <span>${(r.prompt_tokens + r.completion_tokens).toLocaleString()} tok</span>
          </div>
        </button>
      `).join("");
    }

    async function selectRun(id) {
      currentRun = runs.find(r => r.id === id);
      allExpanded = false;
      document.getElementById("expand-btn").textContent = "Expand All";
      renderSidebar();

      const res = await fetch(`/api/trajectory?id=${encodeURIComponent(id)}`);
      currentTraj = await res.json();

      document.getElementById("crumb").textContent = id;
      document.getElementById("nav-schema").textContent = currentTraj.schema_version || "ATIF";
      document.getElementById("trial-title").textContent = currentTraj.session_id || id;

      const ag = currentTraj.agent || {};
      const m = currentTraj.final_metrics || {};
      document.getElementById("metrics-bar").innerHTML = `
        <span>AGENT <strong>${esc(ag.name || "agent")}</strong></span>
        <span>MODEL <strong>${esc(ag.model_name || "-")}</strong></span>
        <span>STEPS <strong>${m.total_steps ?? (currentTraj.steps || []).length}</strong></span>
        <span>TOKENS <strong>${(m.total_prompt_tokens ?? 0).toLocaleString()} in · ${(m.total_completion_tokens ?? 0).toLocaleString()} out</strong></span>
        <span>ELAPSED <strong>${m.elapsed_s ?? 0}s</strong></span>
      `;

      document.getElementById("tab-html").style.display = currentRun.has_html ? "inline-block" : "none";
      setTab("traj");
    }

    function setTab(tab) {
      currentTab = tab;
      document.getElementById("tab-traj").classList.toggle("active", tab === "traj");
      document.getElementById("tab-json").classList.toggle("active", tab === "json");
      document.getElementById("tab-html").classList.toggle("active", tab === "html");
      document.getElementById("traj-toolbar").style.display = tab === "traj" ? "flex" : "none";

      const area = document.getElementById("scroll-area");
      if (tab === "html") {
        area.innerHTML = `<iframe class="preview" src="/preview?id=${encodeURIComponent(currentRun.id)}"></iframe>`;
      } else if (tab === "json") {
        area.innerHTML = `<div class="timeline"><pre class="code" style="max-height:none;">${esc(JSON.stringify(currentTraj, null, 2))}</pre></div>`;
      } else {
        renderTimeline(currentTraj);
      }
    }

    function toggleBlock(el) {
      el.closest(".activity-block").classList.toggle("open");
      const open = el.closest(".activity-block").classList.contains("open");
      el.querySelector(".chevron").textContent = open ? "▴" : "▾";
    }

    function toggleExpandAll() {
      allExpanded = !allExpanded;
      document.getElementById("expand-btn").textContent = allExpanded ? "Collapse All" : "Expand All";
      document.querySelectorAll(".activity-block").forEach(b => {
        b.classList.toggle("open", allExpanded);
        const chev = b.querySelector(".chevron");
        if (chev) chev.textContent = allExpanded ? "▴" : "▾";
      });
    }

    function renderTimeline(traj) {
      const steps = traj.steps || [];
      const cards = steps.map(step => {
        const src = step.source || "agent";
        const m = step.metrics;
        const rightMeta = [
          m ? `${(m.prompt_tokens || 0).toLocaleString()} in · ${(m.completion_tokens || 0).toLocaleString()} out` : "",
          fmtTime(step.timestamp)
        ].filter(Boolean).join("  ·  ");

        const resultsByCall = {};
        for (const r of (step.observation?.results || [])) {
          resultsByCall[r.source_call_id] = r.content;
        }

        let body = "";
        if (step.message) {
          body += `<div class="step-message">${renderMarkdown(step.message)}</div>`;
        }
        if (step.tool_calls && step.tool_calls.length) {
          body += step.tool_calls.map(tc => {
            const obs = resultsByCall[tc.tool_call_id];
            const prev = toolPreview(tc);
            return `
              <div class="activity-block ${allExpanded ? "open" : ""}">
                <button class="activity-toggle" onclick="toggleBlock(this)">
                  <span class="activity-summary">
                    <span class="fn-name">${esc(tc.function_name)}</span>
                    <span class="arg-preview">${esc(prev)}</span>
                  </span>
                  <span class="chevron">${allExpanded ? "▴" : "▾"}</span>
                </button>
                <div class="activity-details">
                  <div class="detail-label">Arguments · ${esc(tc.tool_call_id)}</div>
                  <pre class="code">${esc(JSON.stringify(tc.arguments, null, 2))}</pre>
                  ${obs !== undefined ? `<div class="detail-label">Observation</div><pre class="code">${esc(obs)}</pre>` : ""}
                </div>
              </div>
            `;
          }).join("");
        }

        return `
          <section class="step-card ${esc(src)}">
            <div class="step-header">
              <div class="step-header-left">
                <span class="step-num">STEP ${step.step_id}</span>
                <span class="source-tag">${esc(src)}</span>
                ${step.model_name ? `<span>${esc(step.model_name)}</span>` : ""}
              </div>
              <div>${esc(rightMeta)}</div>
            </div>
            <div class="step-body">${body || '<div class="step-message" style="color:var(--muted-fg)">(no content)</div>'}</div>
          </section>
        `;
      }).join("");

      document.getElementById("scroll-area").innerHTML = `<div class="timeline">${cards}</div>`;
    }

    init();
  </script>
</body>
</html>
"""


def make_handler(target: Path | None):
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

        def _resolve_id(self, raw_id: str) -> Path | None:
            for p in discover_trajectories(target):
                try:
                    rel = str(p.relative_to(ROOT))
                except ValueError:
                    rel = str(p)
                if rel == raw_id or str(p) == raw_id:
                    return p
            return None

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

            if parsed.path == "/api/list":
                files = discover_trajectories(target)
                self._send_json([summarize_file(p) for p in files])
                return

            if parsed.path == "/api/trajectory":
                qs = parse_qs(parsed.query)
                raw_id = unquote(qs.get("id", [""])[0])
                path = self._resolve_id(raw_id)
                if not path:
                    self._send_json({"error": "not found"}, status=404)
                    return
                self._send_json(load_trajectory(path))
                return

            if parsed.path == "/preview":
                qs = parse_qs(parsed.query)
                raw_id = unquote(qs.get("id", [""])[0])
                path = self._resolve_id(raw_id)
                html_path = (path.parent / "index.html") if path else None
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

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Harbor-style light-mode local viewer for ATIF trajectories")
    parser.add_argument("path", nargs="?", type=Path, help="Optional trajectory JSON file or folder")
    parser.add_argument("--port", type=int, default=8787, help="Port to serve on (default: 8787)")
    args = parser.parse_args()

    files = discover_trajectories(args.path)
    print(f"Found {len(files)} ATIF trajectory file(s)")
    print(f"ATIF Trajectory Viewer running at http://127.0.0.1:{args.port} (Ctrl+C to stop)")

    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(args.path))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
