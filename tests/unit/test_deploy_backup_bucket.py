"""Backups in a bucket: compose/production/backup/s3-backup.sh and the commands of backend.sh that use it.

The real scripts run with stand-ins on PATH, so neither Docker nor an S3 server is needed: a folder is the bucket, and
"docker exec labmango-ws-a-backup" runs the script of the container on the same temporary server.
"""

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from config.settings import base
from tests.unit.test_deploy_backup_restore import START, STOP, WORKSPACE, Server

ROOT = Path(base.__file__).resolve().parents[2]
ACCESS_KEY = "made-up-access-key"
SECRET_KEY = "made-up/secret+key"
SETTINGS: dict[str, Any] = {
    "BACKUP_S3_ENDPOINT": "https://minio.example.test:9000",
    "BACKUP_S3_BUCKET": "labmango",
    "BACKUP_S3_ACCESS_KEY": ACCESS_KEY,
    "BACKUP_S3_SECRET_KEY": SECRET_KEY,
}
FILES = {"manifest", "database.dump", "uploads.tar", "SHA256SUMS"}

# Adds the backup service to the stand-in for docker of the other test module.
DOCKER = r"""
import os, pathlib, subprocess, sys

stub = pathlib.Path(os.environ["STUB_DIR"])
args = sys.argv[1:]
if args[:2] == ["exec", "labmango-ws-a-backup"]:
    with open(stub / "container.log", "a") as log:
        log.write(" ".join(args[2:]) + "\n")
    sys.exit(subprocess.run([stub / "container", *args[3:]]).returncode)
# The staging volume: its real owner cannot be tested here.
if args[0] == "run" and "labmango-ws-a_backup_staging:/staging" in args:
    with open(stub / "volume.log", "a") as log:
        log.write(" ".join(args) + "\n")
    sys.exit(0)
if args[0] == "compose" and "up" in args:
    (stub / "environment").write_text("".join(f"{k}={v}\n" for k, v in os.environ.items() if k.startswith("LABMANGO_")))
    # Compose starts nothing when one image is missing.
    services = [arg for arg in args[args.index("up") + 1:] if not arg.startswith("-")]
    if os.environ.get("STUB_FAIL") == "no_backup_image" and ("backup" in services or not services):
        sys.exit("No such image: labmango-backup:ws-a")
if args[0] == "inspect" and args[-1] == "labmango-ws-a-backup":
    print("false" if os.environ.get("STUB_FAIL") == "stopped_container" else "true")
    sys.exit(0)
base = [sys.executable, "-I", stub / "docker-base", *args]
if args[0] != "compose" or args[-1] != "config":
    os.execv(sys.executable, base)
text = subprocess.run(base, stdout=subprocess.PIPE, text=True, check=True).stdout
state = pathlib.Path(os.environ["LABMANGO_STATE_DIR"])
backend = dict(line.split("=", 1) for line in (state / ".backend").read_text().splitlines())
postgres = dict(line.split("=", 1) for line in (state / ".postgres").read_text().splitlines())
if "backup" in backend["COMPOSE_PROFILES"].split(","):
    values = {"BACKUP_S3_KEEP_DAYS": "14", "BACKUP_S3_MAX_HOURS": "6", "BACKUP_SCHEDULE": "30 3 * * *"}
    values |= {key: value for key, value in backend.items() if key.startswith("BACK")} | postgres
    values["TZ"] = backend.get("BACKUP_TIMEZONE", "UTC")
    block = "".join(f"      {key}: {value}\n" for key, value in values.items())
    text = text.replace("services:\n", f"services:\n  backup:\n    environment:\n{block}")
print(text, end="")
"""

# The commands the script uses, on a folder. The real rclone was tried against a real MinIO by hand.
RCLONE = r"""
import fcntl, os, pathlib, shutil, sys, time

stub = pathlib.Path(os.environ["STUB_DIR"])
fail = os.environ.get("STUB_FAIL", "")
args = sys.argv[1:]
with open(stub / "rclone.log", "a") as log:
    log.write(" ".join(args) + "\n")
assert os.environ["RCLONE_CONFIG"] == "/dev/null"
assert os.environ["RCLONE_CONFIG_STORE_SECRET_ACCESS_KEY"] == os.environ["BACKUP_S3_SECRET_KEY"]


def path(remote):
    return stub / "buckets" / remote.removeprefix("store:")


def refuse():
    print("NOTICE: AccessDenied", file=sys.stderr)
    sys.exit(3)  # as rclone when the bucket is missing; for the script 3 means that only the clean-up failed


command = args[0]
if command == "lsf":
    if fail == "list":
        refuse()
    assert args[1].endswith("/"), "rclone would look outside the folder of the workspace"
    for file in sorted(path(args[1]).rglob("*")):
        if file.is_file():
            size = f"0+EUID[$(touch {stub}/executed)0]" if fail == "size" else file.stat().st_size
            name = file.relative_to(path(args[1]))
            print(f"{size};{name}" if "--format" in args else name)
elif command == "copy":
    with open(pathlib.Path(os.environ["BACKUP_WORKSPACE_DIR"]) / ".lock") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # fails when the script still holds it
    assert args[args.index("--exclude") + 1] == "/SHA256SUMS"
    path(args[2]).mkdir(parents=True)
    for file in sorted(pathlib.Path(args[1]).iterdir()):
        if file.name != "SHA256SUMS":
            shutil.copy(file, path(args[2]))
            if fail in ("upload", "upload_and_delete"):
                refuse()
    if fail == "hang":
        (stub / "hanging").touch()
        time.sleep(60)
elif command == "copyto":
    if fail == "upload_last":
        refuse()
    shutil.copy(args[1], path(args[2]))
elif command == "deletefile":
    if fail in ("delete", "upload_and_delete"):
        refuse()
    if not path(args[1]).exists():
        sys.exit(4)
    path(args[1]).unlink()
elif command == "delete":
    assert args[args.index("--include") + 1] == "/{manifest,database.dump,uploads.tar}"
    if fail in ("delete_rest", "upload_and_delete"):
        refuse()
    for name in ("manifest", "database.dump", "uploads.tar"):
        (path(args[1]) / name).unlink(missing_ok=True)
    if path(args[1]).exists() and not any(path(args[1]).iterdir()):
        path(args[1]).rmdir()
elif command == "cat":
    # The real one answers 0 without output when there is no such object.
    data = path(args[1]).read_bytes() if path(args[1]).is_file() else b""
    if fail == "cut_off" and args[1].endswith("uploads.tar"):
        data = data[:-100]
    sys.stdout.buffer.write(data)
    sys.exit(1 if fail == "download" and args[1].endswith("database.dump") else 0)
else:
    sys.exit(f"unexpected: {args}")
"""

PSQL = r"""
import os, pathlib, sys

fail = os.environ.get("STUB_FAIL", "")
sql = sys.argv[-1]
if fail == "database_down":
    sys.exit(2)
if "to_regclass" in sql:
    print("f" if fail == "no_migrations" else "t")
elif "EXISTS" in sql:
    # Each table is asked for by its name.
    print("f" if fail == "no_users" and "FROM public.users_user" in sql or fail == "no_rows" and "FROM public.django_migrations" in sql else "t")
elif "server_version_num" in sql:
    print("170004" if fail == "other_version" else "180007")
elif "pg_database_size" in sql:
    print("4096000" if fail == "big_database" else "4096")
elif "pg_get_userbyid" in sql:
    print("owner")
else:
    sys.exit(f"unexpected: {sql}")
"""

# The same dump format as in the stand-in for docker.
PG_DUMP = r"""
import fcntl, json, os, pathlib, signal, sys, time

stub = pathlib.Path(os.environ["STUB_DIR"])
fail = os.environ.get("STUB_FAIL", "")
if sys.argv[1] == "--version":
    print("pg_dump (PostgreSQL) 18.7")
    sys.exit(0)
with open(pathlib.Path(os.environ["BACKUP_WORKSPACE_DIR"]) / ".lock") as lock:
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        pass
    else:
        sys.exit("the workspace is not locked")
(stub / "pg_dump.json").write_text(json.dumps({"args": sys.argv[1:], **{k: v for k, v in os.environ.items() if k[:2] == "PG"}}))
if fail == "database_hangs":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)  # the real one tries to cancel its query, for which it waits too
    time.sleep(60)
toc = b"TOC\n1; 2 3 TABLE public django_migrations u\n4; 5 6 TABLE DATA public django_migrations u\n"
toc += b"7; 0 0 ACL public TABLE django_migrations u\n"
data = toc + (stub / "databases" / os.environ["PGDATABASE"]).read_bytes()
(file,) = [a.removeprefix("--file=") for a in sys.argv if a.startswith("--file=")]
pathlib.Path(file).write_bytes(data if fail == "dump_cut_off" else data + b"END")
sys.exit(1 if fail == "dump_exit" else 0)
"""

PG_RESTORE = r"""
import pathlib, sys

data = pathlib.Path(sys.argv[-1]).read_bytes()
if "--list" in sys.argv:
    print(data.decode())
elif not data.endswith(b"END"):
    sys.exit(1)
"""


class BucketServer(Server):
    """A workspace server whose backup container saves to a folder."""

    def __init__(self, tmp_path: Path):
        super().__init__(tmp_path)
        script = self.repo / "compose" / "production" / "backup"
        script.mkdir(parents=True)
        shutil.copy(ROOT / "compose" / "production" / "backup" / "s3-backup.sh", script)
        self.script = script / "s3-backup.sh"
        (self.bin / "docker").rename(self.stub / "docker-base")
        self.tool("docker", DOCKER, sys.executable + " -I")
        self.bucket = self.stub / "buckets" / "labmango"
        (self.bucket / WORKSPACE).mkdir(parents=True)
        self.staging = tmp_path / "staging"
        self.staging.mkdir()
        self.tools = tmp_path / "container-bin"
        self.tools.mkdir()
        for name, body in {"rclone": RCLONE, "psql": PSQL, "pg_dump": PG_DUMP, "pg_restore": PG_RESTORE}.items():
            self.container_tool(name, body, sys.executable + " -I")
        self.container_tool("sleep", "exit 0\n")
        (self.state / ".lock").touch()
        runner = self.stub / "container"
        runner.write_text(f'#!/bin/bash\nPATH="{self.tools}:/usr/bin:/bin" exec bash "{self.script}" "$@"\n')
        runner.chmod(0o755)
        self.configure(profiles="postgres,backup", **SETTINGS)

    def container_tool(self, name: str, body: str, interpreter: str = "/bin/bash") -> None:
        path = self.tools / name
        path.write_text(f"#!{interpreter}\n{body}")
        path.chmod(0o755)

    def container_exists(self) -> None:
        with open(self.stub / "containers", "a") as containers:
            containers.write(f"labmango-{WORKSPACE}-backup\n")

    def compose_calls(self) -> list[str]:
        """What backend.sh told Docker Compose, without the configuration files."""
        lines = [line.strip('"') for line in self.docker_calls().splitlines()]
        return [line.split("/.backend ")[1] for line in lines if "/.backend " in line]

    def processes(self) -> list[str]:
        """Programs of this server that still run."""
        found = subprocess.run(["pgrep", "--full", str(self.stub.parent)], capture_output=True, text=True)
        return found.stdout.split()

    def is_locked(self) -> bool:
        with open(self.state / ".lock") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
        return False

    def environment(self, **env: str) -> dict[str, str]:
        """What docker-compose.prod.yml gives the container."""
        return {
            "STUB_DIR": str(self.stub),
            "BACKEND_NAME": WORKSPACE,
            "DATABASE_URL": "postgresql://owner:made%2Dup@127.0.0.1:5432/labmango",
            "BACKUP_DATABASE": "included",
            "BACKUP_UPLOADS": "included",
            "BACKUP_RELEASE": "abc1234",
            "BACKUP_POSTGRES_IMAGE": "postgres:made-up",
            "BACKUP_WORKSPACE_DIR": str(self.state),
            "BACKUP_STAGING_DIR": str(self.staging),
            "LABMANGO_LOCK_WAIT": "0",
            "TZ": "UTC",
            **SETTINGS,
        } | env

    def run(self, *args: str, **options) -> subprocess.CompletedProcess[str]:
        # The commands of the host reach the container with its own environment, like docker exec.
        return super().run(*args, **(self.environment(LABMANGO_LOCK_WAIT="0") | options))

    def container(self, *args: str, fail: str = "", **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(self.stub / "container"), *args],
            env=self.environment(STUB_FAIL=fail, **env),
            capture_output=True,
            text=True,
            timeout=60,
        )

    def remote(self, workspace: str = WORKSPACE) -> set[str]:
        folder = self.bucket / workspace
        return {path.name for path in folder.iterdir()} if folder.exists() else set()

    def save(self) -> str:
        before = self.remote()
        result = self.container("now")
        assert result.returncode == 0, result.stderr
        (name,) = self.remote() - before
        return name

    def add_remote(self, *, days: float, workspace: str = WORKSPACE, complete: bool = True, folder: str = "") -> str:
        stamp = (datetime.now(UTC) - timedelta(days=days)).strftime("%Y%m%dT%H%M%SZ")
        name = f"{workspace}-{stamp}-regular"
        path = self.bucket / (folder or workspace) / name
        path.mkdir(parents=True)
        for file in FILES if complete else FILES - {"SHA256SUMS"}:
            (path / file).write_text("x")
        return name

    @property
    def unhealthy(self) -> bool:
        return any((self.staging / name).exists() for name in ("failed", "unreadable"))

    def staged(self) -> list[str]:
        return [path.name for path in self.staging.glob("run.*")]

    def log(self, name: str) -> str:
        path = self.stub / name
        return path.read_text() if path.exists() else ""


@pytest.fixture
def server(tmp_path):
    server = BucketServer(tmp_path)
    yield server
    assert not (server.stub / "violations").exists()
    left = server.processes()
    subprocess.run(["pkill", "--signal", "KILL", "--full", str(tmp_path)])
    assert not left


# --- one backup


def test_backup_from_the_bucket_restores_a_server_without_backups(server):
    """What the container writes, the restore of backend.sh accepts: both use the same format."""
    result = server.run("backup-now", WORKSPACE)
    assert result.returncode == 0, result.stderr
    (backup,) = server.remote()
    assert {path.name for path in (server.bucket / WORKSPACE / backup).iterdir()} == FILES
    assert server.ids() == [] and server.staged() == [] and not server.unhealthy
    server.set_live("new")
    assert server.run("remote-backups", WORKSPACE).stdout.split("  ")[0] == backup
    result = server.run("fetch", WORKSPACE, backup)
    assert result.returncode == 0, result.stderr
    assert server.ids() == [backup]
    folder = server.backups / backup
    assert {path.stat().st_mode & 0o777 for path in folder.iterdir()} == {0o600} and folder.stat().st_mode & 0o77 == 0
    result = server.run("restore-test", WORKSPACE, backup)
    assert result.returncode == 0 and "passed" in result.stderr, result.stderr
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE)
    assert result.returncode == 0, result.stderr
    assert server.live() == ("old", "old")


def test_manifest_has_the_same_values_as_a_backup_on_the_server(server):
    remote = (server.bucket / WORKSPACE / server.save() / "manifest").read_text().splitlines()
    local = (server.backups / server.backup() / "manifest").read_text().splitlines()
    assert [line for line in remote if "created=" not in line] == [line for line in local if "created=" not in line]


def test_checksums_are_uploaded_last(server):
    backup = server.save()
    uploads = [line for line in server.log("rclone.log").splitlines() if line.startswith("copy")]
    assert len(uploads) == 2 and uploads[0].startswith("copy ") and "--exclude /SHA256SUMS" in uploads[0]
    assert uploads[1].endswith(f"/{backup}/SHA256SUMS")


@pytest.mark.parametrize(
    "fail",
    ["list", "size", "database_down", "other_version", "dump_exit", "dump_cut_off", "upload", "upload_last"],
)
def test_failed_backup_is_loud_and_deletes_nothing(server, fail):
    old = {server.add_remote(days=days) for days in (20, 30, 40, 50, 60)}
    listed = server.container("list").stdout
    result = server.container("now", fail=fail)
    assert result.returncode not in (0, 3) and "ERROR" in result.stderr
    assert server.unhealthy and server.staged() == []
    # The unfinished upload is gone again, or every new try would leave one more.
    assert server.remote() == old
    assert server.container("list").stdout == listed
    assert all(len(os.listdir(server.bucket / WORKSPACE / name)) == len(FILES) for name in old)
    if fail not in ("upload", "upload_last"):
        assert "copy" not in server.log("rclone.log") and "delete" not in server.log("rclone.log")
    server.save()
    assert not server.unhealthy


def test_unfinished_upload_that_cannot_be_deleted_is_not_in_the_list(server):
    good = server.save()
    result = server.container("now", fail="upload_and_delete")
    assert result.returncode == 1 and "may still be in the bucket" in result.stderr
    assert len(server.remote()) == 2 and server.container("list").stdout.split()[0] == good


def test_unfinished_upload_of_a_killed_run_is_deleted_by_the_next(server):
    unfinished = server.add_remote(days=1, complete=False)
    (server.staging / "uploading").write_text(f"{unfinished}\n")
    (server.staging / "run.20260101T000000Z").mkdir()
    (server.staging / "run.20260101T000000Z" / "database.dump").write_text("x")
    new = server.save()
    assert server.remote() == {new} and server.staged() == [] and not (server.staging / "uploading").exists()


@pytest.mark.parametrize("fail", ["database_down", "list"])
def test_complete_backup_is_never_deleted_as_unfinished(server, fail):
    """Killed after the last file, or a power cut: the note says unfinished, but the backup is good."""
    good = server.save()
    (server.staging / "uploading").write_text(f"{good}\n")
    result = server.container("now", fail=fail)
    assert result.returncode == 1 and server.remote() == {good}
    # A bucket that cannot be read says nothing about the backup: the next run looks again.
    assert (server.staging / "uploading").exists() is (fail == "list")
    assert server.container("list").stdout.split()[0] == good
    assert (server.bucket / WORKSPACE / good / "database.dump").exists()


def test_unfinished_upload_is_deleted_when_the_bucket_answers_again(server):
    unfinished = server.add_remote(days=1, complete=False)
    (server.staging / "uploading").write_text(f"{unfinished}\n")
    assert server.container("now", fail="list").returncode == 1 and server.remote() == {unfinished}
    new = server.save()
    assert server.remote() == {new}


def test_size_from_the_bucket_is_never_run_as_code(server):
    server.add_remote(days=1)
    result = server.container("list", fail="size")
    assert result.returncode == 1 and result.stdout == "" and not (server.stub / "executed").exists()


def test_damaged_staging_is_not_uploaded(server):
    server.container_tool(
        "sha256sum",
        'case "$*" in *--check*) exec /usr/bin/sha256sum "$@" ;; esac\n/usr/bin/sha256sum "$@" | sed "s/^..../0000/"\n',
    )
    result = server.container("now")
    assert result.returncode == 1 and "checksum mismatch" in result.stderr and server.remote() == set()


def test_staged_files_are_private(server):
    server.container_tool(
        "sha256sum", f'stat -c "%a %n" "$PWD" "$PWD"/* >> "{server.stub}/modes"\nexec /usr/bin/sha256sum "$@"\n'
    )
    server.save()
    modes = server.log("modes").splitlines()
    assert len(modes) >= 4 and all(re.match(r"[67]00 ", line) for line in modes)


def test_dump_arguments(server):
    result = server.container("now", DATABASE_URL="postgresql://owner:x@db.example.test/labmango")
    assert result.returncode == 0, result.stderr
    dump = json.loads(server.log("pg_dump.json"))
    assert {"--format=custom", "--no-password", "--lock-wait-timeout=10min"} <= set(dump["args"])
    assert dump["PGPORT"] == "5432"


def test_uploads_folder_that_a_restore_replaced_is_refused(server):
    mounts = server.stub / "mountinfo"
    for source, good in (
        ("/srv/ws-a/media", True),
        ("/srv/ws-a/media.old-20260601T000000Z", False),
        ("/x//deleted", False),
    ):
        mounts.write_text(f"36 35 98:0 {source} {server.state}/media ro - ext4 /dev/vda ro\n")
        result = server.container("now", BACKUP_MOUNTINFO=str(mounts))
        assert (result.returncode == 0) is good, source
    assert "a restore has replaced the uploads folder" in result.stderr and len(server.remote()) == 1


# --- time limits


def test_hung_database_gives_the_lock_back(server):
    begin = time.monotonic()
    result = server.container("now", fail="database_hangs", BACKUP_READ_SECONDS="1")
    assert time.monotonic() - begin < 30  # by itself it would end after 60
    assert result.returncode == 1 and "reading the data took longer" in result.stderr
    assert server.unhealthy and server.processes() == [] and not server.is_locked() and server.staged() == []


def test_hung_bucket_ends_the_whole_run(server):
    begin = time.monotonic()
    result = server.container("now", fail="hang", BACKUP_MAX_SECONDS="2")
    assert time.monotonic() - begin < 30  # by itself it would end after 60
    assert result.returncode == 1 and "the backup was stopped, because it took longer" in result.stderr
    assert (server.stub / "hanging").exists() and server.processes() == []
    assert server.unhealthy and server.remote() == set() and server.staged() == []


def test_uploads_that_cannot_be_read_are_a_failure(server):
    server.container_tool("tar", "echo 'tar: a.png: Cannot open' >&2; exit 2\n")
    result = server.container("now")
    assert result.returncode != 0 and "cannot archive the uploads" in result.stderr
    assert server.remote() == set() and server.unhealthy


def test_exit_code_of_a_tool_is_not_taken_for_a_complete_backup(server):
    # 3 tells the schedule not to try again, and rclone uses it too.
    server.container_tool("mkdir", "exit 3\n")
    assert server.container("now").returncode == 1 and server.unhealthy


@pytest.mark.parametrize(("failures", "succeeds"), [(1, True), (99, False)])
def test_uploads_that_change_during_the_archive_are_read_again(server, failures, succeeds):
    count = server.stub / "tar"
    server.container_tool(
        "tar",
        f'/usr/bin/env -S PATH=/usr/bin:/bin tar "$@" || exit\ncase "$*" in *--create*) ;; *) exit 0 ;; esac\n'
        f'echo >> "{count}"; [ "$(wc -l < "{count}")" -gt {failures} ]\n',
    )
    assert (server.container("now").returncode == 0) is succeeds
    assert len(server.remote()) == succeeds


@pytest.mark.parametrize("big", ["database", "uploads"])
def test_staging_disk_is_not_filled(server, big):
    # 1 GB and 1000 KB are free: enough without the big part.
    server.container_tool("df", "printf 'Filesystem 1024-blocks Used Available\\nx 9 9 1049576\\n'\n")
    server.save()
    (server.stub / "pg_dump.json").unlink()
    shutil.rmtree(server.bucket / WORKSPACE)
    (server.bucket / WORKSPACE).mkdir()
    if big == "uploads":
        (server.media / "big").write_bytes(os.urandom(2_000_000))
    result = server.container("now", fail="big_database" if big == "database" else "")
    assert result.returncode != 0 and "not enough disk space" in result.stderr
    assert server.remote() == set() and not (server.stub / "pg_dump.json").exists()


def test_secrets_are_in_no_argument_and_no_message(server):
    password = "p@ss/w%rd\\x+1"
    url = "postgresql://owner:p%40ss%2Fw%25rd%5Cx+1@127.0.0.1:5432/labmango?sslmode=disable"
    output = ""
    for fail in ("", "list", "upload", "dump_exit", "database_down"):
        result = server.container("now", fail=fail, DATABASE_URL=url)
        output += result.stdout + result.stderr
    arguments = server.log("rclone.log") + str(list(server.staging.rglob("*")))
    for secret in (ACCESS_KEY, SECRET_KEY, password, "p%40ss"):
        assert secret not in output + arguments
    seen = json.loads(server.log("pg_dump.json"))
    assert seen["PGPASSWORD"] == password and password not in " ".join(seen["args"])
    assert (seen["PGUSER"], seen["PGHOST"], seen["PGPORT"], seen["PGDATABASE"]) == (
        "owner",
        "127.0.0.1",
        "5432",
        "labmango",
    )
    assert "-cstatement_timeout=0" in seen["PGOPTIONS"] and "search_path=pg_catalog" in seen["PGOPTIONS"]


def test_external_database_saves_the_uploads_and_warns(server):
    result = server.container("now", BACKUP_DATABASE="external", DATABASE_URL="")
    assert result.returncode == 0 and "is NOT in this backup" in result.stderr, result.stderr
    (backup,) = server.remote()
    assert {path.name for path in (server.bucket / WORKSPACE / backup).iterdir()} == FILES - {"database.dump"}


def test_uploads_in_minio_save_the_database_and_warn(server):
    result = server.container("now", BACKUP_UPLOADS="minio")
    assert result.returncode == 0 and "are NOT in this backup" in result.stderr, result.stderr
    (backup,) = server.remote()
    assert {path.name for path in (server.bucket / WORKSPACE / backup).iterdir()} == FILES - {"uploads.tar"}


# --- a server without data


@pytest.mark.parametrize("fail", ["no_migrations", "no_rows", "no_users", "no uploads"])
@pytest.mark.parametrize("has_backups", [True, False])
def test_empty_server_never_makes_the_newest_backup(server, fail, has_backups):
    if has_backups:
        server.add_remote(days=40)
    else:
        server.add_remote(days=99, complete=False)  # nothing is deleted without a new backup
        server.add_remote(days=1, workspace="ws", folder="ws")
    before = server.remote()
    env = {}
    if fail == "no uploads":
        env = {"BACKUP_DATABASE": "external"}
        (server.media / "resources" / "a.png").unlink()
    result = server.container("now", fail=fail, **env)
    assert server.remote() == before
    assert (result.returncode != 0) is has_backups is server.unhealthy, result.stderr
    assert ("Restore first" if has_backups else "has no data yet") in result.stderr


# --- retention


def test_retention_deletes_only_old_backups_of_this_workspace(server):
    recent = {server.add_remote(days=days) for days in (1, 13.9)}
    old = {server.add_remote(days=days) for days in (14.1, 30)}
    old_unfinished = server.add_remote(days=15, complete=False)
    recent_unfinished = server.add_remote(days=2, complete=False)
    # Neighbours: "ws" is the beginning of "ws-a", "ws-a-b" goes on after it.
    others = {name: server.add_remote(days=99, workspace=name) for name in ("ws", "ws-a-b")}
    foreign = {
        server.add_remote(days=99, workspace="ws-a-b", folder=WORKSPACE),
        server.add_remote(days=99, workspace="ws", folder=WORKSPACE),
        "notes",
        f"{WORKSPACE}-20200101T000000Z-regular.keep",
        f"{WORKSPACE}-20200101T000000Z-before-deploy",
    }
    for name in foreign:
        (server.bucket / WORKSPACE / name).mkdir(exist_ok=True)
        for file in FILES:
            (server.bucket / WORKSPACE / name / file).write_text("x")
    nested = server.bucket / WORKSPACE / "archive" / f"{WORKSPACE}-20200101T000000Z-regular"
    shutil.copytree(server.bucket / WORKSPACE / f"{WORKSPACE}-20200101T000000Z-before-deploy", nested)
    foreign.add("archive")
    extra = server.add_remote(days=50)
    (server.bucket / WORKSPACE / extra / "my-notes.txt").write_text("x")

    new = server.save()

    assert server.remote() == {new, recent_unfinished, extra} | recent | foreign
    assert not old & server.remote() and old_unfinished not in server.remote()
    assert os.listdir(server.bucket / WORKSPACE / extra) == ["my-notes.txt"]
    assert {path.name for path in nested.iterdir()} == FILES
    assert all(server.remote(name) == {backup} for name, backup in others.items())
    assert {path.name for path in (server.bucket / "ws" / others["ws"]).iterdir()} == FILES
    assert {line.split()[0] for line in server.container("list").stdout.splitlines()} == {new} | recent


def test_retention_keeps_the_newest_three_however_old(server):
    old = [server.add_remote(days=days) for days in (100, 200, 300, 400)]
    unfinished = server.add_remote(days=90, complete=False)  # does not count as one of the three
    new = server.save()
    assert server.remote() == {new, *old[:2]} and unfinished not in server.remote()


def test_retention_keeps_the_newest_database_when_newer_backups_have_none(server):
    """As on the server: after a move to an external database the newer ones hold the uploads only."""
    older, newest = (server.add_remote(days=days) for days in (200, 100))
    uploads_only = {server.add_remote(days=days) for days in (20, 30, 40)}
    for name in uploads_only:
        (server.bucket / WORKSPACE / name / "database.dump").unlink()
    result = server.container("now", BACKUP_DATABASE="external")
    assert result.returncode == 0, result.stderr
    left = server.remote()
    assert newest in left and older not in left and len(left) == 4  # the newest three, and this one


def test_retention_can_be_left_to_the_bucket(server):
    old = {server.add_remote(days=days) for days in (100, 200, 300, 400)}
    result = server.container("now", BACKUP_S3_KEEP_DAYS="0")
    assert result.returncode == 0 and old < server.remote()
    assert "delete" not in server.log("rclone.log")


@pytest.mark.parametrize("fail", ["delete", "delete_rest"])
def test_failed_retention_is_reported_but_the_backup_counts(server, fail):
    for days in (100, 200, 300, 400):
        server.add_remote(days=days)
    before = datetime.now(UTC)
    result = server.container("now", fail=fail)
    assert result.returncode == 3 and "could not be deleted" in result.stderr and server.unhealthy
    after = datetime.now(UTC)
    newest = server.container("list").stdout.split()[0]
    assert before.strftime("%Y%m%d") <= newest[5:13] <= after.strftime("%Y%m%d")
    # A half-deleted backup is not in the list: its checksums went first.
    listed = {line.split()[0] for line in server.container("list").stdout.splitlines()}
    for name in listed:
        assert {path.name for path in (server.bucket / WORKSPACE / name).iterdir()} == FILES


# --- lock (the stand-ins check that it is held during pg_dump and free during the upload)


def test_backup_waits_for_a_deploy_or_a_restore(server):
    with open(server.state / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = server.container("now")
        assert result.returncode != 0 and "still running" in result.stderr
    assert server.remote() == set() and not (server.stub / "pg_dump.json").exists()


def test_lock_is_held_while_the_uploads_are_read(server):
    server.container_tool(
        "tar",
        f'case "$*" in *--create*) ! flock --nonblock "{server.state}/.lock" true || exit 2 ;; esac\nexec /usr/bin/tar "$@"\n',
    )
    server.save()


def test_two_backups_to_the_bucket_do_not_run_together(server):
    with open(server.staging / "lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = server.container("now")
    assert result.returncode != 0 and "another backup" in result.stderr
    assert server.remote() == set() and not server.unhealthy  # the running one decides


# --- schedule


def _schedule(
    server: BucketServer, *, start: str, hours: float, fail: str = "", pause: int = 600, reading: int = 0, **env: str
):
    """Run the scheduler with a clock that only "sleep" moves, and each look at it by ``reading`` seconds.

    The short pause between two looks at the clock counts as ``pause`` seconds, or the tests would take long.
    """
    clock = server.stub / "clock"
    begin = int(datetime.fromisoformat(start).timestamp())
    clock.write_text(str(begin))
    server.container_tool(
        "date",
        f'now=$(cat "{clock}"); [ "$*" != +%s ] || echo $((now + {reading})) > "{clock}"\ncase "$*" in *-d*) set -- "$@" ;; *) set -- -d "@$now" "$@" ;; esac\n'
        'exec /usr/bin/date "$@"\n',
    )
    server.container_tool(
        "sleep",
        f'echo "$1" >> "{server.stub}/sleep.log"; step=$1; [ "$1" != 20 ] || step={pause}\n'
        f'now=$(($(cat "{clock}") + step)); echo "$now" > "{clock}.new"; mv "{clock}.new" "{clock}"\n'
        f'[ "$now" -lt {begin + int(hours * 3600)} ] || kill -TERM $PPID\n',
    )
    return server.container("schedule", fail=fail, **env)


def _times(server: BucketServer) -> list[str]:
    return sorted(name.split("-")[2] for name in server.remote())


def _put(server: BucketServer, stamp: str) -> None:
    path = server.bucket / WORKSPACE / f"{WORKSPACE}-{stamp}-regular"
    path.mkdir()
    for name in FILES:
        (path / name).write_text("x")


def test_schedule_makes_up_a_missed_backup_and_then_keeps_to_the_times(server):
    _put(server, "20260530T033000Z")
    result = _schedule(server, start="2026-06-01T12:00:00+00:00", hours=40)
    assert result.returncode == 0, result.stderr
    _, missed, first, second = _times(server)
    assert missed == "20260601T120500Z"  # some minutes after the start, when the migrations of a deploy are over
    assert first.startswith("20260602T033") and second.startswith("20260603T033")


def test_schedule_does_not_repeat_a_backup_after_a_restart(server):
    _put(server, "20260601T033010Z")
    result = _schedule(server, start="2026-06-01T12:00:00+00:00", hours=10)
    assert result.returncode == 0 and len(server.remote()) == 1
    assert "Next backup: 2026-06-02 03:30" in result.stderr


def test_schedule_uses_the_time_zone(server):
    _put(server, "20260601T013000Z")
    _schedule(server, start="2026-06-01T12:00:00+00:00", hours=16, TZ="Europe/Berlin")
    assert _times(server)[1].startswith("20260602T013")  # 03:30 in summer


def test_schedule_waits_longer_after_each_failure(server):
    _put(server, "20260530T033000Z")
    result = _schedule(server, start="2026-06-01T12:00:00+00:00", hours=15.5, fail="upload")
    assert server.log("sleep.log").split() == ["300", "900", "1800", "3600", "7200", "14400", "14400", "14400"]
    assert "Next try in 15 minutes" in result.stderr and "Next try in 240 minutes" in result.stderr
    assert server.unhealthy and len(server.remote()) == 1


def test_schedule_begins_with_15_minutes_again_after_a_success(server):
    _put(server, "20260530T033000Z")
    # The second and the fourth try succeed.
    server.container_tool("real-rclone", RCLONE, sys.executable + " -I")
    server.container_tool(
        "rclone",
        f'tries="{server.stub}/tries"; [ "$1" != copy ] || echo >> "$tries"\n'
        '[ "$1" = copy ] && [ $(($(wc -l < "$tries") % 2)) = 1 ] && exit 1\nexec real-rclone "$@"\n',
    )
    _schedule(server, start="2026-06-01T12:00:00+00:00", hours=18)
    assert [pause for pause in server.log("sleep.log").split() if pause != "20"] == ["300", "900", "900"]
    assert len(server.remote()) == 3 and not server.unhealthy


def test_bucket_that_is_down_at_the_start_is_asked_every_15_minutes(server):
    result = _schedule(server, start="2026-06-01T12:00:00+00:00", hours=2, fail="list")
    assert server.unhealthy and set(server.log("sleep.log").split()) == {"900"}
    assert "cannot read the bucket" in result.stderr


@pytest.mark.parametrize("real_failure", [False, True])
def test_bucket_that_answers_again_ends_only_its_own_alarm(server, real_failure):
    _put(server, "20260601T033000Z")
    (server.staging / "unreadable").touch()
    if real_failure:
        (server.staging / "failed").touch()
    _schedule(server, start="2026-06-01T12:00:00+00:00", hours=1)
    assert server.unhealthy is real_failure


@pytest.mark.parametrize("second", [0, 20, 40])
def test_schedule_loses_no_minute_while_it_works(server, second):
    """A minute that began between two looks at the clock of one round was never compared with the schedule."""
    _put(server, "20260601T033000Z")
    start = f"2026-06-02T03:28:{second:02}+00:00"
    _schedule(server, start=start, hours=0.3, pause=20, reading=40)
    assert len(server.remote()) == 2


@pytest.mark.parametrize(("last", "backups"), [("20260510T000000Z", 1), ("20260420T000000Z", 2)])
def test_schedule_does_not_wait_when_there_is_no_backup_of_the_last_31_days(server, last, backups):
    _put(server, last)
    _schedule(server, start="2026-06-01T12:00:00+00:00", hours=1, BACKUP_SCHEDULE="0 0 1 1 *")
    assert len(server.remote()) == backups


def test_schedule_makes_up_an_unfinished_backup_after_a_restart(server):
    _put(server, "20260531T033000Z")
    _put(server, "20260601T033000Z")
    (server.bucket / WORKSPACE / f"{WORKSPACE}-20260601T033000Z-regular" / "SHA256SUMS").unlink()
    _schedule(server, start="2026-06-01T04:00:00+00:00", hours=2)
    assert _times(server)[-1] == "20260601T040500Z"


@pytest.mark.parametrize(
    ("text", "zone", "start", "expected"),
    [
        ("0 3 * * 7", "UTC", "2026-06-01T12:00", "2026-06-07 03:00"),
        ("0 3 * * 0", "UTC", "2026-06-01T12:00", "2026-06-07 03:00"),
        ("0 0 * * 5", "UTC", "2026-06-01T12:00", "2026-06-05 00:00"),
        ("0 0 13 * *", "UTC", "2026-06-01T12:00", "2026-06-13 00:00"),
        ("0 0 13 * 1", "UTC", "2026-06-01T12:00", "2026-06-08 00:00"),  # one of the two days is enough
        ("*/15 * * * *", "UTC", "2026-06-01T12:01", "2026-06-01 12:15"),
        ("5/10 13 * * *", "UTC", "2026-06-01T13:06", "2026-06-01 13:15"),
        ("08 09 * * *", "UTC", "2026-06-01T12:00", "2026-06-02 09:08"),
        ("0 4,20 * * *", "UTC", "2026-06-01T12:00", "2026-06-01 20:00"),
        ("0 14-16 * * *", "UTC", "2026-06-01T14:30", "2026-06-01 15:00"),
        ("0 0 1 7 *", "UTC", "2026-06-02T12:00", "2026-07-01 00:00"),
        ("0 0 1 8 *", "UTC", "2026-06-02T12:00", None),
        # Clock changes: 02:30 does not exist in the night to 29 March. The default, 03:30, always does, and once.
        ("30 2 * * *", "Europe/Berlin", "2026-03-28T12:00", "2026-03-30 02:30"),
        ("30 3 * * *", "Europe/Berlin", "2026-03-28T12:00", "2026-03-29 03:30"),
        ("30 2 * * *", "Europe/Berlin", "2026-10-25T00:30", "2026-10-25 02:30"),
        ("30 3 * * *", "Europe/Berlin", "2026-10-25T02:30", "2026-10-26 03:30"),
    ],
)
def test_next_time_of_the_schedule(server, text, zone, start, expected):
    _put(server, start.replace("-", "").replace(":", "") + "00Z")
    result = _schedule(server, start=f"{start}:00+00:00", hours=0, BACKUP_SCHEDULE=text, TZ=zone)
    assert result.returncode == 0
    assert (f"Next backup: {expected} {zone}" if expected else "no backup in the next 31 days") in result.stderr


def test_schedule_does_not_repeat_a_backup_when_only_the_retention_failed(server):
    for stamp in ("20260101T033000Z", "20260102T033000Z", "20260103T033000Z", "20260104T033000Z"):
        _put(server, stamp)
    _schedule(server, start="2026-06-01T12:00:00+00:00", hours=10, fail="delete")
    assert len(server.remote()) == 5 and server.unhealthy


def test_empty_new_server_waits_for_the_next_time_and_is_healthy(server):
    result = _schedule(server, start="2026-06-01T12:00:00+00:00", hours=30, fail="no_users")
    assert result.returncode == 0 and not server.unhealthy and server.remote() == set()
    assert result.stderr.count("has no data yet") == 2 and "900" not in server.log("sleep.log").split()


def test_stop_ends_a_running_upload(server):
    _put(server, "20260530T033000Z")
    server.container_tool("sleep", "exit 0\n")
    process = subprocess.Popen(
        [str(server.stub / "container"), "schedule"],
        env=server.environment(STUB_FAIL="hang"),
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(200):
            if (server.stub / "hanging").exists():
                break
            subprocess.run(["sleep", "0.05"])
        assert (server.stub / "hanging").exists()
        process.terminate()
        assert process.wait(timeout=8) == 0
    finally:
        process.kill()
    assert server.processes() == [] and server.staged() == []
    assert len(server.remote()) == 1  # the unfinished one was deleted: the bucket answers quickly here


# --- settings


WRONG_SETTINGS = [
    *({key: ""} for key in SETTINGS),
    {"BACKUP_S3_ENDPOINT": "minio.example.test:9000"},
    {"BACKUP_S3_ENDPOINT": "https://user:password@minio.example.test"},
    {"BACKUP_S3_ENDPOINT": "https://minio.example.test/labmango"},
    {"BACKUP_S3_BUCKET": "labmango/folder"},
    {"BACKUP_S3_KEEP_DAYS": "-1"},
    {"BACKUP_S3_KEEP_DAYS": "08"},
    {"BACKUP_S3_MAX_HOURS": "0"},
    {"BACKUP_S3_MAX_HOURS": "1.5"},
    {"BACKUP_SCHEDULE": "30 2 * *"},
    {"BACKUP_SCHEDULE": "61 2 * * *"},
    {"BACKUP_SCHEDULE": "daily"},
    {"BACKUP_TIMEZONE": "Europe/Atlantis"},
    {"BACKUP_TIMEZONE": "../../etc/passwd"},
]


@pytest.mark.parametrize("wrong", WRONG_SETTINGS, ids=str)
def test_deploy_refuses_wrong_settings_before_it_changes_anything(server, wrong):
    server.configure(profiles="postgres,backup", **(SETTINGS | wrong))
    result = server.run("deploy", WORKSPACE)
    assert result.returncode != 0 and next(iter(wrong)) in result.stderr
    assert "password@" not in result.stderr and SECRET_KEY not in result.stderr
    assert " build" not in server.docker_calls() and "up -d" not in server.docker_calls() and server.ids() == []


def test_deploy_refuses_when_there_is_nothing_to_back_up(server):
    server.exists(container=False, volume=False)
    server.configure(profiles="backup", url_port=6432, **SETTINGS)
    encrypted = server.repo / ".envs" / ".production" / WORKSPACE / ".django.enc"
    encrypted.write_text("USE_MINIO=True\n")
    result = server.run("deploy", WORKSPACE)
    assert result.returncode != 0 and "nothing to back up" in result.stderr
    assert " build" not in server.docker_calls()


def test_deploy_refuses_a_database_url_that_the_container_does_not_get(server):
    folder = server.repo / ".envs" / ".production" / WORKSPACE
    lines = (folder / ".postgres.enc").read_text().splitlines(keepends=True)
    (folder / ".postgres.enc").write_text("".join(line for line in lines if "DATABASE_URL" not in line))
    (folder / ".django.enc").write_text(
        "USE_MINIO=False\n" + "".join(line for line in lines if "DATABASE_URL" in line)
    )
    result = server.run("deploy", WORKSPACE)
    assert result.returncode != 0 and "must be in .postgres" in result.stderr
    assert " build" not in server.docker_calls()


def test_deploy_with_the_profile(server):
    result = server.run("deploy", WORKSPACE)
    assert result.returncode == 0, result.stderr
    assert "unencrypted" not in result.stderr
    for secret in (ACCESS_KEY, SECRET_KEY):
        assert secret not in server.docker_calls() + result.stdout + result.stderr
    server.configure(profiles="postgres,backup", **(SETTINGS | {"BACKUP_S3_ENDPOINT": "http://minio.example.test"}))
    result = server.run("deploy", WORKSPACE)
    assert result.returncode == 0 and "unencrypted" in result.stderr


@pytest.mark.parametrize(
    ("owner", "user", "minio"), [("100:101", "100:101", "False"), ("0:0", "", "True")], ids=["django", "root"]
)
def test_container_is_told_what_to_save_and_as_whom(server, owner, user, minio):
    """It does not get .django, where USE_MINIO is, and never runs as root."""
    server.tool("stat", f'case "$*" in "-c %u:%g "*/media) echo {owner} ;; *) exec /usr/bin/stat "$@" ;; esac\n')
    (server.repo / ".envs" / ".production" / WORKSPACE / ".django.enc").write_text(f"USE_MINIO={minio}\n")
    result = server.run("deploy", WORKSPACE)
    assert result.returncode == 0, result.stderr
    told = dict(line.split("=", 1) for line in server.log("environment").splitlines())
    assert told["LABMANGO_BACKUP_DATABASE"] == "included"
    assert told["LABMANGO_BACKUP_UPLOADS"] == ("minio" if minio == "True" else "included")
    assert told["LABMANGO_APP_USER"] == user  # empty: the compose file then takes the user nobody


@pytest.mark.parametrize("volume", [True, False])
def test_deploy_repairs_the_owner_of_an_existing_staging_volume(server, volume):
    if volume:
        with open(server.stub / "volumes", "a") as volumes:
            volumes.write(f"labmango-{WORKSPACE}_backup_staging\n")
    os.chmod(server.state / ".lock", 0o600)
    assert server.run("deploy", WORKSPACE).returncode == 0
    assert ("-exec chown django:django" in server.log("volume.log")) is volume
    assert (server.state / ".lock").stat().st_mode & 0o777 == 0o644  # the container opens it as another user


def test_schedule_says_when_it_cannot_write_its_volume(server):
    result = server.container("schedule", BACKUP_STAGING_DIR="/proc/1/nothing")
    assert result.returncode == 1 and "Deploy ws-a again" in result.stderr


@pytest.mark.parametrize("key", ["BACKUP_DATABASE", "BACKUP_UPLOADS"])
def test_container_refuses_to_guess_what_to_save(server, key):
    result = server.container("now", **{key: ""})
    assert result.returncode != 0 and "backend.sh deploy" in result.stderr and server.remote() == set()


@pytest.mark.parametrize("leftover", [True, False])
def test_switched_off_profile_leaves_no_container(server, leftover):
    server.configure()
    if leftover:
        server.container_exists()
    result = server.run("deploy", WORKSPACE)
    assert result.returncode == 0, result.stderr
    calls = server.docker_calls()
    assert (f"rm --force labmango-{WORKSPACE}-backup" in calls) is leftover
    assert leftover or "backup" not in calls.replace("/backups", "")


def test_deploy_with_the_profile_keeps_the_container(server):
    server.container_exists()
    assert server.run("deploy", WORKSPACE).returncode == 0
    assert "rm --force" not in server.docker_calls()


# --- commands of the server


@pytest.mark.parametrize(
    "backup",
    [
        "ws-20260601T023000Z-regular",
        "ws-a-20260601T023000Z-before-deploy",
        "ws-a-20260601T023000Z-regular/../../ws",
        "../ws-a-20260601T023000Z-regular",
        "ws-a-20260601T023000Z-regular\nx",
        "--help",
    ],
)
def test_fetch_checks_the_name_before_it_uses_it(server, backup):
    result = server.run("fetch", WORKSPACE, backup)
    assert result.returncode != 0 and "is not a backup of ws-a" in result.stderr
    assert server.log("container.log") == "" and server.ids() == []


@pytest.mark.parametrize("args", [("ws-20260601T023000Z-regular", "manifest"), ("../ws", "manifest"), ("ID", "../x")])
def test_container_checks_the_name_too(server, args):
    backup = server.save()
    result = server.container("cat", *(backup if arg == "ID" else arg for arg in args))
    assert result.returncode != 0 and result.stdout == "" and "cat store:" not in server.log("rclone.log")


@pytest.mark.parametrize("fail", ["download", "cut_off", "list"])
def test_failed_download_leaves_nothing(server, fail):
    backup = server.save()
    result = server.run("fetch", WORKSPACE, backup, fail=fail)
    assert result.returncode != 0 and server.ids() == []


def test_fetch_of_an_unfinished_or_unknown_backup(server):
    unfinished = server.add_remote(days=1, complete=False)
    for name in (unfinished, f"{WORKSPACE}-20200101T000000Z-regular"):
        result = server.run("fetch", WORKSPACE, name)
        assert result.returncode != 0 and "no complete backup" in result.stderr and server.ids() == []


def test_fetch_never_replaces_a_backup_on_the_server(server):
    backup = server.save()
    (server.backups / backup).mkdir(parents=True)
    result = server.run("fetch", WORKSPACE, backup)
    assert result.returncode != 0 and "already exists" in result.stderr
    assert list((server.backups / backup).iterdir()) == []


def test_fetch_needs_space_and_the_lock(server):
    backup = server.save()
    with open(server.state / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        result = server.run("fetch", WORKSPACE, backup)
        assert result.returncode != 0 and "still running" in result.stderr
    server.tool("df", "printf 'Filesystem 1024-blocks Used Available\\nx 9 9 1000\\n'\n")
    result = server.run("fetch", WORKSPACE, backup)
    assert result.returncode != 0 and "not enough disk space" in result.stderr and server.ids() == []


@pytest.mark.parametrize(
    "command", [["backup-now"], ["remote-backups"], ["fetch", f"{WORKSPACE}-20260601T023000Z-regular"]]
)
def test_commands_say_when_the_container_cannot_answer(server, command):
    result = server.run(command[0], WORKSPACE, *command[1:], fail="stopped_container")
    assert result.returncode != 0 and "is not running" in result.stderr
    (server.state / ".restore-unfinished").write_text("backup=x\n")
    result = server.run(command[0], WORKSPACE, *command[1:])
    assert result.returncode != 0 and "An interrupted restore" in result.stderr
    assert server.log("container.log") == ""


@pytest.mark.parametrize(("fail", "message"), [("upload", "failed"), ("delete", "is complete and in the bucket")])
def test_backup_now_says_whether_there_is_a_backup(server, fail, message):
    for days in (100, 200, 300, 400):
        server.add_remote(days=days)
    result = server.run("backup-now", WORKSPACE, fail=fail)
    assert result.returncode != 0 and message in result.stderr.splitlines()[-1]


APP = f"{START} django redis postgres"
BACKUP_START = f"{START} --no-deps backup"


@pytest.mark.parametrize("fail", ["", "rename_database"])
def test_restore_stops_the_container_and_starts_it_again(server, fail):
    backup = server.backup()
    server.container_exists()
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE, fail=fail)
    assert (result.returncode == 0) is (fail == ""), result.stderr
    calls = server.compose_calls()
    assert calls[-2:] == [APP, BACKUP_START]
    assert {call for call in calls if call.startswith("stop ")} == {f"{STOP} backup"}


@pytest.mark.parametrize("case", ["done", "undone", "interrupted"])
def test_app_starts_again_without_the_image_of_the_backup_container(server, case):
    """The profile was switched on, but the build failed: compose starts nothing when one image is missing."""
    backup = server.backup()
    server.set_live("new")
    if case == "undone":
        server.tool("mv", 'case "$*" in *media.new-*) exit 1 ;; esac\nPATH=/usr/bin:/bin exec mv "$@"\n')
    if case == "interrupted":
        server.tool("curl", "kill -HUP $PPID; exit 1\n")
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE, fail="no_backup_image")
    assert (result.returncode == 0) is (case == "done"), result.stderr
    assert server.live() == (("new", "new") if case == "undone" else ("old", "old"))
    calls = server.compose_calls()
    assert APP in calls and {call for call in calls if call.startswith("stop ")} == {STOP}
    assert "the backup container of ws-a does not start" in result.stderr
    assert "is stopped; start it with" not in result.stderr


@pytest.mark.parametrize("case", ["undone", "interrupted"])
def test_undone_restore_without_the_profile_does_not_say_that_the_app_is_stopped(server, case):
    backup = server.backup()
    server.configure()
    if case == "undone":
        server.tool("mv", 'case "$*" in *media.new-*) exit 1 ;; esac\nPATH=/usr/bin:/bin exec mv "$@"\n')
    else:
        server.tool("curl", "kill -HUP $PPID; exit 1\n")
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE)
    assert result.returncode != 0 and server.compose_calls()[-1] == START
    assert "is stopped; start it with" not in result.stderr


def test_restore_removes_a_container_whose_profile_is_off(server):
    """It would keep the old uploads folder mounted, and make complete backups of it."""
    backup = server.backup()
    server.configure()
    server.container_exists()
    result = server.run("restore", WORKSPACE, backup, "--confirm", WORKSPACE)
    assert result.returncode == 0, result.stderr
    calls = server.docker_calls()
    assert calls.index(f"rm --force labmango-{WORKSPACE}-backup") < calls.index("BEGIN; ALTER DATABASE")
    assert server.compose_calls()[-1] == START  # as before, without the profile


def test_fetch_of_a_backup_that_lost_a_file(server):
    backup = server.save()
    for name in ("database.dump", "manifest"):
        (server.bucket / WORKSPACE / backup / name).unlink()
        assert server.run("fetch", WORKSPACE, backup).returncode != 0 and server.ids() == []
