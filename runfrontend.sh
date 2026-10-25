#!/usr/bin/env bash
# One command to launch the Dream web dashboard: DB + API (docker) + frontend (Next.js).
#   ./runfrontend.sh   (from the repo root)
# Ctrl+C stops the UI; `docker compose stop db api` stops the backend.
set -e
cd "$(dirname "$0")"

echo "[1/2] Starting DB + API (docker)..."
if ! docker compose up -d db api; then
  echo ">> Could not start docker services. Is Docker running?"
  exit 1
fi

echo "[2/2] Starting web UI at http://localhost:8386  (Ctrl+C to stop)"
cd frontend
[ -d node_modules ] || { echo "Installing frontend deps (first run)..."; npm install; }
npm run dev
