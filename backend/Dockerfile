# Dream — bundled toolchain image.
# Ships the runtimes + CLI tools the agents' run_command / api-recon scripts need, so the
# worker's "hands" work out of the box AND the whole system runs isolated in a container.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DEBIAN_FRONTEND=noninteractive

# --- system + recon toolchain (apt). No browser/Node: api-recon runs static Python
#     scripts + curl through the proxy (a headless browser phones home to CDNs and fails
#     TLS through the MITM proxy — see skills/api-recon/SKILL.md). ---
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl wget git jq unzip ripgrep \
        dnsutils iputils-ping netcat-openbsd whois nmap \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# --- Python deps (Dream + optional mitmproxy/checkpointer/ddgs). The api-recon scripts use
#     only the stdlib; requests is added for ad-hoc scripts the agent may write. ---
COPY requirements.txt ./
RUN pip install -r requirements.txt && pip install requests

# --- application ---
COPY . /app

# Artifacts/proxy CA live inside the container.
ENV DREAM_WORKDIR=/app/dream-work \
    DREAM_PROXY_CONFDIR=/app/dream-proxy

# Default command prints usage; run a task with:
#   docker compose run --rm dream python -m dream.main --goal "..."
ENTRYPOINT ["python", "/app/docker_entrypoint.py"]
CMD ["python", "-m", "dream.main", "--help"]
