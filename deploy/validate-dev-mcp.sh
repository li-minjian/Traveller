# Sourced after the LLM and Places profiles.
MCP_ENABLED=${MCP_ENABLED:-false}
AGENT_MODE=${AGENT_MODE:-form}
case "$MCP_ENABLED" in
  true)
    if [[ "$PLACES_PROVIDER" != places-service || "$LLM_PROVIDER" != gemini ]]; then
      echo 'DEV_MCP_ENABLED requires Gemini and the private Places Service.' >&2
      exit 2
    fi
    ;;
  false) ;;
  *)
    echo 'DEV_MCP_ENABLED must be true or false.' >&2
    exit 2
    ;;
esac
if [[ "$AGENT_MODE" != form && ( "$AGENT_MODE" != auto || "$MCP_ENABLED" != true ) ]]; then
  echo 'DEV_AGENT_MODE must be form, or auto with MCP enabled.' >&2
  exit 2
fi
