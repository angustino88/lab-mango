"""Rules of docker-compose.prod.yml that keep data, disk space and private uploads safe."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from config.settings import base

ROOT = Path(base.__file__).resolve().parents[2]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8"))
SERVICES = COMPOSE["services"]
APP_SERVICES = ("django", "celeryworker", "celerybeat")
TEMPLATES = ROOT / ".envs" / ".production"


def _mounts(service: str) -> dict[str, dict]:
    """Mounts by container path, short and long syntax alike."""
    mounts = {}
    for volume in SERVICES[service].get("volumes", []):
        if isinstance(volume, str):
            source, target = re.sub(r":ro$", "", volume).rsplit(":", 1)
            volume = {"source": source, "target": target, "read_only": volume.endswith(":ro")}
        mounts[volume["target"]] = volume
    return mounts


def _postgres_settings() -> dict[str, str]:
    command = SERVICES["postgres"]["command"]
    return dict(value.split("=", 1) for flag, value in zip(command, command[1:], strict=False) if flag == "-c")


def _default(expression: str) -> str:
    match = re.fullmatch(r"\$\{[A-Z_]+:-([^}]+)\}", expression)
    assert match, expression
    return match.group(1)


def _template_values(name: str) -> dict[str, str]:
    lines = (TEMPLATES / name).read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if re.match(r"[A-Z_]+=", line))


@pytest.mark.parametrize("service", APP_SERVICES)
def test_app_containers_share_the_uploads_folder(service):
    media = _mounts(service)["/app/media"]
    assert media["source"].endswith("/media")
    assert media["bind"]["create_host_path"] is False  # Docker would create it owned by root: uploads fail
    assert not media.get("read_only")


def test_nginx_mounts_only_the_public_upload_folders_read_only():
    state = {target: mount for target, mount in _mounts("nginx").items() if "LABMANGO_STATE_DIR" in mount["source"]}
    # Nothing else: the state folder also holds the secrets, the private uploads and the backups.
    uploads = {"/srv/uploads/media/resources", "/srv/uploads/media/visual_models"}
    assert set(state) == uploads | {"/etc/nginx/ssl", "/static"}
    assert all(mount["read_only"] for mount in state.values())
    assert all(state[target]["source"].endswith(target.removeprefix("/srv/uploads")) for target in uploads)


@pytest.mark.parametrize("service", sorted(SERVICES))
def test_every_service_rotates_its_logs(service):
    options = SERVICES[service]["logging"]["options"]
    assert options["max-size"] and int(options["max-file"]) >= 1


def test_database_and_queue_are_on_named_volumes():
    assert _mounts("postgres")["/var/lib/postgresql"]["source"] == "postgres_data"
    assert _mounts("redis")["/data"]["source"] == "redis_data"
    assert {"postgres_data", "redis_data"} <= set(COMPOSE["volumes"])
    command = SERVICES["redis"]["command"]
    assert command[command.index("--appendonly") + 1] == "yes"


def test_postgres_settings_match_the_documented_ones():
    settings = _postgres_settings()
    assert settings["timezone"] == "UTC"
    assert settings["idle_in_transaction_session_timeout"] == "5min"
    assert settings["statement_timeout"] == "10min"
    web = int(_template_values(".django.example")["WEB_CONCURRENCY"])
    pool = int(_template_values(".postgres.example")["DB_POOL_MAX_SIZE"])
    # docs/architecture/database-connections.md: 8 Celery processes, 1 beat, 10 for administration.
    assert int(_default(settings["max_connections"])) >= (web + 8 + 1) * pool + 10
    assert SERVICES["postgres"]["mem_limit"] and SERVICES["postgres"]["shm_size"]
    assert SERVICES["postgres"]["stop_grace_period"]


def test_postgres_and_redis_are_reachable_from_the_server_only():
    for service in ("postgres", "redis"):
        assert all(port.startswith("127.0.0.1:") for port in SERVICES[service]["ports"])


def test_health_checks():
    assert "-h 127.0.0.1" in SERVICES["postgres"]["healthcheck"]["test"][1]  # not ready during initdb
    assert "redis-cli ping" in SERVICES["redis"]["healthcheck"]["test"][1]
    check = SERVICES["django"]["healthcheck"]
    assert "X-Forwarded-Proto: https" in check["test"][1]  # else SECURE_SSL_REDIRECT answers 301
    assert "/health/ready" in check["test"][1]
    assert check["start_period"] == "30m"  # a first deploy runs every migration before Uvicorn starts
    # The Celery services inherit the django service; they do not run Uvicorn.
    for service in ("celeryworker", "celerybeat", "agent-command-signer"):
        assert SERVICES[service]["healthcheck"] == {"disable": True}


@pytest.mark.parametrize("service", (*APP_SERVICES, "agent-command-signer"))
def test_app_waits_for_the_bundled_database_only_when_it_is_used(service):
    assert SERVICES["postgres"]["profiles"] == ["postgres"]
    assert SERVICES[service]["depends_on"]["postgres"] == {"condition": "service_healthy", "required": False}


def test_app_role_is_not_the_database_administrator():
    # The app containers load .postgres too, so nothing in it may log in as a superuser.
    postgres = SERVICES["postgres"]
    assert "POSTGRES_USER=postgres; exec docker-entrypoint.sh" in postgres["entrypoint"][2]
    script = _mounts("postgres")["/docker-entrypoint-initdb.d/init-app-role.sh"]
    assert script["read_only"]
    path = ROOT / script["source"]
    text = path.read_text(encoding="utf-8")
    assert "LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE" in text and "ALTER ROLE postgres PASSWORD NULL" in text
    assert path.stat().st_mode & 0o444 == 0o444  # the image reads it as user postgres


def test_helper_script_sees_the_defaults_that_are_used():
    text = (ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    for key, value in COMPOSE["x-backend-sh"].items():
        used = set(re.findall(rf"\$\{{{key}:-([^}}]*)\}}", text))
        assert used == {value.removeprefix(f"${{{key}:-").removesuffix("}")}, key


def test_templates_default_to_the_bundled_database():
    backend = _template_values(".backend.example")
    postgres = _template_values(".postgres.example")
    assert set(backend["COMPOSE_PROFILES"].split(",")) == {"nginx", "postgres"}
    assert f"@127.0.0.1:{backend['POSTGRES_PORT']}/{postgres['POSTGRES_DB']}" in postgres["DATABASE_URL"]
    assert postgres["DB_PGBOUNCER_TRANSACTION_POOLING"] == "False"


# --- backup container (profile "backup")

BUCKET_KEYS = ("BACKUP_S3_ACCESS_KEY", "BACKUP_S3_SECRET_KEY")


def test_backup_container_has_few_rights():
    backup = SERVICES["backup"]
    assert backup["profiles"] == ["backup"]
    # With DAC_READ_SEARCH a container can read files of the server that are not mounted into it.
    assert backup["cap_drop"] == ["ALL"] and "cap_add" not in backup
    assert backup["user"] == "${LABMANGO_APP_USER:-65534:65534}"
    assert backup["security_opt"] == ["no-new-privileges:true"] and backup["read_only"] is True
    assert "privileged" not in backup and backup["mem_limit"]
    # Not the state folder, which holds all secrets, and not the Docker socket, which is root on the server.
    mounts = _mounts("backup")
    assert {target: mount["source"] for target, mount in mounts.items()} == {
        "/workspace/media": "${LABMANGO_STATE_DIR}/media",
        "/workspace/.lock": "${LABMANGO_STATE_DIR}/.lock",
        "/staging": "backup_staging",
    }
    for target in ("/workspace/media", "/workspace/.lock"):
        assert mounts[target]["read_only"] and mounts[target]["bind"]["create_host_path"] is False
    assert backup["env_file"] == ["${LABMANGO_STATE_DIR}/.postgres"]
    assert "backup_staging" in COMPOSE["volumes"]


def test_backup_container_is_unhealthy_after_a_failure():
    command = SERVICES["backup"]["healthcheck"]["test"][1]
    script = (ROOT / "compose/production/backup/s3-backup.sh").read_text(encoding="utf-8")
    for name in ("failed", "unreadable"):
        assert f"[ ! -e /staging/{name} ]" in command and f"\n{name}=$staging/{name}\n" in script
    assert "[ -w /staging ]" in command  # a folder that is closed to this user would look empty


def test_default_time_exists_once_every_night():
    """Clocks change between 01:00 and 03:00, so a backup at 02:30 would be missed or come twice."""
    script = (ROOT / "compose/production/backup/s3-backup.sh").read_text(encoding="utf-8")
    assert SERVICES["backup"]["environment"]["BACKUP_SCHEDULE"] == "${BACKUP_SCHEDULE:-30 3 * * *}"
    assert "${BACKUP_SCHEDULE:-30 3 * * *}" in script


def test_only_the_backup_container_gets_the_keys_of_the_bucket():
    assert all(key in SERVICES["backup"]["environment"] for key in BUCKET_KEYS)
    for name, service in {**SERVICES, "x-backend-sh": COMPOSE["x-backend-sh"]}.items():
        assert name == "backup" or "BACKUP_S3" not in str(service), name


def test_backup_image_has_the_version_of_the_database():
    version = _default(SERVICES["postgres"]["image"])
    assert SERVICES["backup"]["environment"]["BACKUP_POSTGRES_IMAGE"] == SERVICES["postgres"]["image"]
    assert _default(SERVICES["backup"]["build"]["args"]["BACKUP_BASE_IMAGE"]) == version
    dockerfile = (ROOT / "compose/production/backup/Dockerfile").read_text(encoding="utf-8")
    assert f"ARG BACKUP_BASE_IMAGE={version}\n" in dockerfile


def _real_compose() -> str | None:
    docker = shutil.which("docker")
    if docker and subprocess.run([docker, "compose", "version"], capture_output=True).returncode == 0:
        return docker
    return None


def _render(folder: Path, settings: str, **variables: str) -> dict:
    docker = _real_compose()
    assert docker, "docker compose is not installed"
    for name in (".django", ".postgres"):
        (folder / name).write_text("A=1\n")
    (folder / ".backend").write_text("UVICORN_PORT=9001\nREDIS_PORT=6380\n" + settings)
    result = subprocess.run(
        [docker, "compose", "--file", "docker-compose.prod.yml", "--env-file", str(folder / ".backend"), "config"],
        cwd=ROOT,
        env={"PATH": os.environ["PATH"], "HOME": str(folder), "BACKEND_NAME": "ws-a"}
        | {"LABMANGO_STATE_DIR": str(folder)}
        | variables,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return yaml.safe_load(result.stdout)


needs_compose = pytest.mark.skipif(
    not _real_compose() and not os.environ.get("CI"), reason="needs the docker compose command (no daemon)"
)


@needs_compose
def test_settings_reach_the_backup_container(tmp_path):
    settings = (
        "COMPOSE_PROFILES=backup\nBACKUP_TIMEZONE=Europe/Berlin\nBACKUP_SCHEDULE='0 */6 * * *'\n"
        "BACKUP_S3_KEEP_DAYS=7\nBACKUP_S3_MAX_HOURS=9\nBACKUP_S3_SECRET_KEY='a$b#c'\n"
    )
    told = {"LABMANGO_BACKUP_DATABASE": "external", "LABMANGO_BACKUP_UPLOADS": "minio", "LABMANGO_APP_USER": "100:101"}
    backup = _render(tmp_path, settings, **told)["services"]["backup"]
    expected = {
        "TZ": "Europe/Berlin",
        "BACKUP_SCHEDULE": "0 */6 * * *",
        "BACKUP_S3_KEEP_DAYS": "7",
        "BACKUP_S3_MAX_HOURS": "9",
        "BACKUP_S3_SECRET_KEY": "a$$b#c",  # Compose prints $ as $$
        "BACKUP_DATABASE": "external",
        "BACKUP_UPLOADS": "minio",
    }
    assert expected.items() <= backup["environment"].items()
    assert backup["user"] == "100:101" and backup["network_mode"] == "host" and backup["restart"] == "unless-stopped"
    del told["LABMANGO_APP_USER"]
    assert _render(tmp_path, settings, **told)["services"]["backup"]["user"] == "65534:65534"


@needs_compose
@pytest.mark.parametrize("enabled", [False, True])
def test_rendered_services_with_and_without_the_backup_profile(tmp_path, enabled):
    settings = f"COMPOSE_PROFILES=nginx,postgres{',backup' if enabled else ''}\n"
    rendered = _render(tmp_path, settings + "".join(f"{key}=made-up-{key}\n" for key in BUCKET_KEYS))
    default = {"django", "celeryworker", "celerybeat", "redis", "nginx", "postgres"}
    assert set(rendered["services"]) == default | ({"backup"} if enabled else set())
    for name, service in rendered["services"].items():
        assert ("made-up-BACKUP_S3" in str(service)) is (name == "backup"), name
    assert ("backup_staging" in rendered["volumes"]) is enabled
