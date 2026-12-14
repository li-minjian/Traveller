#!/usr/bin/env bash
set -euo pipefail

: "${GITHUB_SHA:?}" "${GITHUB_STEP_SUMMARY:?}" "${PROJECT_ID:?}" "${REGION:?}" "${SOURCE_LINK:?}"
: "${EXECUTION_ACCOUNT:?}" "${DB_HOST:?}" "${MIGRATION_DB_HOST:?}" "${DB_USER:?}" "${DB_NAME:?}" "${BACKEND_HOST:?}"
[[ "$GITHUB_SHA" =~ ^[0-9a-f]{40}$ ]] || exit 1
checked_out_sha=$(git rev-parse HEAD)
tracked_changes=$(git status --porcelain --untracked-files=no)
if [[ "$checked_out_sha" != "$GITHUB_SHA" || -n "$tracked_changes" ]]; then
  echo "The release requires a clean checkout of the reviewed SHA." >&2
  exit 1
fi
[[ "$SOURCE_LINK" == "projects/$PROJECT_ID/locations/$REGION/connections/"*/gitRepositoryLinks/* ]] || exit 1
[[ "$EXECUTION_ACCOUNT" == "traveller-ci@$PROJECT_ID.iam.gserviceaccount.com" ]] || exit 1
for value in "$DB_HOST" "$MIGRATION_DB_HOST" "$DB_USER" "$DB_NAME" "$BACKEND_HOST"; do
  [[ "$value" =~ ^[a-zA-Z0-9_.,-]+$ ]] || exit 1
done

source deploy/validate-dev-llm.sh
source deploy/validate-dev-flight.sh
source deploy/validate-dev-places.sh
source deploy/validate-dev-mcp.sh
source deploy/validate-dev-public.sh

target=(--project="$PROJECT_ID" --region="$REGION")
build_account="projects/$PROJECT_ID/serviceAccounts/$EXECUTION_ACCOUNT"
build_id=$(gcloud builds submit "$SOURCE_LINK" "${target[@]}" \
  --revision="$GITHUB_SHA" --config=cloudbuild.yaml \
  --service-account="$build_account" \
  --substitutions="^|^COMMIT_SHA=$GITHUB_SHA|_DEPLOY_DEV=true|_DB_HOST=$DB_HOST|_MIGRATION_DB_HOST=$MIGRATION_DB_HOST|_DB_USER=$DB_USER|_DB_NAME=$DB_NAME|_BACKEND_HOST=$BACKEND_HOST|_LLM_PROVIDER=$LLM_PROVIDER|_LLM_MODEL=$LLM_MODEL|_FLIGHT_PROVIDER=$FLIGHT_PROVIDER|_TRAVELPAYOUTS_TOKEN_SECRET_REF=$TRAVELPAYOUTS_TOKEN_SECRET_REF|_PLACES_PROVIDER=$PLACES_PROVIDER|_MCP_ENABLED=$MCP_ENABLED|_AGENT_MODE=$AGENT_MODE|_PUBLIC_ACCESS=$PUBLIC_ACCESS|_EXTERNAL_PROVIDERS_DISABLED=$EXTERNAL_PROVIDERS_DISABLED" \
  --async --quiet --format='value(id)')
[[ "$build_id" =~ ^[0-9a-f-]{36}$ ]] || exit 1
printf 'Release commit `%s`, Cloud Build `%s` (%s).\n' "$GITHUB_SHA" "$build_id" "$REGION" | tee -a "$GITHUB_STEP_SUMMARY"

deadline=$((SECONDS + 1500))
while (( SECONDS < deadline )); do
  build=$(gcloud builds describe "$build_id" "${target[@]}" --format=json)
  status=$(jq -er --arg sha "$GITHUB_SHA" --arg link "$SOURCE_LINK" --arg account "$build_account" '
    select(.source.developerConnectConfig.revision == $sha and
           .source.developerConnectConfig.gitRepositoryLink == $link and
           .substitutions.COMMIT_SHA == $sha and .serviceAccount == $account and
           (.buildTriggerId // "") == "") | .status
  ' <<< "$build") || {
    echo "Cloud Build $build_id does not match the authorized pinned submission." >&2
    exit 1
  }
  echo "Cloud Build $build_id: $status"
  case "$status" in
    SUCCESS) exit 0 ;;
    PENDING|QUEUED|WORKING) sleep 15 ;;
    *) exit 1 ;;
  esac
done
echo "Cloud Build may still be running. Check $build_id before retrying." >&2
exit 1
