import logging
import warnings

from urllib3.exceptions import InsecureRequestWarning

from .base import *  # noqa
from .base import env
from .database import postgres_database
from .error_tracking import init_error_tracking

# No LDAP, local password, allauth signup or password-reset authentication in production.
ENTRA_SSO_ONLY = True
ENTRA_STUB_ISSUER_ENABLED = False  # The local stub issuer is never trusted in production.
# API keys are for API testing only (owner decisions M11, D4): off unless explicitly enabled, never writing.
API_KEY_ACCESS_ENABLED = env.bool("API_KEY_ACCESS_ENABLED", default=False)
API_KEY_WRITE_ACCESS_ENABLED = False
AUTHENTICATION_BACKENDS = ["core.users.backends.EntraSessionBackend"]
ACCOUNT_ALLOW_REGISTRATION = False
DJANGO_ADMIN_FORCE_ALLAUTH = False
LOGIN_URL = ENTRA_FRONTEND_LOGIN_URL
REFRESH_TOKEN_COOKIE_SECURE = True
REST_FRAMEWORK = {
    **REST_FRAMEWORK,
    "DEFAULT_AUTHENTICATION_CLASSES": ("core.users.features.auth.authentication.EntraJWTAuthentication",),
    # Clients reach the backend only through the labmango-router Nginx (one hop that appends the caller to
    # X-Forwarded-For), so client-IP throttles trust exactly the last entry. Override with DJANGO_NUM_PROXIES
    # if a load balancer or another proxy is added in front of the router.
    "NUM_PROXIES": env.int("DJANGO_NUM_PROXIES", default=1),
}

# InsecureRequestWarning suppression removed per ARCH-002.
# Only suppress at the specific call-site if intentionally bypassing verification.

# GENERAL
# ------------------------------------------------------------------------------
SECRET_KEY = env("DJANGO_SECRET_KEY")
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["example.com"])

# DATABASES
# ------------------------------------------------------------------------------
# Django's psycopg pool is on by default: without it every request and Celery task opens a new
# connection (TCP + SCRAM + session setup). Under ASGI, CONN_MAX_AGE > 0 is not a substitute: threadpool
# threads pin idle connections. Pool sizes, timeouts and PgBouncer settings: config/settings/database.py.
DATABASES["default"] = postgres_database(env, pool_default=True)

# CACHES
# ------------------------------------------------------------------------------
CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": env("REDIS_URL"),
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
            # Seconds. Keep well below request latency budgets: a hung Redis must fail fast so the
            # circuit breaker (CACHE_CIRCUIT_BREAKER_SECONDS) can route requests around it.
            "SOCKET_CONNECT_TIMEOUT": env.float("REDIS_SOCKET_CONNECT_TIMEOUT", default=0.5),
            "SOCKET_TIMEOUT": env.float("REDIS_SOCKET_TIMEOUT", default=0.5),
            "IGNORE_EXCEPTIONS": False,
        },
    }
}

# SECURITY
# ------------------------------------------------------------------------------
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = True
SECURE_SSL_REDIRECT = env.bool("DJANGO_SECURE_SSL_REDIRECT", default=True)
# The routing sync API is called by the labmango-router's private listener, which sends no X-Forwarded-Proto and
# never follows redirects (routing sync GET-6): a redirect would only break sync, since the request (and its bearer
# token) has already been sent. The router decides which scheme it may use (https, or http on its own server).
SECURE_REDIRECT_EXEMPT = [r"^internal/"]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])
CORS_ALLOWED_ORIGINS = env.list("DJANGO_CORS_ALLOWED_ORIGINS", default=[])
CORS_ALLOWED_ORIGIN_REGEXES = env.list("DJANGO_CORS_ALLOWED_ORIGIN_REGEXES", default=[])
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = env.bool("DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", default=True)
SECURE_HSTS_PRELOAD = env.bool("DJANGO_SECURE_HSTS_PRELOAD", default=True)
SECURE_CONTENT_TYPE_NOSNIFF = env.bool("DJANGO_SECURE_CONTENT_TYPE_NOSNIFF", default=True)

# STORAGES / MINIO
# ------------------------------------------------------------------------------
MINIO_ENABLED = env.bool("USE_MINIO", default=False)

if MINIO_ENABLED:
    MINIO_ACCESS_KEY = env("MINIO_ACCESS_KEY")
    MINIO_SECRET_KEY = env("MINIO_SECRET_KEY")
    MINIO_BUCKET = env("MINIO_BUCKET")
    MINIO_ENDPOINT = env("MINIO_ENDPOINT")
    MINIO_REGION = env("MINIO_REGION", default="us-east-1")
    MINIO_USE_SSL = env.bool("MINIO_USE_SSL", default=False)
    MINIO_SIGNATURE_VERSION = env("MINIO_SIGNATURE_VERSION", default="s3v4")
    MINIO_QUERYSTRING_AUTH = env.bool("MINIO_QUERYSTRING_AUTH", default=False)
    MINIO_FILE_OVERWRITE = env.bool("MINIO_FILE_OVERWRITE", default=False)
    MINIO_DEFAULT_ACL = None

    INSTALLED_APPS += ["storages"]
    STORAGES = {
        "default": {"BACKEND": "core.infrastructure.storage.storages.MediaS3Storage"},
        "staticfiles": {"BACKEND": "core.infrastructure.storage.storages.StaticS3Storage"},
    }
    STATIC_URL = f"{MINIO_ENDPOINT.rstrip('/')}/{MINIO_BUCKET}/static/"
    MEDIA_URL = f"{MINIO_ENDPOINT.rstrip('/')}/{MINIO_BUCKET}/media/"
else:
    MEDIA_ROOT = str(BASE_DIR / "media")
    MEDIA_URL = "/media/"
    STATIC_URL = "/static/"

# EMAIL
# ------------------------------------------------------------------------------
DEFAULT_FROM_EMAIL = env("DJANGO_DEFAULT_FROM_EMAIL", default="Lab Mango <noreply@labmango.local>")
SERVER_EMAIL = env("DJANGO_SERVER_EMAIL", default=DEFAULT_FROM_EMAIL)
EMAIL_SUBJECT_PREFIX = env("DJANGO_EMAIL_SUBJECT_PREFIX", default="[Lab Mango]")

# ERROR TRACKING (self-hosted GlitchTip through the Sentry SDK; off unless SENTRY_DSN is set)
# ------------------------------------------------------------------------------
init_error_tracking(env)

# LOGGING
# ------------------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "require_debug_false": {"()": "django.utils.log.RequireDebugFalse"},
        "request_id": {"()": "core.common.logging.RequestIdFilter"},
    },
    "formatters": {
        "verbose": {
            "format": "%(levelname)s %(asctime)s [%(request_id)s] %(module)s %(process)d %(thread)d %(message)s",
        },
    },
    "handlers": {
        "mail_admins": {
            "level": "ERROR",
            "filters": ["require_debug_false"],
            "class": "django.utils.log.AdminEmailHandler",
        },
        "console": {
            "level": "DEBUG",
            "class": "logging.StreamHandler",
            "formatter": "verbose",
            "filters": ["request_id"],
        },
    },
    "root": {"level": "INFO", "handlers": ["console"]},
    "loggers": {
        "django.request": {
            "handlers": ["mail_admins"],
            "level": "ERROR",
            "propagate": True,
        },
        "django.security.DisallowedHost": {
            "level": "ERROR",
            "handlers": ["console", "mail_admins"],
            "propagate": True,
        },
    },
}