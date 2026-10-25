# Dream — bundled toolchain image.
# Ships the runtimes + CLI tools the agents' run_command / api-recon scripts need, so the
# worker's "hands" work out of the box AND the whole system runs isolated in a container.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DEBIAN_FRONTEND=noninteractive

# --- system + recon toolchain (apt) + Node 20 (for api-recon's headless harvester) ---
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl wget git jq unzip ripgrep \
        dnsutils iputils-ping netcat-openbsd whois nmap \
        chromium \
    && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

# puppeteer-core (runtime_harvest.js) should use the apt chromium, not download its own.
ENV PUPPETEER_EXECUTABLE_PATH=/usr/bin/chromium \
    PUPPETEER_SKIP_DOWNLOAD=1

WORKDIR /app

# --- Python deps (Dream + optional mitmproxy/checkpointer/ddgs). The api-recon scripts use
#     only the stdlib; requests is added for ad-hoc scripts the agent may write. ---
COPY requirements.txt ./
RUN pip install -r requirements.txt && pip install requests

# --- api-recon Node deps (optional headless harvester); tolerate offline build ---
COPY skills/api-recon/scripts/package*.json /app/skills/api-recon/scripts/
RUN cd /app/skills/api-recon/scripts && (npm install --omit=dev || echo "npm deps skipped")

# --- application ---
COPY . /app

# Artifacts/proxy CA live inside the container.
ENV DREAM_WORKDIR=/app/dream-work \
    DREAM_PROXY_CONFDIR=/app/dream-proxy

# Default command prints usage; run a task with:
#   docker compose run --rm dream python -m dream.main --goal "..."
CMD ["python", "-m", "dream.main", "--help"]
