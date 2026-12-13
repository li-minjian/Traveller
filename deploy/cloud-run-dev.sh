#!/usr/bin/env bash
set -euo pipefail

case "${DEPLOY_DEV:-false}" in
  false) exit 0 ;;
  true) ;;
  *) exit 2 ;;
esac

: "${DB_HOST:?}" "${MIGRATION_DB_HOST:?}" "${DB_USER:?}" "${DB_NAME:?}" "${BACKEND_HOST:?}"
: "${PROJECT_ID:?}" "${PROJECT_NUMBER:?}" "${REGION:?}" "${ARTIFACT_REPO:?}" "${COMMIT_SHA:?}" "${BUILD_ID:?}"
: "${DB_PASSWORD_VERSION:?}" "${BACKEND_KEY_VERSION:?}" "${PLANNER_KEY_VERSION:?}"

if [[ "$DB_HOST" == *.neon.tech &&
      ( "$DB_HOST" != *-pooler.* || "${DB_HOST/-pooler./.}" != "$MIGRATION_DB_HOST" || "$MIGRATION_DB_HOST" == *-pooler.* ) ]]; then
  printf '%s\n' 'Use the Neon pooled hostname for Django and its direct counterpart for migrations.' >&2
  exit 2
fi

source deploy/validate-dev-llm.sh
source deploy/validate-dev-flight.sh
source deploy/validate-dev-places.sh

registry="$REGION-docker.pkg.dev/$PROJECT_ID/$ARTIFACT_REPO"
backend_image="$registry/traveller-backend:$COMMIT_SHA"
planner_image="$registry/traveller-journey-planner:$COMMIT_SHA"
backend_sa="traveller-backend@$PROJECT_ID.iam.gserviceaccount.com"
planner_sa="traveller-planner@$PROJECT_ID.iam.gserviceaccount.com"
planner_host="traveller-journey-planner-$PROJECT_NUMBER.$REGION.run.app"
labels="commit-sha=$COMMIT_SHA,gcb-build-id=$BUILD_ID,environment=dev"

target=(--project="$PROJECT_ID" --region="$REGION" --quiet)
user_agent='traveller/1.0 (+https://github.com/li-minjian/Traveller)'

require_private_service() {
  local service=$1
  shift
  local disabled invokers
  disabled=$(gcloud run services describe "$service" "${target[@]}" \
    --format='value(metadata.annotations."run.googleapis.com/invoker-iam-disabled")')
  invokers=$(gcloud run services get-iam-policy "$service" "${target[@]}" \
    --flatten='bindings[].members' --filter='bindings.role=roles/run.invoker' --format='value(bindings.members)')
  if [[ "$disabled" == true || $(sort <<< "$invokers") != $(printf '%s\n' "$@" | sort) ]]; then
    echo "$service must require Cloud Run IAM and have only the configured service invokers." >&2
    exit 1
  fi
}
db_env="POSTGRES_DB=$DB_NAME,POSTGRES_USER=$DB_USER,POSTGRES_SSLMODE=verify-full"
backend_secrets="DJANGO_SECRET_KEY=traveller-backend-key:$BACKEND_KEY_VERSION,POSTGRES_PASSWORD=traveller-db-password:$DB_PASSWORD_VERSION"
django_env="LLM_PROVIDER=$LLM_PROVIDER"
if [[ "$LLM_PROVIDER" == gemini ]]; then
  django_env+="|LLM_MODEL=$LLM_MODEL|LLM_GEMINI_AUTH=adc|LLM_GEMINI_PROJECT=$PROJECT_ID|LLM_GEMINI_LOCATION=global"
  django_env+='|AGENT_MODE=form|LLM_MAX_OUTPUT_TOKENS=4096'
  django_env+='|LLM_TIMEOUT_SECONDS=18|LLM_MAX_ATTEMPTS=1|LLM_RATE_LIMIT_WAIT_SECONDS=0'
fi
planner_env="PLANNER_ALLOWED_HOSTS=$planner_host,FLIGHT_PROVIDER=$FLIGHT_PROVIDER,DJANGO_DEBUG=false"
if [[ "$LLM_PROVIDER" == gemini || "$FLIGHT_PROVIDER" == flight-service ]]; then
  django_env+='|OPTIMIZATION_AGENT_ENABLED=false'
fi
if [[ "$FLIGHT_PROVIDER" == flight-service ]]; then
  flight_service=traveller-flight-service
  flight_sa="traveller-flight@$PROJECT_ID.iam.gserviceaccount.com"
  flight_image="$registry/$flight_service:$COMMIT_SHA"
  flight_host="$flight_service-$PROJECT_NUMBER.$REGION.run.app"
  if ! token_state=$(gcloud secrets versions describe "${TRAVELPAYOUTS_TOKEN_SECRET_REF##*:}" \
    --secret="${TRAVELPAYOUTS_TOKEN_SECRET_REF%:*}" --project="$PROJECT_ID" --quiet --format='value(state)') ||
     [[ "$token_state" != ENABLED ]]; then
    echo 'Travelpayouts secret version must be enabled and its metadata readable before deployment.' >&2
    exit 1
  fi
  require_private_service "$flight_service" "serviceAccount:$planner_sa"
  planner_env+=",FLIGHT_SERVICE_URL=https://$flight_host,FLIGHT_SERVICE_USE_CLOUD_RUN_IAM=true"
fi
if [[ "$PLACES_PROVIDER" == places-service ]]; then
  places_service=traveller-places-service
  places_sa="traveller-places@$PROJECT_ID.iam.gserviceaccount.com"
  places_host="$places_service-$PROJECT_NUMBER.$REGION.run.app"
  require_private_service "$places_service" "serviceAccount:$planner_sa"
  planner_env+=",PLACES_PROVIDER=places-service,PLACES_SERVICE_URL=https://$places_host,PLACES_SERVICE_USE_CLOUD_RUN_IAM=true"
  planner_env+=",PLACES_SERVICE_TIMEOUT_SECONDS=20,GEOCODER=photon,HTTP_USER_AGENT=$user_agent"
fi
if [[ "$FLIGHT_PROVIDER" == flight-service || "$PLACES_PROVIDER" == places-service ]]; then
  django_env+='|JOURNEY_PLANNER_TIMEOUT_SECONDS=32'
fi
service_limits=(--cpu=1 --memory=512Mi --port=8080 --min-instances=0 --max-instances=2 --concurrency=4)
startup_probe=--startup-probe=tcpSocket.port=8080,periodSeconds=4,timeoutSeconds=2,failureThreshold=15

invoker_disabled="$(gcloud run services describe traveller-git "${target[@]}"   --format='value(metadata.annotations."run.googleapis.com/invoker-iam-disabled")')"
if [[ "$invoker_disabled" == true ]]; then
  printf '%s\n' 'The backend must require Cloud Run IAM before shared DEV can deploy.' >&2
  exit 1
fi

# Run schema changes on the direct PostgreSQL endpoint before staging the app.
gcloud run jobs deploy traveller-migrate "${target[@]}" \
  --image="$backend_image" --service-account="$backend_sa" \
  --command=python --args=manage.py,migrate,--noinput \
  --cpu=1 --memory=512Mi --tasks=1 --max-retries=0 --task-timeout=300s \
  --set-env-vars="$db_env,POSTGRES_HOST=$MIGRATION_DB_HOST,DJANGO_DEBUG=false" \
  --set-secrets="$backend_secrets" --labels="$labels" --execute-now --wait

if [[ "$FLIGHT_PROVIDER" == flight-service ]]; then
  gcloud run deploy "$flight_service" "${target[@]}" \
    --image="$flight_image" --service-account="$flight_sa" --port=8000 --timeout=15s \
    --cpu=1 --memory=512Mi --min-instances=0 --max-instances=2 --concurrency=2 \
    --update-labels="$labels" --set-env-vars='TRAVELPAYOUTS_CURRENCY=EUR' \
    --set-secrets="TRAVELPAYOUTS_API_TOKEN=$TRAVELPAYOUTS_TOKEN_SECRET_REF"
fi

if [[ "$PLACES_PROVIDER" == places-service ]]; then
  gcloud run deploy "$places_service" "${target[@]}" \
    --image="$registry/$places_service:$COMMIT_SHA" --service-account="$places_sa" --port=8000 --timeout=22s \
    --cpu=1 --memory=512Mi --min-instances=0 --max-instances=2 --concurrency=2 \
    --update-labels="$labels" --set-env-vars="PLACES_SOURCE=live,PLACES_USER_AGENT=$user_agent"
fi

gcloud run deploy traveller-journey-planner "${target[@]}" "${service_limits[@]}" "$startup_probe" \
  --image="$planner_image" --service-account="$planner_sa" --timeout=30s \
  --update-labels="$labels" --set-env-vars="$planner_env" \
  --set-secrets="DJANGO_SECRET_KEY=traveller-planner-key:$PLANNER_KEY_VERSION"

# Vercel DEV uses the private tag. Changes to the service's default traffic
# are independently managed.
gcloud run deploy traveller-git "${target[@]}" "${service_limits[@]}" "$startup_probe" \
  --image="$backend_image" --service-account="$backend_sa" --timeout=95s \
  --no-traffic --tag=shared-dev --update-labels="$labels" \
  --set-env-vars="^|^${db_env//,/|}|POSTGRES_HOST=$DB_HOST|POSTGRES_POOLED=true|DJANGO_ALLOWED_HOSTS=$BACKEND_HOST|DJANGO_DEBUG=false|$django_env|ISOLATE_PLANNING_SESSIONS=true|JOURNEY_PLANNER_URL=https://$planner_host|JOURNEY_PLANNER_USE_CLOUD_RUN_IAM=true" \
  --set-secrets="$backend_secrets"
