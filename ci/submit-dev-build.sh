#!/usr/bin/env bash
set -euo pipefail

: "${GITHUB_SHA:?}" "${GITHUB_STEP_SUMMARY:?}" "${PROJECT_ID:?}" "${REGION:?}" "${SOURCE_LINK:?}"
: "${EXECUTION_ACCOUNT:?}" "${DB_HOST:?}" "${MIGRATION_DB_HOST:?}" "${DB_USER:?}" "${DB_NAME:?}" "${BACKEND_HOST:?}"
[[ "$GITHUB_SHA" =~ ^[0-9a-f]{40}$ ]]
[[ "$(git rev-parse HEAD)" == "$GITHUB_SHA" && -z "$(git status --porcelain --untracked-files=no)" ]]
[[ "$SOURCE_LINK" == "projects/$PROJECT_ID/locations/$REGION/connections/"*/gitRepositoryLinks/* ]]
[[ "$EXECUTION_ACCOUNT" == "traveller-ci@$PROJECT_ID.iam.gserviceaccount.com" ]]
for value in "$DB_HOST" "$MIGRATION_DB_HOST" "$DB_USER" "$DB_NAME" "$BACKEND_HOST"; do
  [[ "$value" =~ ^[a-zA-Z0-9_.,-]+$ ]]
done

target=(--project="$PROJECT_ID" --region="$REGION")
build_id=$(gcloud builds submit "$SOURCE_LINK" "${target[@]}" \
  --revision="$GITHUB_SHA" --config=cloudbuild.yaml \
  --service-account="projects/$PROJECT_ID/serviceAccounts/$EXECUTION_ACCOUNT" \
  --substitutions="^|^COMMIT_SHA=$GITHUB_SHA|_DEPLOY_DEV=true|_DB_HOST=$DB_HOST|_MIGRATION_DB_HOST=$MIGRATION_DB_HOST|_DB_USER=$DB_USER|_DB_NAME=$DB_NAME|_BACKEND_HOST=$BACKEND_HOST" \
  --async --quiet --format='value(id)')
[[ "$build_id" =~ ^[0-9a-f-]{36}$ ]]
printf 'Release commit `%s`, Cloud Build `%s` (%s).\n' "$GITHUB_SHA" "$build_id" "$REGION" | tee -a "$GITHUB_STEP_SUMMARY"

deadline=$((SECONDS + 1500))
while (( SECONDS < deadline )); do
  status=$(gcloud builds describe "$build_id" "${target[@]}" --format='value(status)')
  echo "Cloud Build $build_id: $status"
  case "$status" in
    SUCCESS) exit 0 ;;
    PENDING|QUEUED|WORKING) sleep 15 ;;
    *) exit 1 ;;
  esac
done
echo "Cloud Build may still be running. Check $build_id before retrying." >&2
exit 1
