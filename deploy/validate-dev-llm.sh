# Sourced before submitting or running a Shared DEV build.
LLM_PROVIDER=${LLM_PROVIDER:-offline}
LLM_MODEL=${LLM_MODEL:-}

case "$LLM_PROVIDER" in
  offline)
    if [[ -n "$LLM_MODEL" ]]; then
      echo 'Offline mode requires clearing DEV_LLM_MODEL.' >&2
      exit 2
    fi
    ;;
  gemini)
    if [[ ! "$LLM_MODEL" =~ ^gemini-[a-z0-9][a-z0-9.-]*$ ]]; then
      echo 'Gemini ADC requires a valid DEV_LLM_MODEL.' >&2
      exit 2
    fi
    ;;
  *)
    echo 'DEV_LLM_PROVIDER must be offline or gemini.' >&2
    exit 2
    ;;
esac
