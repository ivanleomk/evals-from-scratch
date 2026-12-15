FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

RUN apt-get update && apt-get install -y --no-install-recommends curl build-essential git && rm -rf /var/lib/apt/lists/*
RUN uv python install 3.12 && uv tool install --python 3.12 mini-swe-agent==2.4.6 --with 'litellm<1.106' --with orjson --with fastapi
ENV PATH="/root/.local/bin:${PATH}"

WORKDIR /app

# Clean workspace — tests/ is NOT copied into the image.
# Harbor mounts tests/ only during verification so the agent cannot inspect or tamper with the grader.
CMD ["sleep", "infinity"]
