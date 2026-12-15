from contextlib import redirect_stderr, redirect_stdout
from getpass import GetPassWarning
import io
import os
from itertools import combinations
import unittest
from unittest.mock import patch

from radar.bot import main, resolve_token


class TokenTests(unittest.TestCase):
    @patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "100:configured"}, clear=True)
    @patch("radar.bot.getpass")
    def test_runtime_secret_does_not_prompt(self, prompt):
        self.assertEqual(resolve_token(), "100:configured")
        prompt.assert_not_called()

    @patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "100:old"}, clear=True)
    @patch("radar.bot.sys.stdin.isatty", return_value=True)
    @patch("radar.bot.sys.stderr.isatty", return_value=True)
    @patch("radar.bot.getpass", return_value=" 100:replacement ")
    def test_explicit_prompt_keeps_new_token_in_memory(self, prompt, *_):
        self.assertEqual(resolve_token(force_prompt=True), "100:replacement")
        prompt.assert_called_once_with("Enter your Telegram bot token (hidden): ")
        self.assertEqual(os.environ["TELEGRAM_BOT_TOKEN"], "100:old")

    @patch.dict(os.environ, {}, clear=True)
    @patch("radar.bot.sys.stdin.isatty", return_value=False)
    @patch("radar.bot.getpass")
    def test_noninteractive_input_is_not_read(self, prompt, _):
        with self.assertRaisesRegex(ValueError, "unattended"):
            resolve_token()
        prompt.assert_not_called()

    @patch.dict(os.environ, {}, clear=True)
    @patch("radar.bot.sys.stdin.isatty", return_value=True)
    @patch("radar.bot.sys.stderr.isatty", return_value=True)
    @patch("radar.bot.getpass", side_effect=GetPassWarning)
    def test_refuses_echo_fallback(self, *_):
        with self.assertRaisesRegex(ValueError, "without echo"):
            resolve_token()

    @patch("radar.bot.sys.argv", ["radar.bot", "--preview", "--prompt-token"])
    @patch("radar.bot.getpass")
    def test_preview_never_reads_secrets(self, prompt):
        with redirect_stdout(io.StringIO()):
            main()
        prompt.assert_not_called()

    @patch("radar.bot.resolve_token")
    def test_operation_flags_conflict_before_token_or_network_access(self, token):
        for first, second in combinations(("--preview", "--check", "--once"), 2):
            with self.subTest(first=first, second=second), patch(
                "radar.bot.sys.argv", ["radar.bot", first, second],
            ), redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit) as caught:
                    main()
                self.assertEqual(caught.exception.code, 2)
                self.assertIn("not allowed with argument", stderr.getvalue())
        token.assert_not_called()
