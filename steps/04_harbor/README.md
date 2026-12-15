# Step 04: Why Local Eval Scripts Break → Harbor

By Step 03 (`steps/03_eval_trajectories.py`), we have a working eval loop with trajectories and cost tracking.
Then three real-world walls hit immediately:

1. **Setup & teardown drift** — leftover files, installed packages, or modified environment state bleed between trials.
2. **Reward hacking / cheating** — in Step 02, our agent has a `bash` tool running on your host machine. Nothing stops a curious model from running `cat ../../grader.py` or inspecting `tasks.json` to game the checks.
3. **Scaling** — running 50 tasks × 5 trials sequentially in local folders is slow and fragile.

## How Harbor fixes this

Look at `tasks/eggs-guide/`:

- `environment/Dockerfile` builds a clean, reproducible container for every trial (zero network access via `network_mode = "no-network"`).
- `instruction.md` is the only thing handed to the agent.
- `tests/test.sh` is **not** inside the container while the agent runs. Harbor mounts and executes it only during verification, writing the final grade to `/logs/verifier/reward.txt`.

## Running the Harbor task

```bash
harbor run \
  --path steps/04_harbor/tasks/eggs-guide \
  --agent <your-agent> \
  --model gemini-4-hydrogen
```
