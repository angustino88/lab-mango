"""
Base settings — shared across all environments.
"""

from datetime import timedelta
from pathlib import Path

import environ
from celery.schedules import crontab
from corsheaders.defaults import default_headers

from config.openapi import ENUM_NAME_OVERRIDES
from config.settings.database import postgres_database

BASE_DIR = Path(__file__).resolve(strict=True).parent.parent.parent
# core/
APPS_DIR = BASE_DIR / "core"
env = environ.Env()

READ_DOT_ENV_FILE = env.bool("DJANGO_READ_DOT_ENV_FILE", default=True)
if READ_DOT_ENV_FILE:
    env.read_env(str(BASE_DIR / ".env"))

# GENERAL
# ------------------------------------------------------------------------------
DEBUG = env.bool("DJANGO_DEBUG", False)
TIME_ZONE = "Asia/Ho_Chi_Minh"
LANGUAGE_CODE = "en-us"
SITE_ID = 1
USE_I18N = True
USE_TZ = True
LOCALE_PATHS = [str(BASE_DIR / "locale")]

# Connection pooling and timeouts: config/settings/database.py. Off by default for local development,
# on by default in production (config/settings/production.py).
DATABASES = {
    "default": postgres_database(env, pool_default=False),
}
if "PROD_DATABASE_URL" in env and env("PROD_DATABASE_URL"):
    DATABASES["prod"] = env.db("PROD_DATABASE_URL")
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Work-surface size for benches without dimensions on either the bench or its station slot.
BENCH_SURFACE_DEFAULT_MM = env.tuple("BENCH_SURFACE_DEFAULT_MM", cast=int, default=(1600, 800))
if len(BENCH_SURFACE_DEFAULT_MM) != 2 or any(size < 100 or size > 10000 for size in BENCH_SURFACE_DEFAULT_MM):
    raise ValueError("BENCH_SURFACE_DEFAULT_MM must be width,depth with each dimension between 100 and 10000 mm.")

ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"

DJANGO_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.sites",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.postgres",  # required by Django 6.1+ checks for GinIndex/ExclusionConstraint/ArrayField
    "config.admin_site.LabMangoAdminConfig",  # django.contrib.admin with the Lab Mango site
    "django.forms",
]
THIRD_PARTY_APPS = [
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "django_celery_beat",
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "drf_spectacular",
    "rest_framework_api_key",
]
LOCAL_APPS = [
    "core.users",
    "core.common",
    "core.reference_data.apps.ReferenceDataConfig",
    "core.labs",
    "core.websocket",
    "core.service_desk",
    "core.agents",
    "core.routing",
]
INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

# MIGRATIONS
# ------------------------------------------------------------------------------
# TODO (users module): Re-enable custom sites migrations once the module is migrated.
# MIGRATION_MODULES = {"sites": "core.contrib.sites.migrations"}

# AUTHENTICATION
# ------------------------------------------------------------------------------
AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

# LDAP (Bosch corporate directory)
# ------------------------------------------------------------------------------
LDAP_AUTH_URL = env("LDAP_AUTH_URL", default="ldaps://de.bosch.com:3269")
LDAP_AUTH_SEARCH_BASE = env("LDAP_AUTH_SEARCH_BASE", default="dc=bosch,dc=com")
LDAP_AUTH_WHITELIST = env.list("LDAP_AUTH_WHITELIST", default=["admin", "adminlab"])
ENTRA_SSO_ONLY = False  # Production overrides this unconditionally.
LDAP_AUTH_CONNECT_TIMEOUT = 5
LDAP_AUTH_RECEIVE_TIMEOUT = 10
LDAP_AUTH_CA_CERT_FILE = env("LDAP_AUTH_CA_CERT_FILE", default=None)

# AZURE AD / SSO
# ------------------------------------------------------------------------------
AAD_AUDIENCE = env("AAD_AUDIENCE", default="eb57f92a-fe50-46b7-b0d8-775cb6b9bdc6")
AAD_JWKS_URL = env(
    "AAD_JWKS_URL",
    default="https://login.microsoftonline.com/0ae51e19-07c8-4e4b-bb6d-648ee58410f4/discovery/v2.0/keys",
)
AAD_TENANT_ID = env("AAD_TENANT_ID", default="0ae51e19-07c8-4e4b-bb6d-648ee58410f4")
AAD_ISSUER = f"https://login.microsoftonline.com/{AAD_TENANT_ID}/v2.0"
# Desktop clients (audit tool): Entra delegated access tokens for the scope exposed on the same app
# registration. Accepted only on views that list EntraAccessTokenAuthentication; set False to turn off.
ENTRA_API_ACCESS_TOKENS_ENABLED = env.bool("ENTRA_API_ACCESS_TOKENS_ENABLED", default=True)
ENTRA_API_AUDIENCES = env.list("ENTRA_API_AUDIENCES", default=[f"api://{AAD_AUDIENCE}", AAD_AUDIENCE])
ENTRA_API_AUDIT_SCOPE = env("ENTRA_API_AUDIT_SCOPE", default="LabMango.Audit")
# Entra login replay protection: the browser sends SHA-256(secret) as the nonce to Microsoft and the
# secret to /api/aad-login. ID tokens older than this are refused; each nonce is accepted once.
ENTRA_LOGIN_MAX_TOKEN_AGE = timedelta(minutes=10)
# First login only: bind an unbound Entra object ID to the existing non-privileged user whose username
# matches preferred_username (full UPN or local part). Never creates users.
ENTRA_BIND_BY_USERNAME = env.bool("ENTRA_BIND_BY_USERNAME", default=True)
# Safeguards for that first-login binding (owner decision 2026-11-12, option A):
# only these UPN domains are accepted; guests (#EXT# UPNs, acct=1) never are; an account that was ever
# bound before is never re-bound automatically. Binding an account older than the warning age is logged
# as a warning for review.
ENTRA_BIND_ALLOWED_DOMAINS = [
    domain.strip().lower()
    for domain in env.list("ENTRA_BIND_ALLOWED_DOMAINS", default=[env("EMAIL_USER_DOMAIN", default="bosch.com")])
    if domain.strip()
]
ENTRA_BIND_DORMANT_WARNING_DAYS = env.int("ENTRA_BIND_DORMANT_WARNING_DAYS", default=180)
ENTRA_FRONTEND_LOGIN_URL = env("ENTRA_FRONTEND_LOGIN_URL", default="/")
# Local development only (docs/proposals/local-identity-stubs.md): accept tokens from the stub Entra issuer in
# tools/stubs, whose signing keys are served on loopback. users.E014 refuses it outside DEBUG or with any
# tenant but ENTRA_STUB_TENANT_ID; production.py forces it off. The stub tenant is a version-0 UUID, which
# Entra never issues, and users.E015 refuses it in production.
ENTRA_STUB_ISSUER_ENABLED = env.bool("ENTRA_STUB_ISSUER_ENABLED", default=False)
ENTRA_STUB_TENANT_ID = "00000000-0000-0000-0000-0000000057ab"

AUTH_USER_MODEL = "users.User"
BACKEND_ID = env("BACKEND_ID", default="workspace_a")
# Signed agent requests: accepted clock skew; nonces are remembered for twice this window.
AGENT_REQUEST_MAX_SKEW_S = env.int("AGENT_REQUEST_MAX_SKEW_S", default=300)
# Operator health of an active agent, derived from last_seen_at: online within ONLINE_S, stale until
# OFFLINE_S, offline after. Display policy only; it never changes agent state or authentication.
AGENT_HEALTH_ONLINE_S = env.int("AGENT_HEALTH_ONLINE_S", default=180)
AGENT_HEALTH_OFFLINE_S = env.int("AGENT_HEALTH_OFFLINE_S", default=900)
# Remote agent commands (docs/proposals/agent-remote-restart.md). Off until AGENT_COMMAND_KEY_ID names a key in
# AGENT_COMMAND_VERIFY_KEYS ("key_id=base64url_spki;..."; public halves, published to agents). The private key
# (AGENT_COMMAND_SIGNING_KEY_PATH, Ed25519 PEM) is set only on workers that consume AGENT_COMMAND_SIGNER_QUEUE.
AGENT_COMMAND_VERIFY_KEYS = env("AGENT_COMMAND_VERIFY_KEYS", default="")
AGENT_COMMAND_KEY_ID = env("AGENT_COMMAND_KEY_ID", default="")
AGENT_COMMAND_SIGNING_KEY_PATH = env("AGENT_COMMAND_SIGNING_KEY_PATH", default="")
AGENT_COMMAND_SIGNER_QUEUE = env("AGENT_COMMAND_SIGNER_QUEUE", default="agent_command_signer")
# True only on the signer worker (set by its start script). Any other process refuses to start with the key path.
AGENT_COMMAND_IS_SIGNER = env.bool("AGENT_COMMAND_IS_SIGNER", default=False)
# Days a finished command keeps its result (process list, agent log, command output, which can hold secrets);
# the command row itself is kept. 0 keeps results forever.
AGENT_COMMAND_RESULT_RETENTION_DAYS = env.int("AGENT_COMMAND_RESULT_RETENTION_DAYS", default=30)
# Software installation (core/agents/features/software). Off until the URL and the token are set. The URL is the
# NuGet v2 address of the repository: https://<server>/artifactory/api/nuget/<repository>. Both tokens are read-only.
# With a user name the token is sent as Basic, without one as Bearer. The computers' token is handed to an agent for
# the time of one installation; the server's own token is used when it is empty.
SOFTWARE_ARTIFACTORY_URL = env("SOFTWARE_ARTIFACTORY_URL", default="")
SOFTWARE_ARTIFACTORY_TOKEN = env("SOFTWARE_ARTIFACTORY_TOKEN", default="")
SOFTWARE_ARTIFACTORY_USER = env("SOFTWARE_ARTIFACTORY_USER", default="")
SOFTWARE_ARTIFACTORY_COMPUTER_TOKEN = env("SOFTWARE_ARTIFACTORY_COMPUTER_TOKEN", default="")
SOFTWARE_ARTIFACTORY_COMPUTER_USER = env("SOFTWARE_ARTIFACTORY_COMPUTER_USER", default="")
ROUTING_SYNC_AUDIENCE = env("ROUTING_SYNC_AUDIENCE", default=f"api://labmango-{BACKEND_ID}")
ROUTING_SYNC_REQUIRED_ROLE = env("ROUTING_SYNC_REQUIRED_ROLE", default="Routing.Sync.Read")
ROUTING_SYNC_ENTRA_TENANT_IDS = env.list("ROUTING_SYNC_ENTRA_TENANT_IDS", default=[AAD_TENANT_ID])
ROUTING_SYNC_JWKS_URL = env("ROUTING_SYNC_JWKS_URL", default=AAD_JWKS_URL)
ROUTING_SYNC_STATIC_TOKEN_HASHES = env.list("ROUTING_SYNC_STATIC_TOKEN_HASHES", default=[])
ROUTING_SYNC_ENABLED_ENTITIES = ("users", "agents")
ROUTING_SYNC_SNAPSHOT_MAX_LIMIT = 5000
ROUTING_SYNC_CHANGES_MAX_LIMIT = 2000
ROUTING_SYNC_LONGPOLL_MAX_WAIT_S = 30
# Held long-polls re-read the stream head at this interval to see commits from other processes.
ROUTING_SYNC_LONGPOLL_POLL_INTERVAL_S = env.float("ROUTING_SYNC_LONGPOLL_POLL_INTERVAL_S", default=1.0)
LOGIN_REDIRECT_URL = "/"
LOGIN_URL = "account_login"

# PASSWORDS
# ------------------------------------------------------------------------------
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.BCryptSHA256PasswordHasher",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# MIDDLEWARE
# ------------------------------------------------------------------------------
MIDDLEWARE = [
    # First, so every response, error pages included, carries X-Request-ID (OBS-1, TRC-1).
    "core.common.api.correlation.RequestCorrelationMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "core.common.api.middleware.SafeGZipMiddleware",
    # Inside GZip: default Cache-Control, strong ETag and 304 on API responses (CCH-1, CCH-2).
    "core.common.api.middleware.ApiCacheHeadersMiddleware",
    "django.middleware.security.SecurityMiddleware",
    # Right after SecurityMiddleware: CSP and Referrer-Policy on API responses (SEC-9).
    "core.common.api.middleware.ApiSecurityHeadersMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
]

# STATIC
# ------------------------------------------------------------------------------
STATIC_ROOT = str(BASE_DIR / "staticfiles")
STATIC_URL = "/static/"
STATICFILES_DIRS = [str(APPS_DIR / "static")]
STATICFILES_FINDERS = [
    "django.contrib.staticfiles.finders.FileSystemFinder",
    "django.contrib.staticfiles.finders.AppDirectoriesFinder",
]

# LEADERBOARD
# ------------------------------------------------------------------------------
# Access Location of a remote session (Remote from Office / Home). A client computer name that starts with a
# home prefix is the unresolved VPN address of a home session; any other name is an office computer. The
# networks (CIDR) are used only for sessions without a computer name (docs/kpis.md).
LEADERBOARD_HOME_HOST_PREFIXES = env.list("LEADERBOARD_HOME_HOST_PREFIXES", default=["10."])
LEADERBOARD_OFFICE_NETWORKS = env.list("LEADERBOARD_OFFICE_NETWORKS", default=[])
LEADERBOARD_VPN_NETWORKS = env.list("LEADERBOARD_VPN_NETWORKS", default=[])
# Session Hours targets in hours per 30 days, scaled to the period; unset (0) uses the lab median.
LEADERBOARD_MEMBER_SESSION_HOURS_TARGET = env.float("LEADERBOARD_MEMBER_SESSION_HOURS_TARGET", default=0)
LEADERBOARD_BENCH_SESSION_HOURS_TARGET = env.float("LEADERBOARD_BENCH_SESSION_HOURS_TARGET", default=0)

# REFERENCE DATA
# ------------------------------------------------------------------------------
# Provision registered baseline rows (equipment categories, the service desk workflow, ...) at the
# end of every `migrate`. `provision_reference_data` remains available for an explicit run.
REFERENCE_DATA_AUTO_PROVISION = env.bool("REFERENCE_DATA_AUTO_PROVISION", default=True)

# PROCUREMENT
# ------------------------------------------------------------------------------
# When true, a requisition is committed (sent to the company, or ordered by the lab) only after a person holding
# `requisition.approve` who neither owns nor edits it approved its current version. Off by default so a lab with
# a single administrator is never stranded; approval can still be requested and is recorded either way.
PROCUREMENT_APPROVAL_REQUIRED = env.bool("PROCUREMENT_APPROVAL_REQUIRED", default=False)

# MEDIA
# ------------------------------------------------------------------------------
MEDIA_ROOT = str(APPS_DIR / "media")
MEDIA_URL = "/media/"

# STORAGES  (Django 5.0+: replaces STATICFILES_STORAGE / DEFAULT_FILE_STORAGE)
# ------------------------------------------------------------------------------
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
}

# TEMPLATES
# ------------------------------------------------------------------------------
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [str(APPS_DIR / "templates")],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.template.context_processors.i18n",
                "django.template.context_processors.media",
                "django.template.context_processors.static",
                "django.template.context_processors.tz",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]
FORM_RENDERER = "django.forms.renderers.TemplatesSetting"

# FIXTURES
# ------------------------------------------------------------------------------
FIXTURE_DIRS = (str(APPS_DIR / "fixtures"),)

# SECURITY
# ------------------------------------------------------------------------------
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
X_FRAME_OPTIONS = "DENY"

# EMAIL
# ------------------------------------------------------------------------------
EMAIL_BACKEND = env(
    "DJANGO_EMAIL_BACKEND",
    default="django.core.mail.backends.smtp.EmailBackend",
)
EMAIL_TIMEOUT = 5
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=25)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="noreply@bosch.com")
EMAIL_USER_DOMAIN = env("EMAIL_USER_DOMAIN", default="bosch.com")

# PROXY (used for MS Teams Power Automate webhooks)
# ------------------------------------------------------------------------------
HTTP_PROXY = env("HTTP_PROXY", default="")
HTTPS_PROXY = env("HTTPS_PROXY", default="")

# OTP / POWER AUTOMATE WEBHOOKS
# ------------------------------------------------------------------------------
OTP_PA_API = env("OTP_PA_API", default="")
MONITORING_PA_API = env("MONITORING_PA_API", default="")
BOOKING_PA_API = env("BOOKING_PA_API", default="")
EQUIPMENT_PA_API = env("EQUIPMENT_PA_API", default="")
BOOKING_APPROVAL_PA_API = env("BOOKING_APPROVAL_PA_API", default="")

# URS GROUP SYNC
# Labs roles are mapped per URS group in Django admin (URSGroup.labs_role); see
# core/users/access.py. Superusers are always treated as admin.
# ------------------------------------------------------------------------------
# Endpoint the sync POSTs to. Empty: the sync logs an error and changes nothing.
URS_API_URL = env("URS_API_URL", default="https://rb-pandora-n1.bosch.com:15000/service/info")
# Passed as ``verify=`` to requests. Off by default (insecure); turn on wherever the certificate is valid.
URS_API_VERIFY_SSL = env.bool("URS_API_VERIFY_SSL", default=False)
# Service token sent to the URS API. Empty by default: sync fails closed when unset.
URS_ACCESS_TOKEN = env("URS_ACCESS_TOKEN", default="")
# Request timeout in seconds, per group. A timeout marks that group Failed; other groups still sync.
URS_API_TIMEOUT_S = env.int("URS_API_TIMEOUT_S", default=15)
# URS is the source of truth and every sync applies all changes at once (owner decision 2026-11-12).
# Optional safety check, off by default: when on, a group sync that removes every member, or more than
# URS_SYNC_MAX_REMOVAL_RATIO of a group with at least URS_SYNC_BRAKE_MIN_MEMBERS members, is blocked
# until an operator forces it in Django admin.
# Master switch for the check above. Off: every sync applies all changes at once, and the admin hides the
# "apply blocked removals" action because nothing can be blocked.
URS_SYNC_SAFETY_BRAKE = env.bool("URS_SYNC_SAFETY_BRAKE", default=False)
# Brake only: block a group when a sync would remove more than this share of its current members.
URS_SYNC_MAX_REMOVAL_RATIO = env.float("URS_SYNC_MAX_REMOVAL_RATIO", default=0.5)
# Brake only: the ratio check applies to groups with at least this many current members; smaller groups skip it.
# A group whose URS member list comes back empty is always blocked while it still has members.
URS_SYNC_BRAKE_MIN_MEMBERS = env.int("URS_SYNC_BRAKE_MIN_MEMBERS", default=10)

# ADMIN
# ------------------------------------------------------------------------------
ADMIN_URL = "admin/"
ADMINS = []
MANAGERS = ADMINS
DJANGO_ADMIN_FORCE_ALLAUTH = env.bool("DJANGO_ADMIN_FORCE_ALLAUTH", default=False)

# LOGGING
# ------------------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "%(levelname)s %(asctime)s %(module)s %(process)d %(thread)d %(message)s",
        },
    },
    "handlers": {
        "console": {
            "level": "DEBUG",
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        }
    },
    "root": {"level": "INFO", "handlers": ["console"]},
}

# CELERY
# ------------------------------------------------------------------------------
if USE_TZ:
    CELERY_TIMEZONE = TIME_ZONE
CELERY_BROKER_URL = env("CELERY_BROKER_URL")
CELERY_RESULT_BACKEND = CELERY_BROKER_URL
CELERY_RESULT_EXTENDED = True
CELERY_RESULT_BACKEND_ALWAYS_RETRY = True
CELERY_RESULT_BACKEND_MAX_RETRIES = 10
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TASK_TIME_LIMIT = 5 * 60
CELERY_TASK_SOFT_TIME_LIMIT = 4 * 60
CELERY_TASK_DEFAULT_QUEUE = env("CELERY_TASK_DEFAULT_QUEUE", default="labmango_backend")
CELERY_TASK_DEFAULT_EXCHANGE = env("CELERY_TASK_DEFAULT_EXCHANGE", default="labmango_backend")
CELERY_TASK_DEFAULT_ROUTING_KEY = env("CELERY_TASK_DEFAULT_ROUTING_KEY", default="labmango_backend")
CELERY_BEAT_SCHEDULER = env(
    "CELERY_BEAT_SCHEDULER",
    default="django_celery_beat.schedulers:DatabaseScheduler",
)
CELERY_WORKER_SEND_TASK_EVENTS = True
# The signer takes no remote control messages: anyone who reaches the broker could send them.
CELERY_WORKER_ENABLE_REMOTE_CONTROL = not AGENT_COMMAND_IS_SIGNER
CELERY_TASK_SEND_SENT_EVENT = True
# Required in Celery 5.4+ to suppress deprecation warning
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True

# CELERY BEAT SCHEDULE
# ------------------------------------------------------------------------------
# Periodic work runs through django-celery-beat's database scheduler.
# Entries below are code-owned: the scheduler copies them into Periodic Tasks every time beat
# starts, so they exist in every environment without a manual step. An admin may still disable one
# in Django admin; beat keeps it disabled. Other schedules are defined as Periodic Tasks in Django
# admin (Django Celery Beat > Periodic tasks).
# Computing heartbeat timeout: task ``labs.equipment.computing.mark_stale_activities_offline``,
# crontab ``*/10 * * * *``.
from .booking_notifications import slot_watch_intervals  # noqa: E402

_SLOT_WATCH_INTERVALS = slot_watch_intervals(env)
CELERY_BEAT_SCHEDULE = {
    # Idempotency-Key records (resp RW-6, MECH-IDEMPOTENCY) are kept IDEMPOTENCY_KEY_RETENTION_HOURS; a lookup
    # already ignores expired rows, this only reclaims space. Batched and idempotent.
    # Agent commands: expire unclaimed ones, re-queue lost dispatches, time out restarts with no report.
    "agent-command-reconciliation": {
        "task": "agents.commands.reconcile",
        "schedule": 60.0,
    },
    # Agent commands: clear results older than AGENT_COMMAND_RESULT_RETENTION_DAYS. Batched and idempotent.
    "agent-command-result-retention": {
        "task": "agents.commands.purge_results",
        "schedule": crontab(hour=3, minute=17),
    },
    # Software jobs: start the next one on every computer that is free. A finished command starts it at once; this
    # catches what was missed. Idempotent.
    "agent-software-jobs-start": {
        "task": "agents.software_jobs.start_waiting",
        "schedule": 60.0,
    },
    # Software rules: queue the updates that computers need and can get now. Idempotent.
    "agent-software-rules-apply": {
        "task": "agents.software_rules.apply_all",
        "schedule": crontab(minute="2-59/5"),
    },
    # Software packages and versions copied from Artifactory; a failed read keeps the last list. Idempotent.
    "agent-software-catalog-sync": {
        "task": "agents.software.sync_catalog",
        "schedule": crontab(minute="4-59/15"),
    },
    "common-purge-expired-idempotency-records": {
        "task": "common.purge_expired_idempotency_records",
        "schedule": crontab(minute=7),
    },
    # Expire reservations nobody checked in to and complete bookings whose end time has passed
    # (owner decision O26). Idempotent and batched, safe to run every minute.
    "bench-booking-status-reconciliation": {
        "task": "labs.bench_bookings.reconcile_statuses",
        "schedule": env.float("BENCH_BOOKING_RECONCILE_INTERVAL_SECONDS", default=60.0),
    },
    # Slot alerts ("tell me when this bench is free"): find benches that opened up, then deliver the
    # alerts. In-app alerts are built in; email and Teams follow the booking notification switches.
    # Idempotent and bounded. Intervals: BENCH_SLOT_WATCH_{COLLECT,DELIVER}_INTERVAL_SECONDS (validated).
    "bench-slot-watch-collection": {
        "task": "labs.bench_bookings.collect_slot_watch_notifications",
        "schedule": _SLOT_WATCH_INTERVALS["collect"],
        "options": {"queue": env("BOOKING_NOTIFICATIONS_QUEUE", default="booking_notifications")},
    },
    "bench-slot-watch-delivery": {
        "task": "labs.bench_bookings.deliver_slot_watch_notifications",
        "schedule": _SLOT_WATCH_INTERVALS["deliver"],
        "options": {"queue": env("BOOKING_NOTIFICATIONS_QUEUE", default="booking_notifications")},
    },
    # Daily analytics snapshots behind the /api/labs/analytics/{booking,lab-visits,user-count,lab-count}
    # ?unit=day charts. Each records the local day that just ended (CELERY_TIMEZONE) and is idempotent.
    "analytics-snapshot-daily-booking-volume": {
        "task": "labs.analytics.snapshot_daily_booking_volume",
        "schedule": crontab(minute=15, hour=0),
    },
    "analytics-snapshot-daily-facility-visitors": {
        "task": "labs.analytics.snapshot_daily_facility_visitors",
        "schedule": crontab(minute=15, hour=0),
    },
    "analytics-snapshot-daily-active-users": {
        "task": "labs.analytics.snapshot_daily_active_users",
        "schedule": crontab(minute=15, hour=0),
    },
    "analytics-snapshot-daily-active-benches": {
        "task": "labs.analytics.snapshot_daily_active_benches",
        "schedule": crontab(minute=15, hour=0),
    },
    # Service desk. Every task is idempotent, and claims or re-checks its rows before acting.
    "service-desk-notification-outbox": {
        "task": "service_desk.process_notification_outbox",
        "schedule": 30.0,
    },
    "service-desk-sla-breaches": {
        "task": "service_desk.flag_sla_breaches",
        "schedule": 60.0,
    },
    "service-desk-sla-warnings": {
        "task": "service_desk.send_sla_warnings",
        "schedule": 300.0,
    },
    "service-desk-attachment-scan": {
        "task": "service_desk.scan_pending_attachments",
        "schedule": 60.0,
    },
    "service-desk-auto-close": {
        "task": "service_desk.auto_close_resolved_tickets",
        "schedule": crontab(minute=20),
    },
    "service-desk-presence-purge": {
        "task": "service_desk.purge_ticket_presence",
        "schedule": crontab(minute=50, hour=2),
    },
    # Purge expired device-observation receipts and long-detached device rows. Idempotent and
    # chunked; see core/labs/features/monitoring/application/retention.py.
    "monitoring-purge-device-observation-history": {
        "task": "labs.monitoring.purge_device_observation_history",
        "schedule": crontab(minute=40, hour=2),
    },
    # Reference exchange rates for showing amounts in another currency (display only, never stored amounts).
    # Rates an administrator marked manual are left alone; a feed outage changes nothing.
    "currencies-sync-exchange-rates": {
        "task": "labs.currencies.sync_exchange_rates",
        "schedule": crontab(minute=30, hour=6),
    },
    # License warnings: 30, 7 and 0 days before expiry, and expected licenses no check finds.
    # Each is sent once (LicenseAlert); see core/labs/features/license_checks/docs/spec.md.
    "licenses-send-alerts": {
        "task": "labs.licenses.send_alerts",
        "schedule": crontab(minute=5, hour=7),
    },
    # 5S fixes due tomorrow or overdue: one in-app reminder per owner per day, Monday Teams digest for owners
    # of the places (spec docs/proposals/five-s-audit.md, "Async and integration behavior").
    "five-s-fix-reminders": {
        "task": "labs.five_s_audit.remind_fixes",
        "schedule": crontab(minute=0, hour=8),
    },
    # 5S schedules: expire stale scheduled audits, then create the audits that are due. Idempotent (unique
    # schedule + due date) and safe on two workers (skip_locked).
    "five-s-schedule-tick": {
        "task": "labs.five_s_audit.tick_schedules",
        "schedule": crontab(minute=5),
    },
    # Printed 5S sheets not entered after FIVE_S_ENTRY_REMINDER_DAYS: one in-app reminder per audit per day.
    "five-s-entry-reminders": {
        "task": "labs.five_s_audit.remind_entries",
        "schedule": crontab(minute=0, hour=9),
    },
    # Purge license-check runs older than LICENSE_CHECK_RUN_RETENTION_DAYS (current ones are kept).
    "license-checks-purge-run-history": {
        "task": "labs.license_checks.purge_run_history",
        "schedule": crontab(minute=50, hour=2),
    },
    # Telemetry history (docs/proposals/environment-telemetry.md §6.6, §6.7): day partitions 7 days ahead and
    # retention (raw 7 d, 1-minute rollups 30 d, 1-hour rollups 2 y); rollups rebuild the buckets touched by
    # recently received readings. All idempotent; see core/labs/features/telemetry/application/storage.py.
    "telemetry-maintain-storage": {
        "task": "labs.telemetry.maintain_storage",
        "schedule": crontab(minute=20),
    },
    "telemetry-roll-up-minutes": {
        "task": "labs.telemetry.roll_up_minutes",
        "schedule": 60.0,
    },
    "telemetry-roll-up-hours": {
        "task": "labs.telemetry.roll_up_hours",
        "schedule": 300.0,
    },
    # Telemetry health and levels (§6.9, §7.4, §7.5): connectivity and level changes are stored, pushed to
    # dashboards and alerted (in-app, lab operators) once per change. Ingest also nudges level evaluation.
    "telemetry-sweep": {
        "task": "labs.telemetry.sweep",
        "schedule": 60.0,
    },
    # Shared Teams outbox (monitoring, telemetry, licenses, procurement, loans, storage quota): post queued
    # messages to NOTIFICATIONS_TEAMS_WORKFLOW_URL. Idempotent, bounded, lease-fenced; does nothing when unset.
    "teams-notifications-delivery": {
        "task": "websocket.deliver_teams_messages",
        "schedule": env.float("NOTIFICATIONS_TEAMS_DELIVER_INTERVAL_SECONDS", default=30.0),
    },
}

# DEVICE MONITORING
# ------------------------------------------------------------------------------
# Idempotency receipts only need to outlive agent retry windows; detached rows are history.
DEVICE_OBSERVATION_RECEIPT_RETENTION_DAYS = env.int("DEVICE_OBSERVATION_RECEIPT_RETENTION_DAYS", default=14)
DEVICE_CONNECTION_DETACHED_RETENTION_DAYS = env.int("DEVICE_CONNECTION_DETACHED_RETENTION_DAYS", default=90)
# License-check runs are diagnostics; the newest per check and computer is always kept.
LICENSE_CHECK_RUN_RETENTION_DAYS = env.int("LICENSE_CHECK_RUN_RETENTION_DAYS", default=30)

# CURRENCIES
# ------------------------------------------------------------------------------
# Reference exchange rates (core/labs/features/currencies/feed.py). ``{base}`` is the default currency code.
# Default: ExchangeRate-API open access (no key; attribution "Rates By Exchange Rate API" where rates are shown).
LABS_EXCHANGE_RATE_URL = env("LABS_EXCHANGE_RATE_URL", default="https://open.er-api.com/v6/latest/{base}")
LABS_EXCHANGE_RATE_TIMEOUT_SECONDS = env.float("LABS_EXCHANGE_RATE_TIMEOUT_SECONDS", default=10.0)

# DJANGO-ALLAUTH
# ------------------------------------------------------------------------------
ACCOUNT_ALLOW_REGISTRATION = env.bool("DJANGO_ACCOUNT_ALLOW_REGISTRATION", True)
# allauth 0.65+ new-style config
ACCOUNT_LOGIN_METHODS = {"username"}  # replaces ACCOUNT_AUTHENTICATION_METHOD
ACCOUNT_SIGNUP_FIELDS = ["username*", "email*", "password1*", "password2*"]
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_ADAPTER = "core.users.adapters.AccountAdapter"
SOCIALACCOUNT_ADAPTER = "core.users.adapters.SocialAccountAdapter"

# DJANGO REST FRAMEWORK
# ------------------------------------------------------------------------------
# API keys (djangorestframework-api-key) are for API testing only (owner decisions M11, D4). One switch for
# every API-key path: keys stay valid while off, and requests that rely only on a key are rejected
# (core.common.api.permissions.HasAPIKeyAccess). Keys are read-only unless writes are enabled explicitly.
API_KEY_ACCESS_ENABLED = env.bool("API_KEY_ACCESS_ENABLED", default=True)
API_KEY_WRITE_ACCESS_ENABLED = env.bool("API_KEY_WRITE_ACCESS_ENABLED", default=False)

# Key locker devices: webhook signing secret per device, keyed "<vendor>:<external_id>"
# (core/labs/features/keys/docs/locker-integration.md). JSON object in the environment; never in the database.
KEY_DEVICE_WEBHOOK_SECRETS = env.json("KEY_DEVICE_WEBHOOK_SECRETS", default={})

# How long an Idempotency-Key and its stored response are kept (resp RW-6 "documented period", req WRT-8).
# Must be greater than 0 (core.common.api.idempotency.retention).
IDEMPOTENCY_KEY_RETENTION_HOURS = env.float("IDEMPOTENCY_KEY_RETENTION_HOURS", default=24.0)

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "EXCEPTION_HANDLER": "core.common.api.exceptions.api_exception_handler",
    # req SAF-3, SAF-4, BDY-2..BDY-5: JSON objects only; upload views opt into MultiPartParser explicitly.
    "DEFAULT_PARSER_CLASSES": ("core.common.api.strict_json.StandardJSONParser",),
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
    "DEFAULT_SCHEMA_CLASS": "config.schema.ProjectAutoSchema",
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 25,
    # Default throttles allow the request when the cache is down (core.common.api.throttling), so a
    # Redis outage cannot turn every API into a 500.
    "DEFAULT_THROTTLE_CLASSES": (
        "core.common.api.throttling.FailOpenAnonRateThrottle",
        "core.common.api.throttling.FailOpenUserRateThrottle",
    ),
    # Auth endpoints use atomic, fail-closed throttles keyed per identity plus a per-IP backstop
    # (core/users/features/auth/throttles.py). Counters live in the default cache (Redis in production,
    # shared across workers).
    "DEFAULT_THROTTLE_RATES": {
        "anon": env("THROTTLE_ANON", default="60/min"),
        "user": env("THROTTLE_USER", default="300/min"),
        "auth_login": env("THROTTLE_AUTH_LOGIN", default="10/min"),  # per username (non-SSO login)
        # per client IP (unchanged rate). aad-login used to read THROTTLE_AUTH_LOGIN, so an existing override of
        # that variable still applies until THROTTLE_AUTH_SSO_LOGIN is set.
        "auth_sso_login": env("THROTTLE_AUTH_SSO_LOGIN", default=env("THROTTLE_AUTH_LOGIN", default="10/min")),
        "auth_otp": env("THROTTLE_AUTH_OTP", default="5/min"),  # per caller
        "auth_refresh": env("THROTTLE_AUTH_REFRESH", default="30/min"),  # per user
        "auth_ip": env("THROTTLE_AUTH_IP", default="300/min"),  # per client IP, login + refresh backstop
    },
    # Reverse-proxy hops whose X-Forwarded-For entry is trusted for client-IP throttles (0 = use REMOTE_ADDR
    # only). Unset keeps DRF's default, which keys on the whole X-Forwarded-For value and can be spoofed.
    # Production defaults to 1, the labmango-router Nginx (config/settings/production.py).
    "NUM_PROXIES": env.int("DJANGO_NUM_PROXIES", default=None),
}

CORS_URLS_REGEX = r"^/api/.*$"
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOW_HEADERS = (*default_headers, "idempotency-key", "if-match")
CORS_EXPOSE_HEADERS = ["ETag", "Idempotency-Replayed", "Location", "X-Request-ID"]

# API PERFORMANCE, CONCURRENCY & READ CACHING
# ------------------------------------------------------------------------------
# Bounds concurrent sync Django/ORM dispatches per ASGI worker so threadpools
# stay below PostgreSQL max_connections under burst load (0 disables).
API_MAX_CONCURRENT_SYNC_HANDLERS = env.int("API_MAX_CONCURRENT_SYNC_HANDLERS", default=16)
# Declarative versioned read-through cache + ETag/304 + singleflight stampede guard.
API_READ_CACHE_ENABLED = env.bool("API_READ_CACHE_ENABLED", default=True)
API_PAGINATION_COUNT_CACHE_TTL = env.int("API_PAGINATION_COUNT_CACHE_TTL", default=15)
# After a namespace bump, the previous entry may still be served (X-Cache: STALE) for this long,
# but only to a request that waited CACHE_SINGLEFLIGHT_WAIT_TIMEOUT for a slow rebuild (0 disables).
API_READ_CACHE_STALE_SECONDS = env.int("API_READ_CACHE_STALE_SECONDS", default=300)
# Responses larger than this (identity + gzip bytes) are served but not cached (0 disables the cap).
API_READ_CACHE_MAX_BYTES = env.int("API_READ_CACHE_MAX_BYTES", default=2 * 1024 * 1024)
# Singleflight: the build lock outlives a slow build; waiters give up (serve stale or build) after
# the wait timeout.
CACHE_SINGLEFLIGHT_LOCK_TIMEOUT = env.float("CACHE_SINGLEFLIGHT_LOCK_TIMEOUT", default=30.0)
CACHE_SINGLEFLIGHT_WAIT_TIMEOUT = env.float("CACHE_SINGLEFLIGHT_WAIT_TIMEOUT", default=10.0)
# After a cache backend failure, skip optional cache calls in this process for this many seconds
# (fail fast instead of one socket timeout per call). Invalidation bumps are always attempted.
CACHE_CIRCUIT_BREAKER_SECONDS = env.float("CACHE_CIRCUIT_BREAKER_SECONDS", default=5.0)
# Short-TTL cache for user Labs roles and Entra binding checks (invalidated on commit).
API_AUTH_CACHE_ENABLED = env.bool("API_AUTH_CACHE_ENABLED", default=True)
API_AUTH_CACHE_TTL = env.int("API_AUTH_CACHE_TTL", default=120)
# Emit Server-Timing headers only in non-production (or when explicitly enabled).
API_SERVER_TIMING_ENABLED = env.bool("API_SERVER_TIMING_ENABLED", default=DEBUG)

# SIMPLE JWT
# ------------------------------------------------------------------------------
# Refresh token is stored in an HttpOnly cookie — never in JS-accessible storage.
REFRESH_TOKEN_COOKIE_NAME = "refresh_token"
REFRESH_TOKEN_COOKIE_SAMESITE = "Lax"
REFRESH_TOKEN_COOKIE_SECURE = env.bool("REFRESH_TOKEN_COOKIE_SECURE", default=True)  # False in local dev
REFRESH_TOKEN_COOKIE_HTTPONLY = True

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=10),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": False,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

# DRF SPECTACULAR
# ------------------------------------------------------------------------------
SPECTACULAR_SETTINGS = {
    "TITLE": "Lab Mango API",
    "DESCRIPTION": "Lab Mango Backend REST API",
    "VERSION": "1.0.0",
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAdminUser"],
    "ENUM_NAME_OVERRIDES": ENUM_NAME_OVERRIDES,
    "SERVERS": [
        {"url": "", "description": "Local Development Server"},
    ],
}

# LABS ANALYTICS
# ------------------------------------------------------------------------------
from datetime import datetime  # noqa: E402
from datetime import timezone as _tz  # noqa: E402

LAB_ANALYTICS_BASELINE = datetime(2025, 1, 1, tzinfo=_tz.utc)

from .booking_notifications import notification_settings  # noqa: E402

globals().update(notification_settings(env))

from .service_desk import service_desk_settings  # noqa: E402

globals().update(service_desk_settings(env))

from .notifications_teams import notifications_teams_settings  # noqa: E402

globals().update(notifications_teams_settings(env))

# 5S AUDIT (core/labs/features/five_s_audit, docs/proposals/five-s-audit.md)
# ------------------------------------------------------------------------------
# Camera originals reach the company computer at 2 to 8 MB; resource images keep their own 5 MB cap.
FIVE_S_PHOTO_MAX_BYTES = env.int("FIVE_S_PHOTO_MAX_BYTES", default=15 * 1024 * 1024)
# The lab's photo rule, printed on the audit sheet (question Q5). Empty prints nothing.
FIVE_S_SHEET_PHOTO_NOTICE = env.str("FIVE_S_SHEET_PHOTO_NOTICE", default="")
# iPhone HEIC/HEIF photos are read with pillow-heif (bundled libheif); False refuses them with a JPEG hint.
FIVE_S_ACCEPT_HEIF = env.bool("FIVE_S_ACCEPT_HEIF", default=True)
# A scheduled 5S audit this many days past due is cancelled as expired; the schedule counts a miss (I7).
FIVE_S_SCHEDULED_EXPIRY_DAYS = env.int("FIVE_S_SCHEDULED_EXPIRY_DAYS", default=14)
# A printed paper audit not entered after this many days reminds its auditor daily.
FIVE_S_ENTRY_REMINDER_DAYS = env.int("FIVE_S_ENTRY_REMINDER_DAYS", default=2)
