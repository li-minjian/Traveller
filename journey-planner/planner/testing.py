from django.conf import settings
from django.test.runner import DiscoverRunner


class NoDatabaseTestRunner(DiscoverRunner):
    """The planner has no database; skip Django's database setup."""

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        # Tests never call a real service, whatever the container is configured with.
        settings.FLIGHT_PROVIDER = "dummy"
        settings.GEOCODER = "dummy"
        settings.LOCAL_ROUTES = "estimate"
        settings.PLACES_PROVIDER = "dummy"

    def setup_databases(self, **kwargs):
        return None

    def teardown_databases(self, old_config, **kwargs):
        pass
