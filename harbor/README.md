# Hermetic Evals with Harbor & Kaggle Benchmarks

Once local rollouts and SxS judges work, three production walls appear immediately:

1. **Environment drift** — installed packages, temp files, or mutated `.venv` state leak across trials (remember Notebook 02 when the agent ran `ensurepip` on `.venv`!).
2. **Reward hacking** — an agent with `bash` on your host machine can read grading scripts, prompts, or sibling rollouts unless isolated.
3. **Scaling** — running dozens of tasks × multiple models locally is slow and non-reproducible.

## How Harbor Solves This (`harbor/tasks/eggs-guide/`)

- `environment/Dockerfile` — builds a clean, hermetic container per trial with pinned dependencies.
- `instruction.md` — the *only* prompt handed to the agent inside the container.
- `tests/test.sh` — **never** mounted while the agent runs; Harbor mounts and executes it only during post-run verification, writing the final score to `/logs/verifier/reward.txt`.
- `solution/solve.sh` — oracle reference solution used to verify the task and grader pass before running models.
- `config.toml` & `dataset-metadata.json` — suite configuration for both local Harbor runs and Kaggle Benchmarks.

## Running Locally with Harbor

```bash
harbor run \
  --path harbor/tasks/eggs-guide \
  --agent <your-agent> \
  --model gemini-4-hydrogen
```

## Scaling on Kaggle Benchmarks (`kb`)

Install and authenticate the `kaggle-benchmarks-kit` (`kb`) CLI:

```bash
uv tool install git+https://github.com/Kaggle/kaggle-benchmarks-kit.git
kb auth login          # KGAT_... token from https://www.kaggle.com/settings
kb auth status
```

Inspect, lint, push, and schedule runs across `gemini-4-hydrogen`, `gemini-4-neon`, and `gemini-3.8-flash`:

```bash
# 1. Inspect candidate models & config
kb config show harbor/config.toml

# 2. Lint the Harbor suite (resource caps, separate verifier, network allowlist)
kb dataset lint harbor

# 3. Dry-run push before uploading
kb dataset push --config harbor/config.toml --split dev --dry-run

# 4. Push the dev split and run on Kaggle Benchmarks
kb dataset push --config harbor/config.toml --split dev
kb task run --config harbor/config.toml --split dev
```
