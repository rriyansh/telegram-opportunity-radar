import unittest
from unittest.mock import MagicMock

from radar.bot import ApiError, Bot, Store, Telegram
from radar.media import MediaError, qr_png, video_url
from test_radar import Fake, msg


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)

    def test_real_qr_png_and_multipart_transport(self):
        png = qr_png("https://example.com/नमस्ते")
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        with self.assertRaisesRegex(MediaError, "qr_usage"):
            qr_png("€" * 334)
        api = Telegram("123:fixture")
        api.opener = MagicMock()
        api.opener.open.return_value.__enter__.return_value.read.return_value = b'{"ok":true,"result":{}}'
        Bot(api, self.store, []).handle(msg("/qr https://example.com/नमस्ते"))
        request = api.opener.open.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/sendPhoto"))
        self.assertIn(b'filename="qr.png"', request.data)
        self.assertIn(png, request.data)
        self.assertIn(b'\r\n7\r\n', request.data)

    def test_public_video_is_forwarded_only_to_telegram(self):
        api = Fake()
        bot = Bot(api, self.store, [])
        source = "https://v.redd.it/sample/DASH_720.mp4"
        bot.handle(msg("/video " + source))
        self.assertEqual(api.calls, [("sendVideo", {"chat_id": 7, "video": source, "supports_streaming": True})])
        for broken in (
            "https://x.com/a/status/123",
            "https://video.twimg.com@localhost/ext_tw_video/123/vid/a.mp4",
            "https://v.redd.it.example.com/sample/DASH_720.mp4",
            "https://v.redd.it/sample/DASH_720.mp4?secret=1",
            "http://v.redd.it/sample/DASH_720.mp4",
            "https://v.redd.it/sample/%44ASH_720.mp4",
        ):
            with self.subTest(broken=broken), self.assertRaises(MediaError):
                video_url(broken)
        self.assertEqual(video_url("https://video.twimg.com/ext_tw_video/123/pu/vid/a.mp4?tag=12"),
                         "https://video.twimg.com/ext_tw_video/123/pu/vid/a.mp4?tag=12")

    def test_video_rejection_help_no_duplicate_after_timeout(self):
        cmd = msg("/video https://v.redd.it/sample/DASH_720.mp4")
        api = Fake({"sendVideo": [400, 0]})
        bot = Bot(api, self.store, [])
        bot.handle(cmd)
        self.assertIn("couldn't fetch", api.calls[1][1]["text"])
        with self.assertRaises(ApiError):
            bot.handle(cmd)
        self.assertEqual(len(api.calls), 3)

    def test_profiles_private_and_allowlist_respected(self):
        api = Fake()
        bot = Bot(api, self.store, [], allowed_users={7})
        bot.handle(msg("/profile @my_name"))
        rows = api.calls[0][1]["reply_markup"]["inline_keyboard"]
        self.assertEqual([r[0]["url"] for r in rows], [
            "https://x.com/my_name", "https://www.reddit.com/user/my_name/", "https://www.instagram.com/my_name/"])
        bot.handle(msg("/profile @my_name", user=42, chat=42))
        self.assertEqual(len(api.calls), 1)
        bot.handle(msg("/profile @my_name", chat=77, kind="group"))
        self.assertNotIn("reply_markup", api.calls[-1][1])
