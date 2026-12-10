# ============================================================
# Stage 1: OS base with Python 3.14 + uv
# ============================================================
FROM python:3.14-slim-bookworm AS python-base

# Configure Bosch PyPI mirror (credentials should be passed as build args in CI)
ARG PIP_INDEX_URL=""
ARG PIP_EXTRA_INDEX_URL=""

# Make uv use the image's Python 3.14 and never download its own interpreter
ENV UV_PYTHON=/usr/local/bin/python3.14 \
    UV_PYTHON_DOWNLOADS=never

RUN apt-get update && apt-get install --no-install-recommends -y \
        build-essential \
        curl \
    && rm -rf /var/lib/apt/lists/*

# Install uv via pip (respects Bosch PyPI mirror if PIP_INDEX_URL is set)
RUN python -m pip install --upgrade pip uv

# ============================================================
# Stage 2: Build — install Python dependencies
# ============================================================
FROM python-base AS build-stage

ARG BUILD_ENVIRONMENT=local

WORKDIR /app

# Build venv at /opt/venv so shebangs point to the correct final path
ENV UV_PROJECT_ENVIRONMENT=/opt/venv

# Copy dependency manifests and install with uv
COPY pyproject.toml uv.lock ./
COPY packages/drf-api-contracts ./packages/drf-api-contracts
RUN uv sync --frozen --group dev --no-install-project

# ============================================================
# Stage 3: Run — final dev image
# ============================================================
FROM python-base AS run-stage

ARG APP_HOME=/app

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONPATH=${APP_HOME}

WORKDIR ${APP_HOME}

# Install system runtime deps (psycopg[binary] bundles libpq; keep gettext for i18n)
RUN apt-get update && apt-get install --no-install-recommends -y \
    ca-certificates \
    gettext \
    git \
    sudo \
    bash-completion \
    nano \
    ssh \
    && rm -rf /var/lib/apt/lists/*

# Bosch CA certificates for corporate TLS inspection / Microsoft AAD JWKS access
COPY ./ssl_certifactes/RB_IssuingCA_RSA_G21.crt \
    /usr/local/share/ca-certificates/RB_IssuingCA_RSA_G21.crt

COPY ./ssl_certifactes/RB_RootCA_RSA_G01.crt \
    /usr/local/share/ca-certificates/RB_RootCA_RSA_G01.crt

RUN update-ca-certificates

# Devcontainer: create a non-root user
RUN groupadd --gid 1000 dev-user \
    && useradd --uid 1000 --gid dev-user --shell /bin/bash --create-home dev-user \
    && echo "dev-user ALL=(root) NOPASSWD:ALL" > /etc/sudoers.d/dev-user \
    && chmod 0440 /etc/sudoers.d/dev-user

# Copy installed venv from build stage (outside /app to avoid volume mount override)
COPY --from=build-stage /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"

COPY --chown=dev-user:dev-user ./compose/local/django/entrypoint /entrypoint
RUN sed -i 's/\r$//g' /entrypoint && chmod +x /entrypoint

COPY --chown=dev-user:dev-user ./compose/local/django/start /start
RUN sed -i 's/\r$//g' /start && chmod +x /start

COPY --chown=dev-user:dev-user ./compose/local/django/celery/worker/start /start-celeryworker
RUN sed -i 's/\r$//g' /start-celeryworker && chmod +x /start-celeryworker

COPY --chown=dev-user:dev-user ./compose/local/django/celery/beat/start /start-celerybeat
RUN sed -i 's/\r$//g' /start-celerybeat && chmod +x /start-celerybeat

COPY --chown=dev-user:dev-user . ${APP_HOME}

ENTRYPOINT ["/entrypoint"]