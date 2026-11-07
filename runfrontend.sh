#!/usr/bin/env bash
# Start the production UI, API and database; requires Docker Engine + Compose v2+.
set -euo pipefail
cd "$(dirname "$0")"
docker compose up -d --build --wait --wait-timeout 180
echo "Dream is ready. Open the web port (default: http://localhost:8386)."
echo "Stop: docker compose stop"
