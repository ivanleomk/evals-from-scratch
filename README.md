# evals-from-scratch

Learn how to build LLM & agent evals from scratch in Python using `google-genai` (Interactions API).

The running example: **generating interactive single-page websites (`index.html`)** — starting from raw API calls, moving to a tool-using coding agent, and scaling to multi-prompt rollouts and systematic evals.

## Setup

```bash
uv sync
cp .env.example .env
```

Open `.env` and add your Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey):

```env
GEMINI_API_KEY="your-gemini-api-key"
```

## Notebooks

1. [notebooks/01_getting_started.ipynb](notebooks/01_getting_started.ipynb) — Verify setup, learn the Gemini Interactions API (`steps`, thinking config, server-side state, tool calling, multimodal inputs), and generate your first single-shot `index.html`.
2. [notebooks/02_first_agent.ipynb](notebooks/02_first_agent.ipynb) — Build a minimal coding agent (`read_file`, `write_file`, `bash`), design & log **ATIF** trajectories, and generate your first agentic `index.html`.
3. [notebooks/03_improving_our_agent.ipynb](notebooks/03_improving_our_agent.ipynb) — Improve the agent step-by-step: a **Notion-style UI** system prompt (`prompts/notion.txt`), a persistent headless Chrome session (`browser_open` / `browser_click` / `browser_drag`), multimodal `read_file`, and reusable Agent Skills (`skills/web-accessibility/SKILL.md`).
4. [notebooks/04_sxs_elo_and_judges.ipynb](notebooks/04_sxs_elo_and_judges.ipynb) — Blind Side-by-Side (SxS) voting (`tools/sxs_viewer.py`), `openskill` Elo leaderboards, **Gemini Decisions API** (`gemini-decision-1`) pairwise judge with swap check, and turning linters + decision models into a `get_feedback` agent tool.

## Hermetic Environments & Kaggle Benchmarks (`harbor/`)

See [harbor/README.md](harbor/README.md) for packaging tasks into hermetic Docker containers with Harbor (`harbor/tasks/eggs-guide/`) and scaling sweeps on **Kaggle Benchmarks** (`kb`).

For a full end-to-end curriculum reference skill covering everything in this repo, see [skills/evals-from-scratch/SKILL.md](skills/evals-from-scratch/SKILL.md).

## Running Rollouts

Generate `index.html` completions across all 5 tasks in [prompts.json](prompts.json):

```bash
# Single-shot rollouts
uv run python scripts/run_rollouts.py --mode single_shot

# Agent rollouts
uv run python scripts/run_rollouts.py --mode agent

# Baseline agent vs Notion + Chrome vision agent on gemini-4-hydrogen
uv run python scripts/run_rollouts.py --mode agent --model gemini-4-hydrogen --system-prompt baseline --config-name baseline_hydrogen
uv run python scripts/run_rollouts.py --mode agent --model gemini-4-hydrogen --system-prompt notion --with-browser --config-name notion_hydrogen
```

Outputs (`index.html` + ATIF `trajectory.json`) are saved under `rollouts/<model_config>/<prompt_id>/`.

## Trajectory & Side-by-Side (SxS) Viewers

Inspect any saved ATIF trajectory (and preview its `index.html` when present):

```bash
uv run python tools/trajectory_viewer.py
# Or point at a specific file or folder:
uv run python tools/trajectory_viewer.py trajectories/sample.json
```

Compare any two rollout configs side-by-side (with Blind Mode and `votes.jsonl` voting):

```bash
uv run python tools/sxs_viewer.py
```
