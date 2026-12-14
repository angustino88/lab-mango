import pytest
from django.core.cache import cache

from core.routing.api import auth_failures


@pytest.fixture(autouse=True)
def _isolated_auth_failure_budget():
    """Failed authentications are counted per client address in the cache; start every test at zero."""
    cache.clear()
    auth_failures.reset_local_counters()
    yield
    cache.clear()
    auth_failures.reset_local_counters()
