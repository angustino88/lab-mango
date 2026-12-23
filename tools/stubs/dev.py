"""One command for multi-user local testing: configure both repos, start everything, print a URL per persona.

    python -m tools.stubs dev init     # write the stub settings into .env and the frontend's .env.local
    python -m tools.stubs dev up       # init, then start JWKS + backend + frontend and seed the personas
    python -m tools.stubs dev up --demo  # the same, with a demo lab that has a year of history

``up`` starts three processes (stub issuer with browser login, ``manage.py runserver``, ``npm run dev``),
migrates and seeds once the backend answers, and stops all three on Ctrl+C. Local development only: the
backend refuses the stub settings outside DEBUG (users.E014). Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from tools.stubs.common import DEFAULT_JWKS_PORT, load_personas

REPO_DIR = Path(__file__).resolve().parents[2]
BACKEND_ENV = REPO_DIR / ".env"
BACKEND_ENV_EXAMPLE = REPO_DIR / ".env.example"
# The frontend is found by its package.json "name", never by its folder name, so a checkout can be called
# anything. Order: --frontend PATH, then $LABMANGO_FRONTEND_DIR, then a sibling folder whose package.json has
# this name, then the conventional sibling folder of the same name.
FRONTEND_PACKAGE_NAME = "labmango-frontend"
FRONTEND_ENV_VAR = "LABMANGO_FRONTEND_DIR"
BACKEND_PORT = 8000
FRONTEND_PORT = 3000
PERSONA_ORIGINS = f"http://*.localhost:{FRONTEND_PORT}"
DEFAULT_CSRF_ORIGINS = [
    f"http://localhost:{BACKEND_PORT}",
    f"http://127.0.0.1:{BACKEND_PORT}",
    f"http://localhost:{FRONTEND_PORT}",
    PERSONA_ORIGINS,
]
BEGIN = "# >>> tools.stubs dev (managed; edit above or below this block) >>>"
END = "# <<< tools.stubs dev <<<"

# What each persona is for in the multi-user flows (README "Personas"); the order is the order printed.
ROLES = {
    "alice": "member: books benches",
    "carol": "coordinator: manages bookings, approvals",
    "adam": "admin",
    "olivia": "requisition owner: drafts, shares, requests approval",
    "eddie": "editor (invited by olivia)",
    "ella": "second editor",
    "paul": "approver",
    "priya": "second approver",
    "sam": "coordinator + storekeeper: receives goods",
    "fiona": "coordinator + finance",
    "nora": "no Labs role: expect 403",
    "dave": "binds on first login",
    "ivy": "inactive: sign-in refused",
}


def default_frontend(parent: Path | None = None) -> Path:
    """Where the frontend checkout is, when ``--frontend`` is not given (see FRONTEND_PACKAGE_NAME)."""
    if configured := os.environ.get(FRONTEND_ENV_VAR, "").strip():
        return Path(configured).expanduser()
    parent = REPO_DIR.parent if parent is None else parent
    try:
        siblings = sorted(path for path in parent.iterdir() if path.is_dir() and path != REPO_DIR)
    except OSError:
        siblings = []
    for sibling in siblings:
        try:
            name = json.loads((sibling / "package.json").read_text(encoding="utf-8")).get("name")
        except OSError, ValueError, AttributeError:
            continue
        if name == FRONTEND_PACKAGE_NAME:
            return sibling
    return parent / FRONTEND_PACKAGE_NAME


# .env files ----------------------------------------------------------------------------------------------


def _parse_keys(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        match = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$", line)
        if match:
            values[match.group(1)] = match.group(2).strip().strip("\"'")
    return values


def merge_env(text: str, settings: dict[str, str]) -> str:
    """Put ``settings`` in one managed block; comment out the same keys elsewhere so the block wins."""
    lines = text.splitlines()
    if BEGIN in lines and END in lines:
        start, stop = lines.index(BEGIN), lines.index(END)
        lines = lines[:start] + lines[stop + 1 :]
    kept = []
    for line in lines:
        match = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        if match and match.group(1) in settings:
            kept.append(f"# (moved to the tools.stubs dev block) {line}")
        else:
            kept.append(line)
    while kept and not kept[-1].strip():
        kept.pop()
    block = [BEGIN, *(f"{key}={value}" for key, value in settings.items()), END]
    return "\n".join([*kept, "", *block]) + "\n" if kept else "\n".join(block) + "\n"


def _csrf_origins(current: dict[str, str]) -> str:
    origins = [o.strip() for o in current.get("CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]
    for origin in DEFAULT_CSRF_ORIGINS:
        if origin not in origins:
            origins.append(origin)
    return ",".join(origins)


def _issuer_settings() -> dict[str, str]:
    from tools.stubs import entra
    from tools.stubs.common import read_json

    if read_json(entra._issuer_file()) is None:
        issuer = entra.StubIssuer.generate()
        issuer.save()
        print(f"New stub signing key in {entra._issuer_file()}")
    else:
        issuer = entra.StubIssuer.load()
    return _parse_keys(entra.env_block(issuer, port=DEFAULT_JWKS_PORT))


def configure_backend(*, approval_required: bool) -> None:
    if BACKEND_ENV.exists():
        text = BACKEND_ENV.read_text()
    elif BACKEND_ENV_EXAMPLE.exists():
        text = BACKEND_ENV_EXAMPLE.read_text()
        print(f"Created {BACKEND_ENV.name} from {BACKEND_ENV_EXAMPLE.name}: check the database and Redis settings.")
    else:
        text = ""
    current = _parse_keys(text)
    if current.get("DJANGO_SETTINGS_MODULE", "config.settings.local") != "config.settings.local":
        raise SystemExit("DJANGO_SETTINGS_MODULE in .env is not config.settings.local; the stubs are local only.")
    settings = _issuer_settings()
    settings["CSRF_TRUSTED_ORIGINS"] = _csrf_origins(current)
    if approval_required:
        settings["PROCUREMENT_APPROVAL_REQUIRED"] = "True"
    BACKEND_ENV.write_text(merge_env(text, settings))
    print(f"Backend: stub settings written to {BACKEND_ENV}")


def configure_frontend(frontend: Path) -> None:
    env_local = frontend / ".env.local"
    text = env_local.read_text() if env_local.exists() else ""
    settings = {
        # Empty: /api goes through the Vite proxy, so each <persona>.localhost tab keeps its cookies same-site.
        "VITE_API_URL": "",
        "VITE_ROUTER_URL": "",
        "DEV_PROXY_TARGET": f"http://127.0.0.1:{BACKEND_PORT}",
        "VITE_STUB_ENTRA_URL": f"http://127.0.0.1:{DEFAULT_JWKS_PORT}",
    }
    env_local.write_text(merge_env(text, settings))
    print(f"Frontend: stub settings written to {env_local}")


# Processes -----------------------------------------------------------------------------------------------


def _loopback_no_proxy() -> dict[str, str]:
    """NO_PROXY/no_proxy with loopback added: a corporate HTTP(S)_PROXY must not capture the backend's fetch of
    the stub issuer's keys (http://127.0.0.1:8765), which otherwise fails as "Entra JWKS connection failed"."""
    out: dict[str, str] = {}
    for name in ("NO_PROXY", "no_proxy"):
        hosts = [h.strip() for h in os.environ.get(name, "").split(",") if h.strip()]
        out[name] = ",".join([*hosts, *(h for h in ("127.0.0.1", "localhost", "::1") if h not in hosts)])
    return out


class Supervisor:
    def __init__(self) -> None:
        self.processes: list[tuple[str, subprocess.Popen[str]]] = []

    def start(self, name: str, command: list[str], cwd: Path) -> subprocess.Popen[str]:
        kwargs: dict = {}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        process = subprocess.Popen(
            command,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env={**os.environ, "PYTHONUNBUFFERED": "1", "FORCE_COLOR": "1", **_loopback_no_proxy()},
            **kwargs,
        )
        threading.Thread(target=self._pipe, args=(name, process), daemon=True).start()
        self.processes.append((name, process))
        return process

    @staticmethod
    def _pipe(name: str, process: subprocess.Popen[str]) -> None:
        assert process.stdout is not None
        for line in process.stdout:
            sys.stdout.write(f"[{name:<5}] {line}")
            sys.stdout.flush()

    def exited(self) -> tuple[str, int] | None:
        for name, process in self.processes:
            if process.poll() is not None:
                return name, process.returncode
        return None

    def stop(self) -> None:
        for _, process in self.processes:
            if process.poll() is not None:
                continue
            try:
                if os.name == "nt":
                    process.send_signal(signal.CTRL_BREAK_EVENT)
                else:
                    os.killpg(process.pid, signal.SIGTERM)
            except OSError, ProcessLookupError:
                pass
        deadline = time.monotonic() + 10
        for _, process in self.processes:
            try:
                process.wait(timeout=max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                process.kill()


def _wait_for(url: str, supervisor: Supervisor, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if (gone := supervisor.exited()) is not None:
            raise SystemExit(f"'{gone[0]}' exited with code {gone[1]} before {url} answered; see its output above.")
        try:
            with urllib.request.urlopen(url, timeout=2):
                return
        except urllib.error.HTTPError:
            return  # it answers; the status does not matter here
        except urllib.error.URLError, OSError:
            time.sleep(1)
    raise SystemExit(f"{url} did not answer within {timeout:.0f}s.")


def _port_free(port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) != 0


def _python(*args: str) -> list[str]:
    return [sys.executable, *args]


def print_urls() -> None:
    personas = load_personas().personas
    print()
    print("=" * 78)
    print(" Ready. One tab per user; each host name keeps its own sign-in:")
    print()
    for key, role in ROLES.items():
        if key in personas:
            url = f"http://{key}.localhost:{FRONTEND_PORT}"
            print(f"   {url:<30} {personas[key].name:<18} {role}")
    print()
    print(" Open a URL, then click the highlighted button under 'Developer sign-in'.")
    print(" Booking: alice + carol | Approval: olivia -> paul (+ priya) | Shared edit: olivia + eddie + ella")
    print(" Ctrl+C stops everything.")
    print("=" * 78)
    print(flush=True)


def _no_frontend(frontend: Path) -> str:
    return (
        f"No frontend at {frontend}. Pass --frontend PATH, set {FRONTEND_ENV_VAR}, or pass --no-frontend "
        f"(a sibling checkout is found when its package.json name is {FRONTEND_PACKAGE_NAME!r})."
    )


def seed_demo() -> None:
    """Build the demo lab, or bring it up to today. A failure is reported and leaves the app running."""
    if subprocess.call(_python("-m", "tools.stubs", "demo", "seed"), cwd=REPO_DIR) != 0:
        print("WARNING: the demo data is incomplete; see above. Run 'demo seed' again to continue.", flush=True)


def up(args: argparse.Namespace) -> int:
    frontend: Path | None = None if args.no_frontend else Path(args.frontend).resolve()
    if frontend is not None and not (frontend / "package.json").exists():
        raise SystemExit(_no_frontend(frontend))
    npm = shutil.which("npm")
    if frontend is not None and npm is None:
        raise SystemExit("npm is not on PATH; install Node.js or pass --no-frontend.")

    configure_backend(approval_required=args.approval_required)
    if frontend is not None:
        configure_frontend(frontend)
    for port, what in ((DEFAULT_JWKS_PORT, "stub issuer"), (BACKEND_PORT, "backend"), (FRONTEND_PORT, "frontend")):
        if frontend is None and port == FRONTEND_PORT:
            continue
        if not _port_free(port):
            raise SystemExit(f"Port {port} ({what}) is already in use: stop the old process first.")

    if args.migrate:
        print("Migrating the database ...", flush=True)
        if subprocess.call(_python("manage.py", "migrate", "--no-input"), cwd=REPO_DIR) != 0:
            raise SystemExit("migrate failed: is PostgreSQL running and .env pointing at it?")

    supervisor = Supervisor()
    try:
        supervisor.start("entra", _python("-m", "tools.stubs", "entra", "serve", "--browser-login"), REPO_DIR)
        supervisor.start("api", _python("manage.py", "runserver", f"127.0.0.1:{BACKEND_PORT}"), REPO_DIR)
        _wait_for(f"http://127.0.0.1:{DEFAULT_JWKS_PORT}/browser/personas", supervisor, 30)
        _wait_for(f"http://127.0.0.1:{BACKEND_PORT}/api/csrf-token", supervisor, 120)
        if args.seed:
            print("Seeding personas, lab and agents (scenario setup) ...", flush=True)
            if subprocess.call(_python("-m", "tools.stubs", "scenario", "setup"), cwd=REPO_DIR) != 0:
                print("WARNING: scenario setup reported failures; see above. Continuing.", flush=True)
        if args.demo:
            seed_demo()
        if frontend is not None:
            assert npm is not None
            supervisor.start("web", [npm, "run", "dev"], frontend)
            _wait_for(f"http://localhost:{FRONTEND_PORT}/", supervisor, 120)
        print_urls()
        while (gone := supervisor.exited()) is None:
            time.sleep(1)
        print(f"'{gone[0]}' exited with code {gone[1]}; stopping the others.")
        return 1
    except KeyboardInterrupt:
        print("\nStopping ...")
        return 0
    finally:
        supervisor.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tools.stubs dev", description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    frontend_default = default_frontend()
    for name, help_text in (
        ("init", "write the stub settings into .env and the frontend's .env.local"),
        ("up", "init, then start issuer + backend + frontend, migrate, seed and print a URL per persona"),
    ):
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument(
            "--frontend",
            default=str(frontend_default),
            help=f"frontend checkout (default ${FRONTEND_ENV_VAR}, else the sibling folder whose package.json "
            f"name is {FRONTEND_PACKAGE_NAME}; now {frontend_default})",
        )
        sub.add_argument("--no-frontend", action="store_true", help="leave the frontend alone (start it yourself)")
        sub.add_argument(
            "--approval-required",
            action="store_true",
            help="also set PROCUREMENT_APPROVAL_REQUIRED=True (requisitions need an approver)",
        )
        if name == "up":
            sub.add_argument("--no-migrate", dest="migrate", action="store_false", help="skip manage.py migrate")
            sub.add_argument("--no-seed", dest="seed", action="store_false", help="skip scenario setup")
            sub.add_argument(
                "--demo",
                action="store_true",
                help="also fill a demo lab: a year of bookings, sessions, purchases, costs and tickets",
            )
    sub = commands.add_parser("urls", help="print the URL per persona")
    args = parser.parse_args(argv)

    if args.command == "urls":
        print_urls()
        return 0
    if args.command == "init":
        configure_backend(approval_required=args.approval_required)
        if not args.no_frontend:
            frontend = Path(args.frontend).resolve()
            if not (frontend / "package.json").exists():
                raise SystemExit(_no_frontend(frontend))
            configure_frontend(frontend)
        print("Done. Start everything with: uv run python -m tools.stubs dev up")
        return 0
    return up(args)
