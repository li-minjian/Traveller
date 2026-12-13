# Sourced before submitting or running a Shared DEV build.
FLIGHT_PROVIDER=${FLIGHT_PROVIDER:-dummy}
TRAVELPAYOUTS_TOKEN_SECRET_REF=${TRAVELPAYOUTS_TOKEN_SECRET_REF:-}

case "$FLIGHT_PROVIDER" in
  dummy)
    if [[ -n "$TRAVELPAYOUTS_TOKEN_SECRET_REF" ]]; then
      echo 'Dummy flights require clearing DEV_TRAVELPAYOUTS_TOKEN_SECRET_REF.' >&2
      exit 2
    fi
    ;;
  flight-service)
    if [[ ! "$TRAVELPAYOUTS_TOKEN_SECRET_REF" =~ ^traveller-travelpayouts-token:[1-9][0-9]*$ ]]; then
      echo 'Flight Service requires traveller-travelpayouts-token:<numeric version>.' >&2
      exit 2
    fi
    ;;
  *)
    echo 'DEV_FLIGHT_PROVIDER must be dummy or flight-service.' >&2
    exit 2
    ;;
esac
