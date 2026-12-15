import pytest
from django.conf import settings
from redis.exceptions import RedisError

from core.websocket.publish_service import _get_sync_redis


@pytest.fixture(autouse=True)
def _fresh_presence():
    """Presence rosters live in Redis, outside the test transaction: start every test with none for this database."""
    pattern = f"presence:{settings.DATABASES['default'].get('NAME', '')}:*"
    try:
        client = _get_sync_redis()
        keys = list(client.scan_iter(pattern))
        if keys:
            client.delete(*keys)
    except RedisError:
        pass
    yield
