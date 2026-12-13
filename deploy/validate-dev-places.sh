# Sourced before submitting or running a Shared DEV build.
PLACES_PROVIDER=${PLACES_PROVIDER:-dummy}
case "$PLACES_PROVIDER" in
  dummy|places-service) ;;
  *)
    echo 'DEV_PLACES_PROVIDER must be dummy or places-service.' >&2
    exit 2
    ;;
esac
