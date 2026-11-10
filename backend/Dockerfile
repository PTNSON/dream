# Dream — bundled toolchain image.
# Ships the runtimes + CLI tools the agents' run_command / api-recon scripts need, so the
# worker's "hands" work out of the box AND the whole system runs isolated in a container.
FROM node:22-bookworm-slim AS browser-dependencies
WORKDIR /opt/dream-browser
COPY browser/package.json browser/package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts --no-audit --no-fund

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DEBIAN_FRONTEND=noninteractive

# --- system + recon toolchain (apt) ---
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl wget git jq unzip ripgrep \
        dnsutils iputils-ping netcat-openbsd whois nmap \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Pinned MCP/CLI/test packages; Chromium is downloaded at build time, never by an agent.
COPY --from=browser-dependencies /usr/local/bin/node /usr/local/bin/node
COPY --from=browser-dependencies /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
COPY --from=browser-dependencies /opt/dream-browser /opt/dream-browser
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright NODE_PATH=/opt/dream-browser/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    && node /opt/dream-browser/node_modules/playwright/cli.js install --with-deps chromium \
    && ln -s /opt/dream-browser/node_modules/@playwright/mcp/cli.js /usr/local/bin/playwright-mcp \
    && ln -s /opt/dream-browser/node_modules/playwright/cli.js /usr/local/bin/playwright \
    && rm -rf /var/lib/apt/lists/*

# --- Python deps (Dream + optional mitmproxy/checkpointer/ddgs). The api-recon scripts use
#     only the stdlib; requests is added for ad-hoc scripts the agent may write. ---
COPY requirements.txt ./
RUN pip install -r requirements.txt && pip install requests

COPY browser/playwright-cli.cjs /opt/dream-browser/playwright-cli.cjs
RUN ln -s /opt/dream-browser/playwright-cli.cjs /usr/local/bin/playwright-cli \
    && chmod +x /opt/dream-browser/playwright-cli.cjs

# --- application ---
COPY . /app

# Artifacts/proxy CA live inside the container.
ENV DREAM_WORKDIR=/app/dream-work \
    DREAM_PROXY_CONFDIR=/app/dream-proxy

# Default command prints usage; run a task with:
#   docker compose run --rm dream python -m dream.main --goal "..."
ENTRYPOINT ["python", "/app/docker_entrypoint.py"]
CMD ["python", "-m", "dream.main", "--help"]
