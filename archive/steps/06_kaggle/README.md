# Step 06: Scaling, Arenas & Running on Kaggle Benchmarks (`kb`)

By Step 05, we have the full local eval stack:
- **Rollouts** (`01_single_shot.py` → `02_agent_loop.py` with tools, skills like `skills/threejs.md`, and live Chromium vision)
- **Dataset Splits** (`dev` / `test` / `val` in `tasks.json`)
- **Human & VLM SxS Arena** (`viewer.py` → `votes.jsonl` → `elo.py` via `openskill`)
- **Autorater Calibration & SFT Export** (`05_judge_calibration.py`)

## Real `kaggle-benchmarks-kit` (`kb`) Workflow

Install and authenticate the real `kb` CLI from `Kaggle/kaggle-benchmarks-kit`:

```bash
uv tool install git+https://github.com/Kaggle/kaggle-benchmarks-kit.git
kb auth login          # enter KGAT_... token from https://www.kaggle.com/settings
kb auth status
```

Our Harbor suite lives in [steps/04_harbor](file:///Users/ivanleo/Documents/coding/evals-from-scratch/steps/04_harbor) (`dataset-metadata.json`, `config.toml`, `tasks/eggs-guide/` with `environment_mode = "separate"`, `network_mode = "allowlist"` including `mp-staging.kaggle.net`, and an oracle `solution/solve.sh`):

```bash
# 1. Verify candidates (gemini-4-hydrogen:high, gemini-4-neon:high, gemini-3.8-flash:high) against Kaggle's registry
kb config show steps/04_harbor/config.toml

# 2. Lint the Harbor suite (checks resource caps, separate verifier, network allowlist, slugs)
kb dataset lint steps/04_harbor

# 3. Dry-run push before uploading to Kaggle
kb dataset push --config steps/04_harbor/config.toml --split dev --dry-run

# 4. Push the dev split dataset and schedule runs on Kaggle
kb dataset push --config steps/04_harbor/config.toml --split dev
kb task run --config steps/04_harbor/config.toml --split dev
```

Once runs complete on Kaggle, download or inspect trajectories and feed rendered outputs back into `viewer.py` and `elo.py` (`openskill` Plackett-Luce) to compare `gemini-4-hydrogen`, `gemini-4-neon`, and `gemini-3.8-flash` on the same arena leaderboard.
