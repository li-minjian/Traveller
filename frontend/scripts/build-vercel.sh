#!/usr/bin/env bash
set -euo pipefail

if [[ "${VERCEL_ENV:-}" == production && "${TRAVELLER_DEPLOYMENT_MODE:-}" != demo ]]; then
  for name in TRAVELLER_BACKEND_URL TRAVELLER_BACKEND_AUDIENCE +    TRAVELLER_WIF_AUDIENCE TRAVELLER_CALLER_SERVICE_ACCOUNT; do
    [[ -n "${!name:-}" ]] || { echo "Production requires $name." >&2; exit 1; }
  done
  exec env VITE_DEMO_MODE=false npm run build
fi

if [[ "${TRAVELLER_DEPLOYMENT_MODE:-}" == demo ]]; then
  exec npm run build:demo
fi

exec env VITE_DEMO_MODE=false npm run build
