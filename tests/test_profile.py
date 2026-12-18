import json
import unittest
from unittest.mock import MagicMock, patch

from radar.bot import Telegram
from radar.profile import ABOUT, COMMANDS, DESCRIPTION, NAME, avatar_png, publish


class ProfileTests(unittest.TestCase):
    def test_refuses_to_modify_wrong_bot(self):
        api = MagicMock()
        api.call.return_value = {"username": "AnotherBot"}
        with self.assertRaisesRegex(ValueError, "different bot"):
            publish(api, "PowerToolRobot")
        api.call.assert_called_once_with("getMe")
        api.upload_png.assert_not_called()

    def test_does_not_write_if_telegram_omits_username(self):
        for response in (None, [], {}, {"username": None}, {"username": ""}):
            with self.subTest(response=response):
                api = MagicMock()
                api.call.return_value = response
                with self.assertRaisesRegex(ValueError, "did not return the bot username"):
                    publish(api, "PowerToolRobot")
                api.call.assert_called_once_with("getMe")
                api.upload_png.assert_not_called()

    def test_missing_confirmation_is_reported_cleanly(self):
        api = MagicMock()
        api.call.side_effect = [{"username": "PowerToolRobot"}, True, True, True, True, None]
        api.upload_png.return_value = True
        with patch("radar.profile.avatar_png", return_value=b"placeholder-png"):
            with self.assertRaisesRegex(ValueError, "saved field from getMyName"):
                publish(api, "PowerToolRobot")

    def test_profile_payloads_and_confirmation_reads(self):
        api = MagicMock()
        commands = [{"command": k, "description": v} for k, v in COMMANDS]
        api.call.side_effect = [{"username":"PowerToolRobot"}, True, True, True, True,
                                {"name":NAME}, {"short_description":ABOUT},
                                {"description":DESCRIPTION}, commands]
        api.upload_png.return_value = True
        with patch("radar.profile.avatar_png", return_value=b"placeholder-png"):
            self.assertEqual(publish(api, "@powertoolrobot"), "PowerToolRobot")
        method, field, name, data, fields = api.upload_png.call_args.args
        self.assertEqual((method, field, name, data), ("setMyProfilePhoto", "avatar", "toolbox.png", b"placeholder-png"))
        self.assertEqual(json.loads(fields["photo"]), {"type":"static", "photo":"attach://avatar"})

    def test_actual_icon_png_size_and_upload_boundary(self):
        data = avatar_png()
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(data[16:24], b"\x00\x00\x02\x00" * 2)
        api = Telegram("123:fixture")
        api.opener = MagicMock()
        api.opener.open.return_value.__enter__.return_value.read.return_value = b'{"ok":true,"result":true}'
        api.upload_png("setMyProfilePhoto", "avatar", "toolbox.png", data, {"photo": '{"type":"static","photo":"attach://avatar"}'})
        body = api.opener.open.call_args.args[0].data
        self.assertIn(b'attach://avatar', body)
        self.assertIn(data, body)
