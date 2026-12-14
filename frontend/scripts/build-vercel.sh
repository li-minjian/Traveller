#!/usr/bin/env bash
set -euo pipefail

if [[ "${VERCEL_ENV:-}" == production && "${TRAVELLER_DEPLOYMENT_MODE:-}" != demo ]]; then
  required=(TRAVELLER_BACKEND_URL TRAVELLER_BACKEND_AUDIENCE
    TRAVELLER_WIF_AUDIENCE TRAVELLER_CALLER_SERVICE_ACCOUNT)
  for name in "${required[@]}"; do
    [[ -n "${!name:-}" ]] || { echo "Production requires $name." >&2; exit 1; }
  done
  exec env VITE_DEMO_MODE=false VITE_TRAVELLER_HOSTED=true npm run build
fi

if [[ "${TRAVELLER_DEPLOYMENT_MODE:-}" == demo ]]; then
  exec env VITE_TRAVELLER_HOSTED=false npm run build:demo
fi

exec env VITE_DEMO_MODE=false npm run build
