"""Opt-in watcher for the official repository's main branch. No token on disk."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from radar.bot import ApiError, Telegram, resolve_token
from radar.profile import publish


ROOT = Path(__file__).resolve().parent
ORIGIN = "https://github.com/rriyansh/telegram-opportunity-radar.git"
INTERVAL = 30


class UpdateBlocked(Exception):
    pass


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True, timeout=40).strip()


def checked_revision() -> str:
    if git("remote", "get-url", "origin").removesuffix(".git") != ORIGIN.removesuffix(".git"):
        raise UpdateBlocked("Auto-update requires the official HTTPS origin.")
    if git("branch", "--show-current") != "main":
        raise UpdateBlocked("Auto-update requires a checkout on main.")
    if git("status", "--porcelain", "--untracked-files=no"):
        raise UpdateBlocked("Tracked local edits exist; not overwriting them.")
    return git("rev-parse", "HEAD")


def sync() -> str:
    current = checked_revision()
    git("fetch", "--quiet", "--no-tags", ORIGIN, "refs/heads/main")
    candidate = git("rev-parse", "FETCH_HEAD")
    if candidate != current:
        if subprocess.run(["git", "merge-base", "--is-ancestor", current, candidate],
                          cwd=ROOT, timeout=20).returncode:
            raise UpdateBlocked("Local main cannot fast-forward to the fetched revision.")
        git("merge", "--quiet", "--ff-only", candidate)
    return candidate


def stop(proc: subprocess.Popen | None):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def start(token: str) -> subprocess.Popen:
    env = os.environ.copy()
    env["TELEGRAM_BOT_TOKEN"] = token
    env["RADAR_WATCH_LAUNCH"] = "1"
    env["PYTHON_BIN"] = sys.executable
    return subprocess.Popen([str(ROOT / "run.sh"), "--no-prompt"], cwd=ROOT, env=env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--publish-profile", metavar="BOT_USERNAME", help="Apply branding once, before starting.")
    action.add_argument("--check", action="store_true", help="Check the local checkout without prompting or starting.")
    args = parser.parse_args()
    child = None

    def stop_on_signal(_signum, _frame):
        raise KeyboardInterrupt

    previous_handler = signal.signal(signal.SIGTERM, stop_on_signal)
    try:
        current = checked_revision()
        if args.check:
            print(f"Checkout ready at {current[:8]}; no bot started.")
            return
        token = resolve_token(force_prompt=True)
        if args.publish_profile:
            username = publish(Telegram(token), args.publish_profile)
            print(f'Profile published for @{username}.')
        requirements = (ROOT / "requirements-media.txt").read_bytes()
        child = start(token)
        print(f"Watching main every {INTERVAL}s. Running {current[:8]}.", flush=True)
        while True:
            time.sleep(INTERVAL)
            if child.poll() is not None:
                raise UpdateBlocked(f"Bot exited with status {child.returncode}. Check the error above.")
            try:
                new = sync()
                if new == current:
                    continue
                updated = (ROOT / "requirements-media.txt").read_bytes()
                if updated != requirements:
                    subprocess.run([sys.executable, "-m", "pip", "install", "--no-input",
                                    "-r", "requirements-media.txt"], cwd=ROOT, timeout=120, check=True)
                stop(child)
                child = start(token)
                current, requirements = new, updated
                print(f"Bot restarted at {current[:8]}.", flush=True)
            except (UpdateBlocked, OSError, subprocess.SubprocessError) as exc:
                detail = str(exc) if isinstance(exc, UpdateBlocked) else type(exc).__name__
                print(f"Update skipped: {detail}", file=sys.stderr, flush=True)
    except KeyboardInterrupt:
        return
    except (UpdateBlocked, ValueError, ApiError, ImportError, OSError, subprocess.SubprocessError) as exc:
        detail = str(exc) if isinstance(exc, (UpdateBlocked, ValueError, ApiError, ImportError)) else type(exc).__name__
        print(detail, file=sys.stderr)
        raise SystemExit(1) from None
    finally:
        try:
            stop(child)
        finally:
            signal.signal(signal.SIGTERM, previous_handler)


if __name__ == "__main__":
    main()
