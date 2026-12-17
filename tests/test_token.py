from contextlib import redirect_stderr, redirect_stdout
from getpass import GetPassWarning
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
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
        for first, second in combinations(("--preview", "--check", "--once", "--validate-catalog"), 2):
            with self.subTest(first=first, second=second), patch(
                "radar.bot.sys.argv", ["radar.bot", first, second],
            ), redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit) as caught:
                    main()
                self.assertEqual(caught.exception.code, 2)
                self.assertIn("not allowed with argument", stderr.getvalue())
        token.assert_not_called()

    @patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "100:configured"}, clear=True)
    @patch("radar.bot.signal.signal")
    @patch("radar.bot.os.umask")
    @patch("radar.bot.Bot.poll")
    def test_sqlite_startup_error_names_the_configuration_without_polling(self, poll, *_):
        with TemporaryDirectory() as temp:
            missing_path = Path(temp) / "missing-directory" / "radar.sqlite3"
            argv = ["radar.bot", "--once", "--db", str(missing_path)]
            with patch("radar.bot.sys.argv", argv), redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit) as caught:
                    main()
            self.assertEqual(caught.exception.code, 1)
            self.assertIn("Check --db or RADAR_DB", stderr.getvalue())
            self.assertNotIn(str(missing_path), stderr.getvalue())
        poll.assert_not_called()

    @patch("radar.bot.resolve_token")
    def test_missing_explicit_catalog_fails_before_prompting_or_polling(self, token):
        with TemporaryDirectory() as temp:
            missing = Path(temp) / "typo.json"
            argv = ["radar.bot", "--once", "--catalog", str(missing)]
            with patch("radar.bot.sys.argv", argv), redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit) as caught:
                    main()
            self.assertEqual(caught.exception.code, 2)
            self.assertIn("Catalog file is missing", stderr.getvalue())
        token.assert_not_called()

    @patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "100:configured"}, clear=True)
    @patch("radar.bot.Telegram")
    def test_polling_preflight_needs_a_username_and_known_webhook_status(self, telegram):
        cases = [
            ([{}], "could not verify the bot username"),
            ([{"username": "fixture_bot"}, {}], "could not verify webhook status"),
            ([{"username": "fixture_bot"}, {"url": "https://example.com/private"}],
             "A webhook is configured"),
            ([{"username": "fixture_bot"}, {"url": ""}], None),
        ]
        for responses, message in cases:
            with self.subTest(message=message), patch("radar.bot.sys.argv", ["radar.bot", "--check"]), \
                    redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
                api = telegram.return_value
                api.reset_mock()
                api.call.side_effect = responses
                if message:
                    with self.assertRaises(SystemExit) as error:
                        main()
                    self.assertEqual(error.exception.code, 1)
                    self.assertIn(message, stderr.getvalue())
                    self.assertNotIn("example.com/private", stderr.getvalue())
                    self.assertEqual(stdout.getvalue(), "")
                else:
                    main()
                    self.assertIn("Polling preflight OK for @fixture_bot", stdout.getvalue())
                    self.assertEqual(stderr.getvalue(), "")
                calls = [entry.args[0] for entry in api.call.call_args_list]
                self.assertEqual(calls, ["getMe", "getWebhookInfo"][:len(responses)])

    @patch("radar.bot.Telegram")
    @patch("radar.bot.resolve_token")
    def test_catalog_validation_never_needs_telegram_or_a_token(self, token, telegram):
        row = {
            "id": "opening", "title": "Opening", "organizer": "Org", "summary": "Description",
            "source": "https://example.com/opening",
        }
        with TemporaryDirectory() as temp:
            path = Path(temp) / "catalog.json"
            cases = (
                (None, 2, "Catalog file is missing"),
                ("{invalid JSON", 2, "Expecting property name"),
                (json.dumps([row, row]), 2, "unique lowercase slugs"),
                ("[]", 0, "Catalog valid: 0 entries, 0 current, 0 expired."),
                (json.dumps([row, {**row, "id": "closed", "deadline": "2000-01-01T00:00:00Z"}]),
                 0, "Catalog valid: 2 entries, 1 current, 1 expired."),
            )
            for content, code, message in cases:
                with self.subTest(code=code, content=content):
                    if content is not None:
                        path.write_text(content, encoding="utf-8")
                    argv = ["radar.bot", "--validate-catalog", "--catalog", str(path), "--prompt-token"]
                    with patch("radar.bot.sys.argv", argv), redirect_stdout(io.StringIO()) as stdout, \
                            redirect_stderr(io.StringIO()) as stderr:
                        if code:
                            with self.assertRaises(SystemExit) as caught:
                                main()
                            self.assertEqual(caught.exception.code, code)
                            self.assertIn(message, stderr.getvalue())
                            self.assertEqual(stdout.getvalue(), "")
                        else:
                            main()
                            self.assertEqual(stdout.getvalue().strip(), message)
                            self.assertEqual(stderr.getvalue(), "")
        token.assert_not_called()
        telegram.assert_not_called()
