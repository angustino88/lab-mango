"""Create or update the local ``.venv`` from ``uv.lock``.

Usage (from anywhere)::

    python setup_venv.py                 # create/sync .venv (runtime + dev dependencies)
    python setup_venv.py --recreate      # delete .venv first
    python setup_venv.py --no-dev        # runtime dependencies only
    python setup_venv.py --proxy http://proxy.example.com:8080

Behind a corporate proxy, pass ``--proxy`` or set ``LABMANGO_PROXY`` (``HTTPS_PROXY`` is honoured too).
Without any of them no proxy is configured, so the script works unchanged on an open network.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENV_DIR = ROOT / ".venv"
PYTHON_VERSION = (3, 14)  # keep in sync with .python-version and requires-python
MIN_UV_VERSION = (0, 4, 0)


def fail(message: str, code: int = 1) -> None:
    print(f"❌ {message}", file=sys.stderr)
    sys.exit(code)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--proxy",
        default=os.environ.get("LABMANGO_PROXY") or os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy"),
        help="HTTP(S) proxy URL (default: $LABMANGO_PROXY, then $HTTPS_PROXY)",
    )
    parser.add_argument("--recreate", action="store_true", help="delete the existing .venv before syncing")
    parser.add_argument("--no-dev", action="store_true", help="skip the dev dependency group (tests, linters)")
    parser.add_argument("--locked", action="store_true", help="fail if uv.lock is out of date instead of trusting it")
    return parser.parse_args()


def build_env(proxy: str | None) -> dict[str, str]:
    env = os.environ.copy()
    env["UV_PROJECT_ENVIRONMENT"] = str(ENV_DIR)
    # uv must not pick up an unrelated, already activated environment.
    env.pop("VIRTUAL_ENV", None)
    if proxy:
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            env[name] = proxy
        env["UV_SYSTEM_CERTS"] = "1"  # trust the corporate CA from the OS certificate store
    return env


def uv_command(env: dict[str, str]) -> list[str] | None:
    """Return a working, recent-enough uv invocation, or None."""
    candidates = ([shutil.which("uv")] if shutil.which("uv") else []) + [None]
    for exe in candidates:
        cmd = [exe] if exe else [sys.executable, "-m", "uv"]
        try:
            out = subprocess.check_output([*cmd, "--version"], env=env, stderr=subprocess.DEVNULL, text=True)
            version = tuple(int(x) for x in out.split()[1].split(".")[:3])
        except (OSError, subprocess.CalledProcessError, ValueError, IndexError):
            continue
        if version >= MIN_UV_VERSION:
            return cmd
        print(f"⚠️  uv {'.'.join(map(str, version))} is too old (need >= {'.'.join(map(str, MIN_UV_VERSION))}).")
    return None


def ensure_uv(env: dict[str, str], proxy: str | None) -> list[str]:
    cmd = uv_command(env)
    if cmd:
        return cmd
    print("📦 Installing uv with pip...")
    pip = [sys.executable, "-m", "pip", "install", "--upgrade", "uv"]
    if proxy:
        pip += ["--proxy", proxy]
    try:
        subprocess.check_call(pip, env=env)
    except (OSError, subprocess.CalledProcessError) as exc:
        fail(f"Could not install uv ({exc}). Install it manually: https://docs.astral.sh/uv/", 1)
    cmd = uv_command(env)
    if not cmd:
        fail("uv was installed but cannot be run; open a new terminal or install it manually.")
    return cmd


def sync(uv: list[str], env: dict[str, str], args: argparse.Namespace) -> None:
    if args.recreate and ENV_DIR.exists():
        print(f"🗑️  Removing {ENV_DIR.name}...")
        shutil.rmtree(ENV_DIR)

    print("🔧 Syncing dependencies with uv...")
    cmd = [*uv, "sync", "--python", ".".join(map(str, PYTHON_VERSION))]
    if (ROOT / "uv.lock").exists():
        cmd.append("--locked" if args.locked else "--frozen")
    else:
        print("ℹ️  No uv.lock found - generating one.")
    if args.no_dev:
        cmd.append("--no-dev")
    try:
        subprocess.check_call(cmd, env=env, cwd=ROOT)
    except subprocess.CalledProcessError as exc:
        print("💡 Try again with --recreate, or delete uv.lock to regenerate it.", file=sys.stderr)
        fail(f"uv sync failed ({exc.returncode}).", exc.returncode)


def venv_python() -> Path:
    return ENV_DIR / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def verify() -> None:
    python = venv_python()
    if not python.exists():
        fail(f"{python} was not created.")
    try:
        out = subprocess.check_output(
            [str(python), "-c", "import sys, django; print(sys.version.split()[0], django.get_version())"],
            text=True,
        ).split()
    except subprocess.CalledProcessError:
        fail("The environment was created but Django cannot be imported.")
    print(f"✅ Python {out[0]}, Django {out[1]} in ./{ENV_DIR.name}")


def main() -> None:
    args = parse_args()
    # The interpreter running this script only bootstraps uv; uv fetches/uses 3.14 for the venv itself.
    if sys.version_info < (3, 8):
        fail("Run this script with Python 3.8 or newer.")
    env = build_env(args.proxy)
    uv = ensure_uv(env, args.proxy)
    sync(uv, env, args)
    verify()
    if os.name == "nt":
        print(f"👉 Activate: .\\{ENV_DIR.name}\\Scripts\\activate")
    else:
        print(f"👉 Activate: source ./{ENV_DIR.name}/bin/activate")


if __name__ == "__main__":
    main()
