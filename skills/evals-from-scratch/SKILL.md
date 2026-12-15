---
name: evals-from-scratch
description: End-to-end curriculum guide for evals-from-scratch — from raw Gemini Interactions API calls and coding agents with ATIF trajectories, to persistent Chrome verification, blind SxS + Elo, the Gemini Decisions API, and hermetic Harbor / Kaggle Benchmarks runs.
---

# Evals From Scratch — Curriculum & Reference Skill

This skill walks through the entire `evals-from-scratch` progression: taking a simple single-shot website generator (`index.html`) all the way to a tool-using coding agent, structured **ATIF** trajectories, blind **Side-by-Side (SxS) + Elo** arenas, **Gemini Decisions API** judges, and **hermetic Harbor / Kaggle Benchmarks** sweeps.

## Repository Map

| Path | Role |
|------|------|
| `notebooks/01_getting_started.ipynb` | API setup, Gemini Interactions API (`steps`, thinking, server-side state, tools, multimodal), first single-shot `index.html` |
| `notebooks/02_first_agent.ipynb` | Minimal `while True` coding agent (`read_file`, `write_file`, `bash`), designing & logging **ATIF** `trajectory.json` |
| `notebooks/03_improving_our_agent.ipynb` | Notion-style system prompt (`prompts/notion.txt`), persistent headless Chrome (`browser_open`/`browser_click`/`browser_drag`), multimodal `read_file`, reusable skills |
| `notebooks/04_sxs_elo_and_judges.ipynb` | Blind SxS voting, standard Elo (`K = 32`), **Gemini Decisions API** (`gemini-decision-1`) `choice`/`score` + swap check, `get_feedback` tool, Goodhart's Law |
| `prompts.json` | 5 interactive website tasks (`eggs-guide`, `pourover-timer`, `contrast-checker`, `synth-sequencer`, `camera-exposure`) |
| `prompts/` | System prompts (`baseline.txt`, `notion.txt`) |
| `skills/` | Reusable Agent Skills (`web-accessibility/SKILL.md`, `evals-from-scratch/SKILL.md`) |
| `scripts/run_rollouts.py` | Batch rollout runner saving `index.html` + ATIF `trajectory.json` under `rollouts/<config>/<task_id>/` |
| `tools/trajectory_viewer.py` | Harbor-style light-mode ATIF trajectory & `index.html` viewer (`http://127.0.0.1:8787`) |
| `tools/sxs_viewer.py` | Harbor-style light-mode Side-by-Side viewer matched by prompt hash, Blind Mode, and `votes.jsonl` (`http://127.0.0.1:8788`) |
| `harbor/` | Hermetic Docker task (`tasks/eggs-guide/`) + `config.toml` for local Harbor runs and Kaggle Benchmarks (`kb`) |

---

## Learning Path

### 1. Setup & the Gemini Interactions API (`01_getting_started.ipynb`)
- **Verify setup fast**: load `GEMINI_API_KEY` from `.env` via `python-dotenv` and check access in ~0.2s (0 tokens) with `client.models.list()`.
- **Interactions API (`client.interactions.create`)**:
  - Returns a stateful `Interaction` with `id`, `status` (`"completed"` | `"requires_action"`), `steps` (`ThoughtStep`, `ModelOutputStep`, `FunctionCallStep`), `output_text`, and `usage`.
  - **Server-side state (`previous_interaction_id`)**: chains multi-turn conversations without rebuilding a client-side `messages` array — preventing accidental prefix/KV cache busting and keeping every turn forkable.
  - **Tool calling**: pass JSON Schema `tools=[...]`; when `status == "requires_action"`, execute the local function for each `FunctionCallStep` and return `{"type": "function_result", "call_id": call.id, "name": call.name, "result": ...}` with `previous_interaction_id`.
  - **Multimodal inputs**: pass `[{"type": "text", ...}, {"type": "image", "data": b64, "mime_type": "image/png"}]`.
- **First baseline**: generate a standalone `index.html`, inspect the raw completion, extract the `html` fence, and preview it inline with a sandboxed `<iframe srcdoc="...">`.

### 2. First Coding Agent & ATIF Trajectories (`02_first_agent.ipynb`)
- **What an agent is**: a `while True` loop around `client.interactions.create(...)` with `previous_interaction_id`, stopping when the model stops emitting `FunctionCallStep`s (or hits an optional `max_turns` cap).
- **Minimal toolset**: workspace-scoped `read_file`, `write_file`, and `bash`.
- **Why trajectories matter**: grading only the final output hides *how* the agent behaved (wasted turns, failed commands, mutating `.venv` with `ensurepip`).
- **ATIF (`ATIF-v1.0`)**: structure every run as `Trajectory(schema_version, session_id, agent, steps, final_metrics)` where each `Step` captures `source` (`"user"` | `"agent"`), `message`, `tool_calls`, `observation.results`, and per-step `metrics`.
- **Inspect visually**: run `uv run python tools/trajectory_viewer.py` (`http://127.0.0.1:8787`) to browse ATIF trajectories and preview `index.html`.

### 3. Improving the Agent One Change at a Time (`03_improving_our_agent.ipynb`)
- **System prompt steering**: compare `prompts/baseline.txt` against `prompts/notion.txt` (crisp light-mode Notion document aesthetic).
- **Persistent headless Chrome (`BrowserSession`)**: keep one Chrome tab alive across the whole rollout via Playwright (`channel="chrome"` with bundled Chromium fallback) and expose:
  - `browser_open(url, viewport)` — open any `https://...` URL or local workspace file (`index.html`)
  - `browser_click(selector)` — click buttons/tabs/presets
  - `browser_drag(selector, dx, dy)` — drag sliders/handles
  - Every action returns DOM metrics, console errors, horizontal overflow, and a **live PNG screenshot** inside `function_result`.
- **Multimodal `read_file`**: detects `.png`/`.jpg`/`.webp`/`.gif` and returns base64 image payloads so the agent can inspect any saved image.
- **Reusable Agent Skills**: package domain checklists in `skills/<name>/SKILL.md` (YAML frontmatter + concise markdown, e.g. `skills/web-accessibility/SKILL.md`) and inject them without touching the agent loop.
- **Batch rollouts**:
  ```bash
  uv run python scripts/run_rollouts.py --mode agent --model gemini-4-hydrogen --system-prompt baseline --config-name baseline_hydrogen
  uv run python scripts/run_rollouts.py --mode agent --model gemini-4-hydrogen --system-prompt notion --with-browser --config-name notion_hydrogen
  ```

### 4. Blind SxS Voting, Elo & the Gemini Decisions API (`04_sxs_elo_and_judges.ipynb`)
- **Blind Side-by-Side (SxS)**: run `uv run python tools/sxs_viewer.py` (`http://127.0.0.1:8788`). Rollouts are automatically grouped by **prompt hash** (`sha256(steps[0].message)[:8]`). Turn **Blind: On** to randomize sides and record unbiased votes in `votes.jsonl`.
- **Standard Elo (`K = 32`, start `1000`)**:
  - `expected_a = 1 / (1 + 10 ** ((rb - ra) / 400))`
  - `delta = K * (score_a - expected_a)` (±16 points per win for equal players — clean, interpretable, scales to 3+ configs).
- **Gemini Decisions API (`client.decisions.create(api_version="v1beta", model="gemini-decision-1")`)**:
  - Evaluates structured questions against a shared text/image prefix with **0 output tokens** and calibrated probabilities:
    - `type: "choice"` (`criteria: dict[str, str]`) → `ChoiceAnswer(choice, confidence, probabilities)`
    - `type: "score"` (`criteria: list[str]` ordered worst → best) → `ScoreAnswer(score, most_likely_level, variance, legend, probabilities)` where `score` is the probability-weighted expected value.
  - **Position-bias swap check**: judge both `(A, B)` and `(B, A)`; only count a winner if both orders agree, otherwise record a `tie`.
- **Evals as agent tools (`get_feedback`) & Goodhart's Law**: combine a deterministic HTML linter + batch Decisions API rubric into an agent tool — while keeping held-out prompts and blind human SxS as ground truth so the model doesn't overfit to the judge.

### 5. Hermetic Environments with Harbor & Scaling on Kaggle Benchmarks (`harbor/`)
- **Why containers**: eliminates environment drift, prevents reward hacking (`tests/test.sh` is never mounted while the agent runs; `environment_mode = "separate"`), and makes trials reproducible.
- **Harbor task anatomy (`harbor/tasks/eggs-guide/`)**:
  - `environment/Dockerfile` — clean pinned container
  - `instruction.md` — sole prompt handed to the agent
  - `tests/test.sh` — post-run verifier writing `/logs/verifier/reward.txt`
  - `solution/solve.sh` — oracle solution proving the grader passes (and illustrating why deterministic checks are a floor, not a ceiling)
  - `task.toml` — CPU/RAM/timeout/network caps and `artifacts = ["/app/index.html"]`
- **Scale on Kaggle Benchmarks (`kb`)**:
  ```bash
  kb config show harbor/config.toml
  kb dataset lint harbor
  kb dataset push --config harbor/config.toml --split dev
  kb task run --config harbor/config.toml --split dev
  ```
- Download the resulting ATIF trajectories and `/app/index.html` artifacts and feed them straight back into `tools/sxs_viewer.py` and Elo arenas.
