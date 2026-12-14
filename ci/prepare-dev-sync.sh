#!/usr/bin/env bash
set -euo pipefail

# The protected main branch is now the sole deployment source.
echo "DEV sync PRs are retired. Merge reviewed changes to main; its successful push CI deploys automatically." >&2
exit 1
