"""scripts/deploy/backend.sh backup, restore and deploy: what must never lose data.

The real script runs with stand-ins for docker, sops, curl and rsync on PATH, so no Docker daemon is needed. The
docker stand-in keeps each "database" as a file; a dump is that file between a table of contents and an end mark.
"""

import fcntl
import hashlib
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from config.settings import base

ROOT = Path(base.__file__).resolve().parents[2]
WORKSPACE = "ws-a"
PASSWORD = "made-up-password"


def _real_compose() -> str | None:
    docker = shutil.which("docker")
    if docker and subprocess.run([docker, "compose", "version"], capture_output=True).returncode == 0:
        return docker
    return None


COMPOSE = _real_compose()

DOCKER = r"""
import json, os, pathlib, re, subprocess, sys

stub = pathlib.Path(os.environ["STUB_DIR"])
dbs = stub / "databases"
args = sys.argv[1:]
line = " ".join(args)
with open(stub / "docker.log", "a") as log:
    log.write(json.dumps(line) + "\n")
fail = os.environ.get("STUB_FAIL", "")
TOC = b"TOC\n1; 2 3 TABLE public django_migrations u\n4; 5 6 TABLE DATA public django_migrations u\n"
TOC += b"7; 0 0 ACL public TABLE django_migrations u\n"


def out(data):
    sys.stdout.buffer.write(data if isinstance(data, bytes) else data.encode() + b"\n")
    sys.exit(0)


def dotenv(path):
    values = {}
    for text in path.read_text().splitlines():
        found = re.fullmatch(r"\s*(?:export\s+)?(\w+)\s*=\s*(.*?)(?:\s+#.*)?\s*", text)
        if found:
            values[found[1]] = found[2].strip("'\"")
    return values


def config():
    if os.environ.get("STUB_REAL_DOCKER"):
        os.execv(os.environ["STUB_REAL_DOCKER"], ["docker", *args])
    state = pathlib.Path(os.environ["LABMANGO_STATE_DIR"])
    backend = {"POSTGRES_PORT": "5432", "NGINX_HTTP_PORT": "8081", "NGINX_HTTPS_PORT": "8443", "BACKUP_KEEP": "14",
               "BACKUP_KEEP_AUTOMATIC": "10", "POSTGRES_MAX_CONNECTIONS": "300"} | dotenv(state / ".backend")
    profiles = backend.get("COMPOSE_PROFILES", "").replace(" ", "").split(",")
    environment = dotenv(state / ".django") | dotenv(state / ".postgres")
    print("name: x\nservices:")
    optional = {"nginx": "nginx", "postgres": "postgres", "agent-command-signer": "agent-commands"}
    for name in ("django", "redis", *optional):
        if name in optional and not {optional[name], "*"} & set(profiles):
            continue
        print(f"  {name}:\n    environment:")
        for key, value in environment.items():
            print(f"      {key}: {json.dumps(value)}")
    print("x-backend-sh:")
    for key, value in backend.items():
        print(f"  {key}: {json.dumps(value)}")
    sys.exit(0)


def psql(sql):
    names = re.findall(r'"([^"]+)"', sql)
    if "pg_database_size" in sql:
        out(os.environ.get("STUB_DATABASE_BYTES", "4096"))
    if "to_regclass" in sql:
        out("f" if fail == "empty_database" else "t")
    if "rolsuper" in sql:
        out("t" if fail == "superuser" else "f")
    if "pg_get_userbyid" in sql:
        out("owner")
    if sql == "SELECT datname FROM pg_database":
        if fail == "undo_query":
            sys.exit(1)
        out("\n".join(sorted(path.name for path in dbs.iterdir())))
    if sql.startswith("CREATE DATABASE"):
        (dbs / re.match(r'CREATE DATABASE "?([\w-]+)', sql)[1]).write_bytes(b"")
    elif sql.startswith("BEGIN"):
        if fail == "rename_database":
            sys.exit(1)
        (dbs / names[0]).rename(dbs / names[1])
        (dbs / names[2]).rename(dbs / names[3])
    elif sql.startswith("DROP DATABASE"):
        (dbs / names[0]).unlink(missing_ok=True)
    elif "FROM pg_class" in sql:
        out("0" if fail == "table_count" else "1")
    elif "count(*)" in sql:
        out("5")
    sys.exit(0)


def listed(name):
    path = stub / name
    return path.read_text().split() if path.exists() else []


if args[0] == "compose":
    if args[-1] == "config":
        config()
    if "--wait" in args:
        (stub / "started").touch()
    sys.exit(0)
if args[0] == "inspect":
    wanted = args[2]
    if "State.Running" in wanted:
        out("true" if fail != "stopped_database" or (stub / "started").exists() else "false")
    if "State.Status" in wanted:
        (stub / "polls").open("a").write("x")
        crashed = fail == "crash_loop" and len((stub / "polls").read_text()) > 1
        out("restarting 7" if crashed else "exited 0" if fail == "exited" else "running 4")
    if "RestartCount" in wanted:
        out("4")
    if "Labels" in wanted:
        if args[-1] not in listed("containers"):
            sys.exit(1)
        out(args[-1] if args[-1] in listed("labelled") else "")
    if "Config.Image" in wanted:
        out("postgres:made-up")
    out("SENTRY_RELEASE=" + (stub / "release").read_text())
if args[:2] == ["volume", "ls"]:
    out("\n".join(listed("volumes")))
if args[0] == "ps":
    if "labmango.helper" in args[-1]:
        out("\n".join(listed("helpers")))
    if "--filter" in args:
        out("id" if args[-1].split("=")[-1] in listed("running") else "")
    out("\n".join(listed("containers")))
if args[0] == "rm":
    sys.exit(0)
if args[0] == "run" and "--detach" in args:
    for name in ("containers", "labelled"):
        (stub / name).open("a").write(args[args.index("--name") + 1] + "\n")
    out("id")
if args[0] == "run":
    state = args[args.index("--volume") + 1].removesuffix(":/state")
    command = [a.replace("/state", state) for a in args[args.index("-c"):]]
    sys.exit(subprocess.run(["sh", *command]).returncode)
assert args[0] == "exec", line
if "pg_isready" in args:
    sys.exit(0)
if "df" in args:
    free = os.environ.get("STUB_DOCKER_FREE_KB", "99999999")
    out(f"Filesystem 1024-blocks Used Available\nx 9 9 {free}")
if "stat" in args:
    out("other" if "STUB_DOCKER_FREE_KB" in os.environ else str(os.stat(stub).st_dev))
if "redis-cli" in args:
    sys.exit(1 if fail == "flush" else 0)
rest = args[1:]
options = ""
while rest[0].startswith("-"):
    if rest.pop(0) == "-e":
        options = rest.pop(0)
tool = rest[1:]
if tool[0] == "sh" and "labmango-grants" in tool[2]:
    sys.stdin.buffer.read()
    if "psql" in tool[2]:
        assert tool[4] == "owner", line
        if fail == "missing_role":
            print('psql:/tmp/labmango-grants.sql:9: ERROR:  role "grafana" does not exist', file=sys.stderr)
        if fail == "grants":
            print("Error response from daemon: made up", file=sys.stderr)
            sys.exit(1)
    sys.exit(0)
if tool[0] == "sh":  # as the administrator
    tool = tool[4:]
    role = "postgres"
else:
    role = tool[tool.index("-U") + 1] if "-U" in tool else ""
# What the app's role put into its database must never run as the administrator.
if "-d" in tool:
    allowed = tool[0] == "pg_dump" or (tool[tool.index("-d") + 1] == "postgres") == (role == "postgres")
    if not allowed or "-csearch_path=pg_catalog,pg_temp" not in options:
        with open(stub / "violations", "a") as violations:
            violations.write(line + "\n")
if tool[0] == "psql":
    psql(tool[-1])
if tool[0] == "pg_dump":
    data = TOC + (dbs / tool[tool.index("-d") + 1]).read_bytes()
    if fail == "dump_exit":
        sys.stdout.buffer.write(data + b"END")  # looks complete: only the exit code tells
        sys.exit(1)
    out(data if fail == "dump_cut_off" else data + b"END")
data = sys.stdin.buffer.read()
if "--list" in tool:
    out(data[:len(TOC)])
if not data.endswith(b"END"):
    sys.exit(1)
if "--file=/dev/null" in tool:
    sys.exit(0)
if fail == "pg_restore" or fail == "missing_role" and "--no-privileges" not in tool:
    sys.exit(1)
(dbs / tool[tool.index("-d") + 1]).write_bytes(data[len(TOC):-3])
"""


class Server:
    """One workspace server in a temporary folder."""

    def __init__(self, tmp_path: Path):
        self.repo = tmp_path / "repo"
        self.data = tmp_path / "srv"
        self.state = self.data / WORKSPACE
        self.media = self.state / "media"
        self.backups = self.state / "backups"
        self.stub = tmp_path / "stub"
        self.bin = tmp_path / "bin"
        (self.repo / "scripts" / "deploy").mkdir(parents=True)
        for name in ("backend.sh", "backup.sh"):
            shutil.copy(ROOT / "scripts" / "deploy" / name, self.repo / "scripts" / "deploy")
        shutil.copy(ROOT / "docker-compose.prod.yml", self.repo)
        (self.repo / "ssl_certificates").mkdir()
        (self.stub / "databases").mkdir(parents=True)
        self.bin.mkdir()
        self.tool("docker", DOCKER, sys.executable + " -I")
        self.tool("sops", 'while [ $# -gt 1 ]; do [ "$1" != --output ] || out=$2; shift; done; cp "$1" "$out"\n')
        for name in ("curl", "sleep"):
            self.tool(name, "exit 0\n")
        self.tool("chown", f'echo "$*" >> "{self.stub}/chown.log"\n')
        self.tool("git", f'cat "{self.stub}/checkout"\n')
        self.release("abc1234", "def5678")
        self.exists()
        self.media.joinpath("resources").mkdir(parents=True)
        self.configure()
        self.set_live("old")

    def tool(self, name: str, body: str, interpreter: str = "/bin/bash") -> None:
        path = self.bin / name
        path.write_text(f"#!{interpreter}\n{body}")
        path.chmod(0o755)

    def release(self, running: str, checkout: str) -> None:
        (self.stub / "release").write_text(running)
        (self.stub / "checkout").write_text(checkout + "\n")

    def exists(self, *, container: bool = True, volume: bool = True) -> None:
        """Whether this server has a PostgreSQL container and volume of the workspace."""
        (self.stub / "containers").write_text(f"labmango-{WORKSPACE}-postgres\n" if container else "")
        (self.stub / "volumes").write_text(f"labmango-{WORKSPACE}_postgres_data\n" if volume else "")

    def use_external_database(self, **backend: str) -> None:
        self.exists(container=False, volume=False)
        self.configure(profiles="", url_port=6432, **backend)

    def configure(self, *, profiles: str = "postgres", url_port: int = 5432, **backend: str) -> None:
        settings = {
            "BACKEND_NAME": WORKSPACE,
            "COMPOSE_PROFILES": profiles,
            "UVICORN_PORT": "9001",
            "REDIS_PORT": "6380",
        } | backend
        url = f"postgresql://owner:{PASSWORD}@127.0.0.1:{url_port}/labmango"
        encrypted = self.repo / ".envs" / ".production" / WORKSPACE
        encrypted.mkdir(parents=True, exist_ok=True)
        for name, values in {
            ".backend": settings,
            ".django": {"USE_MINIO": "False"},
            ".postgres": {
                "POSTGRES_DB": "labmango",
                "POSTGRES_USER": "owner",
                "POSTGRES_PASSWORD": PASSWORD,
                "DATABASE_URL": url,
            },
        }.items():
            text = "".join(f"{key}={value}\n" for key, value in values.items())
            (self.state / name).write_text(text)
            (encrypted / f"{name}.enc").write_text(text)

    def set_live(self, value: str) -> None:
        (self.stub / "databases" / "labmango").write_text(value)
        (self.media / "resources" / "a.png").write_text(value)

    def live(self) -> tuple[str, str]:
        database = (self.stub / "databases" / "labmango").read_text()
        return database, (self.media / "resources" / "a.png").read_text()

    def run(
        self, *args: str, fail: str = "", answer: str = "", stderr: int = subprocess.PIPE, **env: str
    ) -> subprocess.CompletedProcess[str]:
        (self.stub / "docker.log").unlink(missing_ok=True)
        environment = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "HOME": str(self.stub),
            "LABMANGO_DATA_DIR": str(self.data),
            "SOPS_AGE_KEY": "made-up",
            "STUB_DIR": str(self.stub),
            "STUB_FAIL": fail,
        } | env
        script = self.repo / "scripts" / "deploy" / "backend.sh"
        return subprocess.run(
            ["bash", str(script), *args],
            env=environment,
            input=answer,
            stdout=subprocess.PIPE,
            stderr=stderr,
            text=True,
            timeout=60,
        )

    def docker_calls(self) -> str:
        log = self.stub / "docker.log"
        lines = log.read_text().splitlines() if log.exists() else []
        # Without the calls that only read the configuration or list containers.
        return "\n".join(line for line in lines if not line.endswith(' config"') and not line.startswith('"ps '))

    def ids(self) -> list[str]:
        """Everything in the backups folder, unfinished backups included."""
        return sorted(os.listdir(self.backups)) if self.backups.exists() else []

    def backup(self) -> str:
        before = set(self.ids())
        result = self.run("backup", WORKSPACE)
        assert result.returncode == 0, result.stderr
        return (set(self.ids()) - before).pop()

    def add_backup(self, stamp: str, kind: str = "regular", **manifest: str) -> str:
        """An older backup with the same content; ``manifest`` changes values in its manifest."""
        name = f"{WORKSPACE}-{stamp}-{kind}"
        shutil.copytree(self.backups / self.template, self.backups / name)
        path = self.backups / name / "manifest"
        values = dict(line.split("=", 1) for line in path.read_text().splitlines()) | {"created": stamp} | manifest
        path.write_text("".join(f"{key}={value}\n" for key, value in values.items()))
        _rewrite_checksums(path.parent)
        return name

    @property
    def template(self) -> str:
        return next(name for name in self.ids() if name.startswith(WORKSPACE))

    def only_live_data_left(self) -> bool:
        leftovers = [*self.state.glob("media.*"), *self.state.glob(".restore-unfinished")]
        return os.listdir(self.stub / "databases") == ["labmango"] and not leftovers


@pytest.fixture
def server(tmp_path):
    server = Server(tmp_path)
    yield server
    # In every test: no tool may work in a database of the app as the administrator, or with a search_path of the app.
    assert not (server.stub / "violations").exists(), (server.stub / "violations").read_text()


START = "up -d --no-build --no-recreate"
STOP = "stop django celeryworker celerybeat"


def _last_compose_calls(server: Server) -> list[str]:
    lines = [line.strip('"') for line in server.docker_calls().splitlines()]
    return [line.split("/.backend ")[1] for line in lines if line.startswith("compose ")]


def _rewrite_checksums(folder: Path) -> None:
    names = [line.split("  ")[1] for line in (folder / "SHA256SUMS").read_text().splitlines()]
    lines = [f"{hashlib.sha256((folder / name).read_bytes()).hexdigest()}  {name}\n" for name in names]
    (folder / "SHA256SUMS").write_text("".join(lines))


# --- backup


def test_backup_is_complete_private_and_verified(server):
    folder = server.backups / server.backup()
    assert {path.name for path in folder.iterdir()} == {"manifest", "database.dump", "uploads.tar", "SHA256SUMS"}
    assert "release=abc1234" in (folder / "manifest").read_text()
    subprocess.run(["sha256sum", "--check", "--strict", "SHA256SUMS"], cwd=folder, check=True, capture_output=True)
    assert stat.S_IMODE(folder.stat().st_mode) == stat.S_IMODE(server.backups.stat().st_mode) == 0o700
    assert {stat.S_IMODE(path.stat().st_mode) for path in folder.iterdir()} == {0o600}


@pytest.mark.parametrize("fail", ["dump_exit", "dump_cut_off"])
def test_failed_dump_leaves_no_backup_and_deletes_none(server, fail):
    server.backup()
    server.add_backup("20200101T000000Z")
    server.configure(BACKUP_KEEP="1")
    before = server.ids()
    result = server.run("backup", WORKSPACE, fail=fail)
    assert result.returncode != 0
    assert server.ids() == before


@pytest.mark.parametrize(("failures", "succeeds"), [(1, True), (99, False)])
def test_uploads_that_change_during_the_archive_are_read_again(server, failures, succeeds):
    # GNU tar answers 1 for "file changed as we read it".
    count = server.stub / "tar"
    server.tool(
        "tar",
        f'/usr/bin/env -S PATH=/usr/bin:/bin tar "$@" || exit\ncase "$*" in *--create*) ;; *) exit 0 ;; esac\n'
        f'echo >> "{count}"; [ "$(wc -l < "{count}")" -gt {failures} ]\n',
    )
    result = server.run("backup", WORKSPACE)
    assert (result.returncode == 0) is succeeds
    assert len(server.ids()) == (1 if succeeds else 0)


def test_no_backup_when_the_disk_would_fill_up(server):
    server.tool("df", "printf 'Filesystem 1024-blocks Used Available\\nx 9 9 1000\\n'\n")
    result = server.run("backup", WORKSPACE)
    assert result.returncode != 0 and "not enough disk space" in result.stderr
    assert server.ids() == []


def test_second_run_is_refused_while_one_is_running(server):
    with open(server.state / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = server.run("backup", WORKSPACE, LABMANGO_LOCK_WAIT="0")
    assert result.returncode != 0 and "still running" in result.stderr
    assert server.ids() == []


def test_password_is_never_an_argument_or_printed(server):
    for command in (["backup", WORKSPACE], ["deploy", WORKSPACE]):
        result = server.run(*command)
        assert result.returncode == 0, result.stderr
        assert PASSWORD not in server.docker_calls() + result.stdout + result.stderr


# --- retention


def test_retention_keeps_the_newest_of_each_kind_and_touches_nothing_else(server):
    server.backup()
    old = [server.add_backup(f"2020010{day}T000000Z") for day in range(1, 4)]
    automatic = [server.add_backup(f"2020010{day}T000000Z", "before-deploy") for day in range(1, 4)]
    foreign = ["notes", f"{WORKSPACE}-20190101T000000Z-regular.keep", "ws-b-20190101T000000Z-regular"]
    for name in foreign:
        shutil.copytree(server.backups / old[0], server.backups / name)
    other_workspace = server.add_backup("20190102T000000Z")
    (server.backups / other_workspace / "manifest").write_text("workspace=ws-b\n")
    link = f"{WORKSPACE}-20190101T000000Z-regular"
    (server.backups / link).symlink_to(server.backups / "notes")

    server.configure(BACKUP_KEEP="2", BACKUP_KEEP_AUTOMATIC="1")
    new = server.backup()

    left = set(server.ids())
    assert {new, automatic[-1], *foreign, link, other_workspace} <= left
    assert not left & {*old, *automatic[:-1]}
    assert len(left) == 2 + 1 + len(foreign) + 2
    assert server.live() == ("old", "old")


def test_retention_keeps_the_newest_database_when_newer_backups_have_none(server):
    server.backup()
    server.use_external_database(BACKUP_KEEP="1")  # moved to an external database
    with_database = server.template
    uploads_only = server.backup()
    assert server.ids() == sorted([with_database, uploads_only])


def test_retries_of_a_bad_release_do_not_push_out_the_last_good_backup(server):
    server.configure(BACKUP_KEEP_AUTOMATIC="2")
    assert server.run("deploy", WORKSPACE).returncode == 0
    (good,) = server.ids()  # taken while the good release was running
    server.release("def5678", "def5678")
    retries = [server.add_backup(f"2020010{n}T000000Z", "before-deploy", release="def5678") for n in range(1, 6)]
    assert server.run("deploy", WORKSPACE).returncode == 0
    left = server.ids()
    assert good in left and retries[-1] in left
    assert len(left) == 3  # the newest two retries stay
    listing = server.run("backups", WORKSPACE).stdout
    assert "release abc1234, before deploying def5678" in listing


@pytest.mark.parametrize("value", ["0", "-1", "abc"])
def test_retention_must_keep_at_least_one(server, value):
    server.configure(BACKUP_KEEP=value)
    result = server.run("backup", WORKSPACE)
    assert result.returncode != 0 and server.ids() == []


# --- external database


def test_external_database_is_named_as_missing(server):
    server.use_external_database()
    folder = server.backups / server.backup()
    assert not (folder / "database.dump").exists() and (folder / "uploads.tar").exists()
    assert "database=external" in (folder / "manifest").read_text()
    assert "NOT in this backup" in server.run("backup", WORKSPACE).stderr


def _bundled_forms():
    return [
        {"COMPOSE_PROFILES": "postgres # the database"},
        {"COMPOSE_PROFILES": " nginx,postgres"},
        {"COMPOSE_PROFILES": "'postgres'"},
        {"COMPOSE_PROFILES": '"*"'},
        {"POSTGRES_PORT": "5432 # default"},
        {"export COMPOSE_PROFILES": "postgres"},
        {"POSTGRES_PORT": '"5432"'},
    ]


@pytest.mark.parametrize("form", _bundled_forms(), ids=str)
def test_every_way_to_enable_the_container_is_understood(server, form):
    # The first version read the files itself, took these for an external database and skipped it with exit code 0.
    server.configure(**form)
    if "export COMPOSE_PROFILES" in form:
        text = (server.state / ".backend").read_text().replace("COMPOSE_PROFILES=postgres\n", "", 1)
        (server.state / ".backend").write_text(text)
    assert (server.backups / server.backup() / "database.dump").exists()


@pytest.mark.skipif(not COMPOSE and not os.environ.get("CI"), reason="needs the docker compose command (no daemon)")
@pytest.mark.parametrize("form", _bundled_forms(), ids=str)
def test_real_compose_reads_the_same_configuration(server, form):
    assert COMPOSE, "docker compose is not installed"
    server.configure(**form)
    result = server.run("backup", WORKSPACE, STUB_REAL_DOCKER=COMPOSE)
    assert result.returncode == 0, result.stderr
    assert "database: included" in result.stderr


@pytest.mark.parametrize("command", ["backup", "deploy"])
@pytest.mark.parametrize(
    "case", ["wrong port", "profile missing", "profile misspelt", "only the volume", "profile, other database"]
)
def test_unused_bundled_database_stops_backup_and_deploy(server, case, command):
    if case == "wrong port":
        server.configure(url_port=6432)
    elif case == "profile, other database":
        server.exists(container=False, volume=False)
        server.configure(url_port=6432)
    else:
        server.exists(container=case != "only the volume")
        server.configure(profiles="postgress" if case == "profile misspelt" else "")
    result = server.run(command, WORKSPACE)
    assert result.returncode != 0 and "EXTERNAL_DATABASE=True" in result.stderr
    assert server.ids() == [] and "up -d" not in server.docker_calls()


@pytest.mark.parametrize("profiles", ["", "postgres"])
def test_external_database_can_be_declared_while_a_bundled_one_exists(server, profiles):
    server.configure(profiles=profiles, url_port=6432, EXTERNAL_DATABASE="True")
    result = server.run("deploy", WORKSPACE)
    assert result.returncode == 0, result.stderr
    (backup,) = server.ids()  # the uploads
    assert not (server.backups / backup / "database.dump").exists()
    assert ("still exists but" in result.stderr) is (profiles == "")


def test_external_declaration_that_contradicts_the_url_is_an_error(server):
    server.configure(EXTERNAL_DATABASE="True")
    result = server.run("backup", WORKSPACE)
    assert result.returncode != 0 and "remove the setting" in result.stderr


def test_nothing_to_back_up_is_a_failure(server):
    server.use_external_database()
    (server.state / ".django").write_text("USE_MINIO=True\n")
    result = server.run("backup", WORKSPACE)
    assert result.returncode != 0 and "nothing to back up" in result.stderr


# --- copy


def test_failed_copy_is_a_failure_and_keeps_the_local_backup(server):
    server.tool("rsync", "exit 1\n")
    server.configure(BACKUP_COPY_TO="backup@nas.example.test:/labmango")
    result = server.run("backup", WORKSPACE)
    assert result.returncode != 0 and "NOT copied" in result.stderr
    assert len(server.ids()) == 1


def test_unmounted_share_is_not_a_good_copy(server, tmp_path):
    # The mount point of an unmounted share is an ordinary folder on this server.
    share = tmp_path / "nas"
    share.mkdir()
    server.tool("rsync", "exit 0\n")
    server.configure(BACKUP_COPY_TO=str(share))
    result = server.run("backup", WORKSPACE)
    assert result.returncode != 0 and "Is the share mounted" in result.stderr
    (share / ".labmango-backups").touch()
    assert server.run("backup", WORKSPACE).returncode == 0


@pytest.mark.parametrize("target", ["/mnt/with space", "'/mnt/a$b'", "/mnt/a$b", f"/mnt/{'x' * 90} y"])
def test_copy_target_that_compose_would_change_is_refused(server, target):
    server.tool("rsync", "exit 0\n")
    server.configure(BACKUP_COPY_TO=target)
    result = server.run("backup", WORKSPACE, **({"STUB_REAL_DOCKER": COMPOSE} if COMPOSE else {}))
    assert result.returncode != 0 and "must not contain spaces or $" in result.stderr


def test_checksums_are_copied_last(server):
    server.tool("rsync", f'echo "$*" >> "{server.stub}/rsync.log"\n')
    server.configure(BACKUP_COPY_TO="backup@nas.example.test:/labmango")
    server.backup()
    first, second = (server.stub / "rsync.log").read_text().splitlines()
    assert "--exclude=SHA256SUMS" in first and "/SHA256SUMS " in second


# --- restore


def test_restore_replaces_database_and_uploads(server):
    backup = server.backup()
    server.set_live("new")
    result = server.run("restore", WORKSPACE, backup, answer=f"{WORKSPACE}\n")
    assert result.returncode == 0, result.stderr
    assert server.live() == ("old", "old")
    assert server.only_live_data_left()
    # The safety backup holds what was replaced, and restores it.
    safety = next(name for name in server.ids() if name.endswith("before-restore"))
    assert server.run("restore", WORKSPACE, safety, "--confirm", WORKSPACE).returncode == 0
    assert server.live() == ("new", "new")


@pytest.mark.parametrize(("args", "answer"), [([], ""), ([], "yes\n"), ([], "ws-b\n"), (["--confirm", "ws-b"], "")])
def test_restore_needs_the_workspace_name(server, args, answer):
    backup = server.backup()
    server.set_live("new")
    result = server.run("restore", WORKSPACE, backup, *args, answer=answer)
    assert result.returncode != 0 and "not confirmed" in result.stderr
    assert server.live() == ("new", "new")
    assert server.ids() == [backup]
    assert "compose" not in server.docker_calls()


@pytest.mark.parametrize("damage", ["database.dump", "uploads.tar", "manifest", "unlisted", "other workspace"])
@pytest.mark.parametrize("command", ["restore", "restore-test"])
def test_damaged_backup_is_refused_before_anything_happens(server, damage, command):
    backup = server.backup()
    folder = server.backups / backup
    if damage == "unlisted":
        sums = (folder / "SHA256SUMS").read_text().splitlines(keepends=True)
        (folder / "SHA256SUMS").write_text("".join(line for line in sums if "database.dump" not in line))
    elif damage == "other workspace":
        manifest = (folder / "manifest").read_text()
        (folder / "manifest").write_text(manifest.replace(f"workspace={WORKSPACE}", "workspace=ws-b"))
        _rewrite_checksums(folder)
    else:
        with open(folder / damage, "ab") as file:
            file.write(b"x")
    server.set_live("new")
    confirm = ["--confirm", WORKSPACE] if command == "restore" else []
    result = server.run(command, WORKSPACE, backup, *confirm)
    assert result.returncode != 0
    assert server.live() == ("new", "new")
    assert server.docker_calls() == ""


def test_failed_load_never_stops_the_app(server):
    backup = server.backup()
    server.set_live("new")
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE, fail="pg_restore")
    assert result.returncode != 0
    assert server.live() == ("new", "new") and server.only_live_data_left()
    assert " stop " not in server.docker_calls()


@pytest.mark.parametrize("step", ["database", "uploads"])
def test_failed_switch_puts_everything_back_and_starts_the_app(server, step):
    backup = server.backup()
    server.set_live("new")
    if step == "uploads":  # the database is already switched at this point
        server.tool("mv", 'case "$*" in *media.new-*) exit 1 ;; esac\nPATH=/usr/bin:/bin exec mv "$@"\n')
    fail = "rename_database" if step == "database" else ""
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE, fail=fail)
    assert result.returncode != 0
    assert server.live() == ("new", "new") and server.only_live_data_left()
    assert _last_compose_calls(server)[-3:] == [STOP, STOP, START]  # docker may still be stopping


def test_failed_safety_backup_stops_the_restore(server):
    backup = server.backup()
    server.set_live("new")
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE, fail="dump_exit")
    assert result.returncode != 0
    assert server.live() == ("new", "new") and server.ids() == [backup]


def test_safety_backup_does_not_push_out_the_backup_being_restored(server):
    server.backup()
    oldest = server.add_backup("20200101T000000Z", "before-restore")
    server.configure(BACKUP_KEEP_AUTOMATIC="1")
    server.set_live("new")
    result = server.run("restore", WORKSPACE, oldest, "--confirm", WORKSPACE)
    assert result.returncode == 0, result.stderr
    assert server.live() == ("old", "old") and oldest in server.ids()


def test_old_data_stays_when_the_app_does_not_become_ready(server):
    backup = server.backup()
    server.set_live("new")
    server.tool("curl", "exit 22\n")
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE, LABMANGO_READY_TIMEOUT="1")
    assert result.returncode != 0 and "old data kept" in result.stderr
    (old_uploads,) = server.state.glob("media.old-*")
    (old_database,) = (server.stub / "databases").glob("labmango_old_*")
    assert (old_uploads / "resources" / "a.png").read_text() == old_database.read_text() == "new"


def test_restore_loads_beside_the_live_data_and_switches_in_one_transaction(server):
    server.configure(profiles="nginx,postgres")
    server.tool("mv", f'echo "mv $*" >> "{server.stub}/docker.log"\nPATH=/usr/bin:/bin exec mv "$@"\n')
    backup = server.backup()
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE)
    assert result.returncode == 0, result.stderr
    calls = server.docker_calls().splitlines()

    def position(text: str) -> int:
        (found,) = [n for n, call in enumerate(calls) if text in call]
        return found

    create = position("CREATE DATABASE")
    assert "TEMPLATE template0 OWNER" in calls[create]
    load = position("pg_restore -U owner --exit-on-error")
    assert "pg_restore -U owner --exit-on-error --no-owner --no-privileges" in calls[load]
    stop = position("stop django celeryworker celerybeat nginx")
    switch = position("BEGIN; ")
    assert calls[switch].count("RENAME TO") == 2 and calls[switch].rstrip('"').endswith("COMMIT")
    flush = position("redis-cli FLUSHALL")
    start = position(START + '"')
    redis = position("--wait postgres redis")  # after "down", old tasks must not run before the queue is cleared
    # The queue last: until the uploads are switched, the app may still have to go back to the old data.
    uploads = max(n for n, call in enumerate(calls) if call.startswith("mv ") and call.endswith("/media"))
    assert redis < create < load < stop < switch < uploads < flush < start
    assert re.search(r"-R django:django \S*/media\.new-", (server.stub / "chown.log").read_text())
    assert "After a restore" in result.stderr


@pytest.mark.parametrize("fail", ["table_count", "flush"])
def test_incomplete_restore_is_not_left_live(server, fail):
    backup = server.backup()
    server.set_live("new")
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE, fail=fail)
    assert result.returncode != 0
    assert server.live() == ("new", "new") and server.only_live_data_left()
    if fail == "table_count":
        assert " stop " not in server.docker_calls()


def test_restore_without_safety_backup_keeps_the_old_data(server):
    backup = server.backup()
    server.set_live("new")
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE, "--no-safety-backup")
    assert result.returncode == 0 and server.ids() == [backup]
    (folder,) = server.state.glob("media.old-*")
    (database,) = (server.stub / "databases").glob("labmango_old_*")
    assert (folder / "resources" / "a.png").read_text() == database.read_text() == "new"
    assert folder.name in result.stderr and database.name in result.stderr


def test_restore_also_stops_the_command_signer(server):
    """It works in the database that is switched."""
    server.configure(profiles="postgres,agent-commands")
    result = server.run("restore", WORKSPACE, server.backup(), "--confirm", WORKSPACE)
    assert result.returncode == 0, result.stderr
    assert f"{STOP} agent-command-signer" in server.docker_calls()


def test_deploy_with_the_command_signer_needs_its_key(server):
    server.configure(profiles="postgres,agent-commands")
    result = server.run("deploy", WORKSPACE)
    assert result.returncode != 0 and "agent-command-key.pem" in result.stderr
    assert "up -d" not in server.docker_calls()


@pytest.mark.parametrize(
    "disk",
    [
        {"STUB_DOCKER_FREE_KB": "2000000"},  # the volume is on another disk
        {"DF": "2000000"},  # one disk for everything
    ],
    ids=["docker disk", "shared disk"],
)
def test_restore_needs_space_for_a_second_copy(server, disk):
    server.run("backup", WORKSPACE, STUB_DATABASE_BYTES="3000000000")
    (backup,) = server.ids()
    if "DF" in disk:
        server.tool("df", "printf 'x\\nx 9 9 2000000\\n'\n")
        disk = {"STUB_DOCKER_FREE_KB": "2000000"}
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE, "--no-safety-backup", **disk)
    assert result.returncode != 0 and "not enough disk space to restore" in result.stderr
    assert "CREATE DATABASE" not in server.docker_calls()


@pytest.mark.parametrize("signals", ["TERM", "HUP", "TERM HUP TERM"])
def test_interrupted_switch_is_undone(server, signals):
    backup = server.backup()
    server.set_live("new")
    kill = "".join(f"kill -{name} $PPID; " for name in signals.split())
    server.tool("mv", f'PATH=/usr/bin:/bin mv "$@" || exit\ncase "$*" in *media.new-*media) {kill};; esac\n')
    server.tool("sleep", f"{kill}exit 0\n")  # again during the clean-up
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE)
    assert result.returncode != 0
    assert server.live() == ("new", "new") and server.only_live_data_left()
    assert _last_compose_calls(server)[-3:] == [STOP, STOP, START]  # docker may still be stopping


def test_signals_during_the_undo_of_a_failure_do_not_cut_it_short(server):
    backup = server.backup()
    server.set_live("new")
    # The switch of the uploads fails; the terminal closes while the old ones are put back.
    server.tool(
        "mv",
        'case "$*" in *media.new-*/media) exit 1 ;; *media.old-*/media) kill -HUP $PPID; kill -INT $PPID ;; esac\n'
        'PATH=/usr/bin:/bin exec mv "$@"\n',
    )
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE)
    assert result.returncode != 0
    assert server.live() == ("new", "new") and server.only_live_data_left()
    assert _last_compose_calls(server)[-1] == START


def test_interrupted_wait_leaves_the_restored_data_running(server):
    backup = server.backup()
    server.set_live("new")
    server.tool("curl", "kill -HUP $PPID; exit 1\n")
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE)
    assert result.returncode != 0
    assert server.live() == ("old", "old")
    assert _last_compose_calls(server)[-1] == START
    log = (server.state / "restore.log").read_text()
    assert "is live" in log and "old data kept" in log and "old data kept" in result.stderr


@pytest.mark.parametrize("fail", ["", "rename_database"])
def test_closed_output_does_not_leave_the_app_stopped(server, fail):
    backup = server.backup()
    server.set_live("new")
    read_end, write_end = os.pipe()

    def read_until_the_app_stops() -> None:
        with os.fdopen(read_end) as output:
            for line in output:
                if "switching" in line:
                    return

    reader = threading.Thread(target=read_until_the_app_stops)
    reader.start()
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE, fail=fail, stderr=write_end)
    os.close(write_end)
    reader.join()
    assert (result.returncode == 0) is (fail == "")
    assert server.live() == (("new", "new") if fail else ("old", "old"))
    assert _last_compose_calls(server)[-1] == START
    assert (server.state / "restore.log").read_text()


@pytest.mark.parametrize("step", ["first", "second"])
def test_killed_restore_blocks_everything_that_would_start_or_save_mixed_data(server, step):
    backup = server.backup()
    server.set_live("new")
    pattern = "*media.old-*" if step == "first" else "*media.new-*/media"
    server.tool("mv", f'case "$*" in {pattern}) kill -9 $PPID; exit 1 ;; esac\nPATH=/usr/bin:/bin exec mv "$@"\n')
    assert server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE).returncode == -9
    marker = server.state / ".restore-unfinished"
    assert f"backup={backup}\ntime=" in marker.read_text()
    (server.stub / "docker.log").unlink()
    ids, settings = server.ids(), (server.state / ".django").stat().st_mtime_ns
    for args in (["deploy"], ["backup"], ["restart"], ["down"], ["restore", backup, "--confirm", WORKSPACE]):
        result = server.run(args[0], WORKSPACE, *args[1:])
        assert result.returncode != 0 and "An interrupted restore" in result.stderr, args
    assert server.docker_calls().count("compose") == 0 and " rm " not in server.docker_calls()
    assert server.ids() == ids and (server.state / ".django").stat().st_mtime_ns == settings
    for command in ("restore-test", "backups", "ps", "logs"):
        assert server.run(command, WORKSPACE).returncode == 0, command
    assert marker.exists()
    marker.unlink()
    assert server.run("restart", WORKSPACE).returncode == 0


def test_app_stays_stopped_when_nobody_knows_which_database_is_live(server):
    # Else it would write to the restored database with the old uploads, or the other way round.
    backup = server.backup()
    server.set_live("new")
    server.tool("mv", 'case "$*" in *media.new-*) exit 1 ;; esac\nPATH=/usr/bin:/bin exec mv "$@"\n')
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE, fail="undo_query")
    assert result.returncode != 0 and "stays stopped" in result.stderr
    assert _last_compose_calls(server)[-1].startswith("stop ")
    assert (server.state / ".restore-unfinished").exists()


def test_grants_that_could_not_be_tried_are_reported(server):
    backup = server.backup()
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE, fail="grants")
    assert result.returncode == 0, result.stderr
    assert "WARNING: the grants could not be restored" in result.stderr
    assert "grants could not be restored" not in server.run("restore-test", WORKSPACE, backup).stderr


def test_missing_role_does_not_stop_a_restore(server):
    backup = server.backup()
    server.set_live("new")
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE, fail="missing_role")
    assert result.returncode == 0, result.stderr
    assert server.live() == ("old", "old")
    assert "WARNING" in result.stderr and "were not restored: grafana." in result.stderr
    result = server.run("restore-test", WORKSPACE, backup, fail="missing_role")
    assert result.returncode == 0 and "these extra roles: grafana." in result.stderr
    assert "grafana" not in server.run("restore-test", WORKSPACE, backup).stderr


def test_uploads_on_their_own_mount_point_are_refused_before_the_app_stops(server):
    backup = server.backup()
    server.tool("mountpoint", 'case "$2" in */media) exit 0 ;; esac\nexit 1\n')
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE)
    assert result.returncode != 0 and "mount point" in result.stderr
    assert "compose" not in server.docker_calls() and server.ids() == [backup]


def test_containers_of_an_interrupted_step_are_removed(server):
    backup = server.backup()
    (server.stub / "helpers").write_text("1234abcd\n")
    assert server.run("backups", WORKSPACE).returncode == 0
    assert "rm --force" not in server.docker_calls()
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE, "--no-safety-backup", fail="pg_restore")
    assert result.returncode != 0
    calls = (server.stub / "docker.log").read_text()
    assert f"--filter label=labmango.helper={WORKSPACE}" in calls and "rm --force 1234abcd" in calls
    assert f"run --rm --label labmango.helper={WORKSPACE}" in calls


def test_restored_uploads_with_a_symbolic_link_are_refused(server):
    shutil.rmtree(server.media / "resources")
    (server.media / "resources").symlink_to(".")
    (server.media / "a.txt").write_text("x")
    backup = server.backup()
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE, "--no-safety-backup")
    assert result.returncode != 0 and "symbolic link" in result.stderr
    assert " stop " not in server.docker_calls()


def test_external_database_restores_the_uploads_only(server):
    server.use_external_database()
    backup = server.backup()
    server.set_live("new")
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE)
    assert result.returncode == 0, result.stderr
    assert server.live() == ("new", "old")
    assert "pg_" not in server.docker_calls() and "FLUSHALL" not in server.docker_calls()


def test_backup_with_a_database_is_refused_by_an_external_workspace(server):
    backup = server.backup()
    server.use_external_database()
    server.set_live("new")
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE)
    assert result.returncode != 0 and "uses an external one" in result.stderr
    assert server.live() == ("new", "new")


# --- restore test


@pytest.mark.parametrize("fail", ["", "pg_restore"])
def test_restore_test_uses_only_its_own_container(server, fail):
    backup = server.backup()
    server.set_live("new")
    result = server.run("restore-test", WORKSPACE, fail=fail)
    assert (result.returncode == 0) is (fail == ""), result.stderr
    if not fail:
        assert f"Restore test of {backup} passed" in result.stderr
    calls = server.docker_calls().splitlines()
    assert not [call for call in calls if f"labmango-{WORKSPACE}-postgres" in call or call.startswith('"compose')]
    (start,) = [call for call in calls if call.startswith('"run --detach')]
    assert "--network none" in start and "--publish" not in start
    assert calls[-1] == f'"rm --force --volumes labmango-{WORKSPACE}-restore-test"'
    assert server.live() == ("new", "new")


def test_restore_test_never_removes_a_container_it_did_not_make(server):
    server.backup()
    with open(server.stub / "containers", "a") as containers:
        containers.write(f"labmango-{WORKSPACE}-restore-test\n")  # without the label
    result = server.run("restore-test", WORKSPACE)
    assert result.returncode != 0 and "was not made by restore-test" in result.stderr
    assert "rm --force" not in server.docker_calls() and "run --detach" not in server.docker_calls()


def test_restore_test_says_when_the_database_in_use_is_not_covered(server):
    server.backup()
    bundled = server.add_backup("20200101T000000Z")
    server.use_external_database()
    shutil.rmtree(server.backups / server.ids()[-1])
    result = server.run("restore-test", WORKSPACE)
    assert result.returncode == 0, result.stderr
    assert "older than 2 days" in result.stderr and "does NOT cover" in result.stderr
    newest = server.backup()  # uploads only
    result = server.run("restore-test", WORKSPACE)
    assert newest in result.stderr and bundled not in result.stderr
    assert "Only the uploads were tested" in result.stderr and "passed" not in result.stderr


# --- deploy


def test_deploy_backs_up_before_the_new_release_starts(server):
    result = server.run("deploy", WORKSPACE)
    assert result.returncode == 0, result.stderr
    calls = server.docker_calls()
    assert calls.index("pg_dump") < calls.index("up -d --remove-orphans")
    assert [name for name in server.ids() if name.endswith("-before-deploy")] == server.ids() != []


def test_failed_backup_stops_the_deploy(server):
    result = server.run("deploy", WORKSPACE, fail="dump_exit")
    assert result.returncode != 0
    assert "up -d" not in server.docker_calls()


@pytest.mark.parametrize("case", ["external without uploads", "external with MinIO", "empty_database"])
def test_deploy_without_anything_to_back_up(server, case):
    if case != "empty_database":
        server.use_external_database()
    if case == "external without uploads":
        shutil.rmtree(server.media)
    if case == "external with MinIO":
        encrypted = server.repo / ".envs" / ".production" / WORKSPACE / ".django.enc"
        encrypted.write_text("USE_MINIO=True\n")
    result = server.run("deploy", WORKSPACE, fail=case)
    assert result.returncode == 0, result.stderr
    assert "up -d --remove-orphans" in server.docker_calls() and server.ids() == []


def test_folders_are_ready_before_the_containers_start(server):
    shutil.rmtree(server.media)
    server.tool("chown", f'echo "chown $*" >> "{server.stub}/docker.log"\n')
    assert server.run("deploy", WORKSPACE).returncode == 0
    assert (server.media / "resources").is_dir() and (server.media / "visual_models").is_dir()
    calls = server.docker_calls()
    assert calls.index("chown -R django:django media/visual_models") < calls.index("up -d --remove-orphans")


@pytest.mark.parametrize("folder", ["staticfiles", "media", "media/resources", "media/visual_models"])
def test_symbolic_link_instead_of_a_folder_stops_the_deploy(server, folder, tmp_path):
    # root would follow it, and nginx would publish another folder, for example all of media/.
    path = server.state / folder
    shutil.rmtree(path, ignore_errors=True)
    (tmp_path / "elsewhere").mkdir()
    path.symlink_to(tmp_path / "elsewhere")
    result = server.run("deploy", WORKSPACE)
    assert result.returncode != 0 and "symbolic link" in result.stderr
    assert "up -d" not in server.docker_calls() and not list((tmp_path / "elsewhere").iterdir())


def test_stopped_database_is_started_and_backed_up_before_deploy(server):
    server.exists(container=False)
    result = server.run("deploy", WORKSPACE, fail="stopped_database")
    assert result.returncode == 0, result.stderr
    assert _last_compose_calls(server)[1] == "up -d --wait postgres" and len(server.ids()) == 1


def test_external_deploy_backs_up_the_uploads_first(server):
    server.use_external_database()
    result = server.run("deploy", WORKSPACE)
    assert result.returncode == 0, result.stderr
    (backup,) = server.ids()
    assert (server.backups / backup / "uploads.tar").exists() and "NOT in this backup" in result.stderr


def test_deploy_stops_when_the_uploads_cannot_be_read(server):
    server.use_external_database()
    server.tool("find", "exit 1\n")
    result = server.run("deploy", WORKSPACE)
    assert result.returncode != 0 and "cannot read the uploads" in result.stderr
    assert "up -d" not in server.docker_calls()


def test_deploy_takes_the_locks_in_sorted_order(server):
    # Else "deploy a b" and "deploy b a" wait for each other.
    shutil.copytree(server.repo / ".envs" / ".production" / WORKSPACE, server.repo / ".envs" / ".production" / "ws-b")
    server.tool("flock", f'readlink "/proc/self/fd/$3" >> "{server.stub}/locks"; exit 0\n')
    server.run("deploy", "ws-b", WORKSPACE)
    locks = [Path(line).parent.name for line in (server.stub / "locks").read_text().splitlines()]
    assert locks == [WORKSPACE, "ws-b"]


@pytest.mark.parametrize(
    "command", [["deploy"], ["decrypt"], ["down"], ["restart"], ["restore", "--confirm", WORKSPACE]]
)
def test_running_job_keeps_others_out(server, command):
    backup = server.backup()
    (server.state / ".django").write_text("USE_MINIO=False\nUNCHANGED=1\n")
    args = [command[0], WORKSPACE, *([backup] if command[0] == "restore" else []), *command[1:]]
    with open(server.state / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = server.run(*args, LABMANGO_LOCK_WAIT="0")
    assert result.returncode != 0 and "still running" in result.stderr
    assert "UNCHANGED=1" in (server.state / ".django").read_text()  # deploy replaces it, but only with the lock
    assert not _last_compose_calls(server) and server.ids() == [backup]


@pytest.mark.parametrize("running", [True, False])
def test_port_of_another_running_workspace_is_refused(server, running):
    # GitHub deploys workspaces one by one, so the other one is known only from its folder on the server.
    other = server.data / "ws-b"
    shutil.copytree(server.state, other)
    text = (server.state / ".backend").read_text()
    (other / ".backend").write_text(text.replace("ws-a", "ws-b").replace("9001", "9002").replace("6380", "6381"))
    (server.stub / "running").write_text("labmango-ws-b\n" if running else "")
    result = server.run("deploy", WORKSPACE)
    assert (result.returncode != 0) is running, result.stderr
    if running:
        assert "port 5432 is used by both ws-b/POSTGRES_PORT and ws-a/POSTGRES_PORT" in result.stderr


@pytest.mark.parametrize(("maximum", "warns"), [("20", True), ("9999", False)])
def test_deploy_warns_when_the_pools_can_exceed_max_connections(server, maximum, warns):
    server.configure(POSTGRES_MAX_CONNECTIONS=maximum)
    result = server.run("deploy", WORKSPACE)
    assert result.returncode == 0 and ("database connections" in result.stderr) is warns


def test_deploy_warns_when_the_app_is_a_database_superuser(server):
    assert "superuser" in server.run("deploy", WORKSPACE, fail="superuser").stderr
    assert "superuser" not in server.run("deploy", WORKSPACE).stderr


@pytest.mark.parametrize(
    ("old", "new"),
    [("POSTGRES_USER=owner", "POSTGRES_USER=postgres"), ("POSTGRES_DB=labmango", "POSTGRES_DB=other")],
)
def test_first_start_is_refused_with_settings_that_cannot_work(server, old, new):
    server.exists(container=False, volume=False)
    encrypted = server.repo / ".envs" / ".production" / WORKSPACE / ".postgres.enc"
    encrypted.write_text(encrypted.read_text().replace(old, new))
    result = server.run("deploy", WORKSPACE, fail="stopped_database")
    assert result.returncode != 0 and "up -d" not in server.docker_calls()


@pytest.mark.parametrize(
    ("curl", "fail", "message"),
    [("0", "", "ready"), ("22", "exited", "not running"), ("22", "crash_loop", "crashing")],
)
def test_wait_ready_gives_up_early_when_the_container_does_not_run(server, curl, fail, message):
    server.tool("curl", f"exit {curl}\n")
    result = server.run("wait-ready", WORKSPACE, fail=fail, LABMANGO_READY_TIMEOUT="30")
    assert (result.returncode == 0) is (curl == "0") and message in result.stderr


def test_backup_that_cannot_reach_the_disk_is_no_backup(server):
    server.tool("sync", "exit 1\n")
    assert server.run("backup", WORKSPACE).returncode != 0
    assert server.ids() == []


def test_long_dump_is_not_cut_off_by_statement_timeout(server):
    server.backup()
    (dump,) = [line for line in server.docker_calls().splitlines() if "pg_dump" in line]
    assert "PGOPTIONS=-cstatement_timeout=0" in dump
