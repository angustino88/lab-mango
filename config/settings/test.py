"""
Test settings — fast, isolated, no external services required.
"""
from .base import *  # noqa
from .base import env

# URS sync fails closed without a token; tests mock HTTP and need a non-empty value.
URS_ACCESS_TOKEN = "test-urs-token"

# Routing sync test bearer token hash
ROUTING_SYNC_STATIC_TOKEN_HASHES = [
    "08395c55c808b4b41ca052637fe71538606fc0dbe0474bbec8a5059bf14c1909",
]

# Tests create the reference rows they need; keep `migrate` from adding baseline rows to the test DB.
REFERENCE_DATA_AUTO_PROVISION = False

# GENERAL
# ------------------------------------------------------------------------------
SECRET_KEY = env(
    "DJANGO_SECRET_KEY",
    default="test-secret-key-only-for-ci-not-for-production",
)
DEBUG = False
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver"]

# DATABASES
# ------------------------------------------------------------------------------
DATABASES = {
    "default": env.db(
        "DATABASE_URL",
        default="postgres://labmango:labmango@localhost:5432/labmango_test",
    ),
}

# CACHES  (in-memory, no Redis needed for tests)
# ------------------------------------------------------------------------------
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "",
    }
}
# Keep query-budget unit tests deterministic by default; cache tests and load tests opt in.
API_READ_CACHE_ENABLED = env.bool("API_READ_CACHE_ENABLED", default=False)
API_AUTH_CACHE_ENABLED = env.bool("API_AUTH_CACHE_ENABLED", default=False)
# Outage tests patch the cache per test; a process-wide open breaker would leak into later tests.
CACHE_CIRCUIT_BREAKER_SECONDS = 0

# PASSWORDS  (fast hasher for test speed)
# ------------------------------------------------------------------------------
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

# EMAIL
# ------------------------------------------------------------------------------
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# CELERY  (run tasks synchronously in tests)
# ------------------------------------------------------------------------------
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True

# LDAP
# ------------------------------------------------------------------------------
LDAP_AUTH_URL = "ldaps://ldap.example.com:3269"
LDAP_AUTH_SEARCH_BASE = "dc=example,dc=com"
LDAP_AUTH_CA_CERT_FILE = None

# Fake organization values (base.py has none: they come from the environment)
# ------------------------------------------------------------------------------
EMAIL_USER_DOMAIN = "example.com"
ENTRA_BIND_ALLOWED_DOMAINS = ["example.com"]
AAD_TENANT_ID = "11111111-2222-4333-8444-555555555555"
AAD_AUDIENCE = "66666666-7777-4888-9999-aaaaaaaaaaaa"
AAD_ISSUER = f"https://login.microsoftonline.com/{AAD_TENANT_ID}/v2.0"
AAD_JWKS_URL = f"https://login.microsoftonline.com/{AAD_TENANT_ID}/discovery/v2.0/keys"
ENTRA_API_AUDIENCES = [f"api://{AAD_AUDIENCE}", AAD_AUDIENCE]
ENTRA_API_ACCESS_TOKENS_ENABLED = True
ROUTING_SYNC_ENTRA_TENANT_IDS = [AAD_TENANT_ID]
URS_API_URL = "https://urs.example.com/service/info"
