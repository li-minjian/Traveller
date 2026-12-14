# Sourced after all hosted provider profiles.
PUBLIC_ACCESS=${PUBLIC_ACCESS:-false}
EXTERNAL_PROVIDERS_DISABLED=${EXTERNAL_PROVIDERS_DISABLED:-false}
for flag in "$PUBLIC_ACCESS" "$EXTERNAL_PROVIDERS_DISABLED"; do
  if [[ "$flag" != true && "$flag" != false ]]; then
    echo 'Public access and the external provider switch require true or false.' >&2
    exit 2
  fi
done
if [[ "$PUBLIC_ACCESS" == true && ( "$AGENT_MODE" != auto || "$FLIGHT_PROVIDER" != flight-service ) ]]; then
  echo 'Public access requires the real Flight profile and the accepted Gemini/MCP auto profile.' >&2
  exit 2
fi
