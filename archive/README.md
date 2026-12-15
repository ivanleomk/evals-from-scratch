# evals-from-scratch

Build LLM & agent evals from scratch in Python using `google-genai` (Interactions API) and a cheap model (`gemini-4-hydrogen`) so the entire walkthrough stays well under \$5.

The running example: **generating interactive websites while measuring real craft uplift** — from raw single-shot prompts, to tool-using agents, to reusable skills (Three.js), to live Chromium vision loops, to SxS arenas + Elo ratings, to fine-tuning a calibrated VLM judge, to Harbor & Kaggle Benchmarks.

## Setup

```bash
uv sync
cp .env.example .env
# Edit .env and set GEMINI_API_KEY="your-key" (or export GEMINI_API_KEY="your-key")

# Verify your Gemini API key and Interactions API connectivity
uv run python check_setup.py
```

## Notebook Curriculum (`notebooks/`)

Work through the repo step-by-step in Jupyter / VS Code (modeled after `systematically-improving-rag`):

1. [01_single_shot_and_agent.ipynb](notebooks/01_single_shot_and_agent.ipynb) — Interactions API, tool parsing, single-shot vs agent loop
2. [02_prompts_tools_and_skills.ipynb](notebooks/02_prompts_tools_and_skills.ipynb) — `v0_baseline` vs `v2_craft`, live Chromium PNG vision tool, `skills/threejs.md`
3. [03_evals_splits_and_goodhart.ipynb](notebooks/03_evals_splits_and_goodhart.ipynb) — `dev` / `test` / `val` splits, deterministic grader, Goodhart's Law
4. [04_sxs_arena_and_elo.ipynb](notebooks/04_sxs_arena_and_elo.ipynb) — SxS voting (`viewer.py`), VLM pairwise + swap check, `openskill` Elo leaderboard
5. [05_judge_calibration_and_sft.ipynb](notebooks/05_judge_calibration_and_sft.ipynb) — pointwise vs pairwise Human–VLM agreement + SFT JSONL export
6. [06_harbor_and_kaggle_scale.ipynb](notebooks/06_harbor_and_kaggle_scale.ipynb) — anti-cheating, Harbor containers, and Kaggle Benchmarks sweeps

## CLI Quick Reference

### Step 01 — Single-Shot Rollout
Send a system prompt (`prompts/v0_baseline.txt` by default) + task once and save `dist/<task>/single_shot_<prompt>_<ts>/`:
```bash
uv run python steps/01_single_shot.py --task eggs-guide
# Compare with the task-agnostic craft prompt:
uv run python steps/01_single_shot.py --task eggs-guide --system-prompt v2_craft
# Discover available tasks or system prompts:
uv run python steps/01_single_shot.py --list-tasks
uv run python steps/01_single_shot.py --list-prompts
```

### Step 02 — Agent Loop, Prompts, Skills & Live Chromium Vision
Compare scaffolds, prompts, reusable skills, and tools on the exact same task:
```bash
# Same baseline prompt, agent loop vs single-shot
uv run python steps/02_agent_loop.py --task eggs-guide --with-single-shot

# Prompt uplift (task-agnostic anti-slop craft rules)
uv run python steps/02_agent_loop.py --task eggs-guide --system-prompt prompts/v2_craft.txt

# Tool uplift (per-rollout headless Chromium returning live PNG screenshots)
uv run python steps/02_agent_loop.py --task eggs-guide --system-prompt prompts/v2_craft.txt --with-browser

# Skill uplift (Three.js 3D WebGL skill)
uv run python steps/02_agent_loop.py --task eggs-guide --system-prompt prompts/v2_craft.txt --skill skills/threejs.md --with-browser
```

### Prebuilt Trajectory Viewer, SxS Voting & OSS Elo Leaderboard
Inspect trajectories (including inline Chromium screenshots), cast human SxS votes (`votes.jsonl`), and compute an Arena Elo leaderboard via `openskill` (Plackett-Luce):
```bash
uv run python viewer.py
uv run python elo.py
# Or run position-bias-checked VLM pairwise voting across rollouts:
uv run python elo.py --auto-vote --swap-check dist/eggs-guide/... dist/eggs-guide/...
```

### Step 03 — Scripted Eval Runner & Deterministic Grader
Run all prompts in `tasks.json` and score with [grader.py](grader.py) (and see why passing a regex grader ≠ good visual craft):
```bash
uv run python steps/03_eval_trajectories.py
```

### Step 04 — Setup/Teardown & Anti-Cheating → Harbor
Containerized setup/teardown and post-run verification in [steps/04_harbor](steps/04_harbor).

### Step 05 — VLM Judge Calibration & Fine-Tuning Dataset Export
Measure Human vs VLM pairwise agreement and export `judge_sft_pairwise.jsonl` + `judge_sft_pointwise.jsonl` to align a custom VLM critic:
```bash
uv run python steps/05_judge_calibration.py
```

### Step 06 — Scaling, Arenas & Kaggle Benchmarks
See [steps/06_kaggle/README.md](steps/06_kaggle/README.md) and [steps/06_kaggle/dataset.toml](steps/06_kaggle/dataset.toml) for scaling across `gemini-4-hydrogen`, `gemini-4-neon`, and `gemini-3.8-flash` on Kaggle Benchmarks via Harbor.
