import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import png
from radar.media import MediaError, qr_png, video_url
import watch


class UpgradeTests(unittest.TestCase):
    def test_png_gradient_preserves_bright_quiet_zone(self):
        size, height, rows, meta = png.Reader(bytes=qr_png("https://example.com")).read()
        self.assertEqual(size, height)
        self.assertEqual(meta["planes"], 3)
        rows = list(rows)
        self.assertTrue(all(channel == 255 for row in rows[:32] for channel in row))
        colors = {tuple(row[x:x+3]) for row in rows for x in range(0, len(row), 3)}
        colors.remove((255, 255, 255))
        self.assertGreater(len(colors), 10)
        self.assertTrue(all(r < 70 and g < 70 and b < 145 for r, g, b in colors))

    def test_different_video_errors(self):
        for url, message in (("https://example.com", "video_provider"),
                             ("https://x.com/foo/status/21", "video_page"),
                             ("http://v.redd.it/abc/DASH_720.mp4", "video_usage")):
            with self.subTest(url=url), self.assertRaisesRegex(MediaError, message):
                video_url(url)

    def test_token_in_child_environment_not_command(self):
        with patch("watch.subprocess.Popen") as popen:
            watch.start("token-placeholder")
        self.assertEqual(popen.call_args.args[0], [str(watch.ROOT / "run.sh"), "--no-prompt"])
        self.assertEqual(popen.call_args.kwargs["env"]["TELEGRAM_BOT_TOKEN"], "token-placeholder")
        self.assertNotEqual(os.environ.get("TELEGRAM_BOT_TOKEN"), "token-placeholder")

    def test_watcher_launch_loads_allowlist_without_replacing_prompted_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"run.sh").write_bytes((watch.ROOT/"run.sh").read_bytes())
            (root/".env").write_text("RADAR_ALLOWED_USERS=42\nTELEGRAM_BOT_TOKEN=stale-placeholder\nPYTHON_BIN=false\n")
            executable = root/"probe"
            executable.write_text('#!/bin/sh\nprintf "%s:%s" "$RADAR_ALLOWED_USERS" "$TELEGRAM_BOT_TOKEN"\n')
            executable.chmod(0o755)
            env = {**os.environ, "RADAR_WATCH_LAUNCH": "1", "PYTHON_BIN": str(executable),
                   "TELEGRAM_BOT_TOKEN": "fresh-placeholder"}
            result = subprocess.check_output(["sh", str(root/"run.sh"), "--no-prompt"], env=env, text=True)
            self.assertEqual(result, "42:fresh-placeholder")

    @unittest.skipIf(os.name == "nt", "SIGTERM delivery to a Python handler is POSIX-specific")
    def test_watcher_stops_and_waits_for_its_child_on_sigterm(self):
        # Keep the signal isolated from the suite even if the handler regresses.
        result = subprocess.run([sys.executable, "-c", """
import signal
from unittest.mock import Mock, patch
import watch

child = Mock()
child.poll.return_value = None
old_handler = signal.getsignal(signal.SIGTERM)
with patch.object(watch, "resolve_token", return_value="fixture"), \
     patch.object(watch, "checked_revision", return_value="a" * 40), \
     patch.object(watch, "start", return_value=child), \
     patch.object(watch.time, "sleep", side_effect=lambda _: signal.raise_signal(signal.SIGTERM)):
    watch.main()
child.terminate.assert_called_once_with()
child.wait.assert_called_once_with(timeout=8)
assert signal.getsignal(signal.SIGTERM) == old_handler
"""], cwd=watch.ROOT, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_check_prints_revision_without_signing_in_or_starting(self):
        output = io.StringIO()
        with patch.object(sys, "argv", ["watch.py", "--check"]), \
             patch.object(watch, "checked_revision", return_value="a" * 40), \
             patch.object(watch, "resolve_token") as token, \
             patch.object(watch, "publish") as publish, \
             patch.object(watch, "start") as start, redirect_stdout(output):
            watch.main()
        self.assertIn("aaaaaaaa", output.getvalue())
        token.assert_not_called()
        publish.assert_not_called()
        start.assert_not_called()

    def test_invalid_checkout_exits_before_prompt_or_publish(self):
        with patch.object(sys, "argv", ["watch.py", "--publish-profile", "FixtureBot"]), \
             patch.object(watch, "git", return_value="https://github.com/example/fork.git"), \
             patch.object(watch, "resolve_token") as token, \
             patch.object(watch, "publish") as publish, \
             patch.object(watch, "start") as start:
            with self.assertRaises(SystemExit) as stopped:
                watch.main()
        self.assertEqual(stopped.exception.code, 1)
        token.assert_not_called()
        publish.assert_not_called()
        start.assert_not_called()

    def test_real_fast_forward_and_local_edits_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            remote, local = Path(tmp)/"upstream", Path(tmp)/"local"
            remote.mkdir()
            def git(root, *args):
                return subprocess.check_output(["git", *args], cwd=root, text=True, stderr=subprocess.DEVNULL).strip()
            git(remote, "init", "-b", "main")
            git(remote, "config", "user.email", "test@example.com")
            git(remote, "config", "user.name", "Test")
            (remote/"tracked").write_text("1")
            git(remote, "add", ".")
            git(remote, "commit", "-m", "Initial")
            git(tmp, "clone", str(remote), str(local))
            (remote/"tracked").write_text("2")
            git(remote, "commit", "-am", "Update")
            with patch.object(watch, "ROOT", local), patch.object(watch, "ORIGIN", str(remote)):
                self.assertEqual(watch.sync(), git(remote, "rev-parse", "HEAD"))
                self.assertEqual((local/"tracked").read_text(), "2")
                (local/"tracked").write_text("local edit")
                with self.assertRaisesRegex(watch.UpdateBlocked, "local edits"):
                    watch.sync()
                self.assertEqual((local/"tracked").read_text(), "local edit")
