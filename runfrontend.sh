#!/usr/bin/env bash
# Start the production UI, API and database; requires Docker Engine + Compose v2+.
set -euo pipefail
cd "$(dirname "$0")"
action="${1:-start}"
case "$action" in
  start) docker compose up -d --wait --wait-timeout 180 ;;
  --build) docker compose up -d --build --wait --wait-timeout 180 ;;
  --status) docker compose ps; exit ;;
  --logs) docker compose logs --follow --tail=100 api web; exit ;;
  --stop) docker compose stop; exit ;;
  --verify|--verify-browser)
    cleanup_verify() {
      docker compose --profile verify stop verify-db
      docker compose --profile verify rm -f verify-db
    }
    trap cleanup_verify EXIT
    if [ "$action" = "--verify-browser" ]; then
      docker compose --profile verify run --build --rm verify --browser
    else
      docker compose --profile verify run --build --rm verify
    fi
    exit ;;
  *) echo "Usage: bash runfrontend.sh [--build|--status|--logs|--stop|--verify|--verify-browser]" >&2; exit 2 ;;
esac
echo "Dream is ready. Open the web port (default: http://localhost:8386)."
echo "Stop: docker compose stop"

# A Docker daemon managed by systemd alone does not keep a WSL distro alive.
# Keep this launcher in the foreground while using WSL; do not add another daemon.
if [ -n "${WSL_DISTRO_NAME:-}" ]; then
  echo "WSL: keep this terminal open while Dream runs. Use another terminal to stop it."
  docker compose logs --follow --tail=20 api web
fi
