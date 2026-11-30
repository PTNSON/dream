# Dream — bundled toolchain image (Kali-based).
# Ships the runtimes + the full web-pentest CLI toolchain the agents invoke directly
# through run_command, so the worker's "hands" work out of the box with NO MCP wrapper
# and NO separate pentest containers. The browser (Playwright) stays as-is.
#
# Base is kalilinux/kali-rolling because the pentest CLIs (ffuf, nuclei, dalfox, katana,
# httpx, whatweb, nikto, sqlmap, arjun, wafw00f, dirb, testssl) ship in Kali's apt repos;
# the exact install recipe below is the one the standalone pentest image already built.
FROM node:22-bookworm-slim AS browser-dependencies
WORKDIR /opt/dream-browser
COPY browser/package.json browser/package-lock.json ./
RUN npm ci --omit=dev --ignore-scripts --no-audit --no-fund

# Go-built tools are compiled in their own stage (same Kali base, so glibc matches) and only
# the binaries are copied into the runtime image: the Go toolchain, gcc and headers (~340 MB)
# are build-time only and never used by agents at runtime.
FROM kalilinux/kali-rolling AS go-tools
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates git golang-go gcc libc6-dev libtree-sitter-dev \
    && rm -rf /var/lib/apt/lists/*
# jsluice needs cgo + tree-sitter headers; nomore403 builds from source (no upstream binary).
RUN go install github.com/dwisiswant0/crlfuzz/cmd/crlfuzz@latest \
    && go install github.com/assetnote/kiterunner/cmd/kiterunner@latest \
    && CGO_ENABLED=1 go install github.com/BishopFox/jsluice/cmd/jsluice@latest \
    && git clone --depth 1 https://github.com/devploit/nomore403 /src/nomore403 \
    && cd /src/nomore403 && go build -o /root/go/bin/nomore403 . \
    && mkdir -p /out \
    && cp /root/go/bin/crlfuzz /root/go/bin/jsluice /root/go/bin/nomore403 /out/ \
    && cp /root/go/bin/kiterunner /out/kr

FROM kalilinux/kali-rolling

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DEBIAN_FRONTEND=noninteractive

# --- system + python + web-pentest toolchain (apt) ---
# `python-is-python3` gives /usr/bin/python so the ENTRYPOINT below works unchanged.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl wget git jq unzip ripgrep \
        dnsutils iputils-ping netcat-openbsd whois nmap \
        python3 python3-pip python-is-python3 \
        ffuf nuclei sqlmap nikto katana httpx-toolkit dalfox arjun wafw00f dirb \
        whatweb testssl.sh \
    && rm -rf /var/lib/apt/lists/*

# Go-built tools (crlfuzz, kr, jsluice, nomore403) compiled in the go-tools stage.
COPY --from=go-tools /out/ /usr/local/bin/

# Single-file tools from git; no packaged binaries upstream.
RUN git clone --depth 1 https://github.com/defparam/smuggler /opt/smuggler \
    && ln -s /opt/smuggler/smuggler.py /usr/local/bin/smuggler \
    && git clone --depth 1 https://github.com/devanshbatham/OpenRedireX /opt/openredirex \
    && ln -s /opt/openredirex/openredirex.py /usr/local/bin/OpenRedireX \
    && git clone --depth 1 https://github.com/s0md3v/Corsy /opt/corsy \
    && ln -s /opt/corsy/corsy.py /usr/local/bin/corsy \
    && git clone --depth 1 https://github.com/vladko312/SSTImap /opt/sstimap \
    && git clone --depth 1 https://github.com/devploit/nomore403 /opt/nomore403 \
    && chmod +x /opt/smuggler/smuggler.py /opt/openredirex/openredirex.py /opt/corsy/corsy.py

# jwt_tool has no reliable Kali package; install upstream and expose the binary.
RUN git clone --depth 1 https://github.com/ticarpi/jwt_tool /opt/jwt_tool \
    && chmod +x /opt/jwt_tool/jwt_tool.py \
    && ln -s /opt/jwt_tool/jwt_tool.py /usr/local/bin/jwt_tool

# Lean wordlist set from SecLists (the full seclists package is ~1GB).
RUN mkdir -p /usr/share/wordlists/dirb /usr/share/wordlists/seclists \
    && curl -fsSL -o /usr/share/wordlists/dirb/common.txt \
        https://raw.githubusercontent.com/danielmiessler/SecLists/master/Discovery/Web-Content/common.txt \
    && curl -fsSL -o /usr/share/wordlists/seclists/directories.txt \
        https://raw.githubusercontent.com/danielmiessler/SecLists/master/Discovery/Web-Content/raft-medium-directories.txt \
    && curl -fsSL -o /usr/share/wordlists/seclists/words.txt \
        https://raw.githubusercontent.com/danielmiessler/SecLists/master/Discovery/Web-Content/raft-medium-words.txt \
    && curl -fsSL -o /usr/share/wordlists/seclists/api-endpoints.txt \
        https://raw.githubusercontent.com/danielmiessler/SecLists/master/Discovery/Web-Content/api/api-endpoints.txt \
    && curl -fsSL -o /usr/share/wordlists/seclists/parameters.txt \
        https://raw.githubusercontent.com/danielmiessler/SecLists/master/Discovery/Web-Content/burp-parameter-names.txt \
    && mkdir -p /usr/share/wordlists/kiterunner \
    && curl -fsSL -o /tmp/routes-small.kite.tar.gz \
        https://wordlists-cdn.assetnote.io/data/kiterunner/routes-small.kite.tar.gz \
    && tar -xzf /tmp/routes-small.kite.tar.gz -C /usr/share/wordlists/kiterunner \
    && rm /tmp/routes-small.kite.tar.gz

WORKDIR /app

# Node runtime + browser deps copied from the Debian stage (glibc-compatible with Kali);
# Chromium is downloaded at build time, never by an agent.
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

# --- Python deps. Kali's system Python is externally managed (PEP 668), so pip needs
#     --break-system-packages. Dream deps come first; the pentest CLIs implemented in
#     Python (xsstrike, clairvoyance, sstimap) and their shared libs come second. ---
COPY requirements.txt ./
RUN pip3 install --break-system-packages -r requirements.txt \
    && pip3 install --break-system-packages requests \
       xsstrike clairvoyance tldextract faker urllib3 mechanize html5lib pycryptodome \
    && printf '#!/bin/sh\nexec python3 /opt/sstimap/sstimap.py "$@"\n' > /usr/local/bin/sstimap \
    && chmod +x /usr/local/bin/sstimap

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
