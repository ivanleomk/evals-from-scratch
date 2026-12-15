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

## Running Rollouts

Generate `index.html` completions across all 5 tasks in [prompts.json](prompts.json):

```bash
# Single-shot rollouts
uv run python scripts/run_rollouts.py --mode single_shot

# Agent rollouts
uv run python scripts/run_rollouts.py --mode agent

# Override model or run a subset of prompts
uv run python scripts/run_rollouts.py --mode agent --model gemini-4-hydrogen --ids eggs-guide pourover-timer
```

Outputs (`index.html` + ATIF `trajectory.json`) are saved under `rollouts/<model_config>/<prompt_id>/`.

## Trajectory Viewer

Inspect any saved ATIF trajectory (and preview its `index.html` when present):

```bash
uv run python tools/trajectory_viewer.py
# Or point at a specific file or folder:
uv run python tools/trajectory_viewer.py trajectories/sample.json
```
