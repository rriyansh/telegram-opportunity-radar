import unittest
from unittest.mock import patch

from radar.bot import Bot, Store
from radar.media import media_text
from test_radar import Fake, msg


class MediaHomeTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)
        self.api = Fake()
        self.api.bot_user_id = 456
        self.bot = Bot(self.api, self.store, [])

    def test_start_tappable_private_menu(self):
        self.bot.handle(msg("/start"))
        rows = self.api.calls[-1][1]["reply_markup"]["inline_keyboard"]
        self.assertEqual([r[0]["callback_data"] for r in rows], ["home:video", "home:qr", "home:profile"])
        self.bot.handle(msg("/start", chat=-100, kind="group"))
        self.assertNotIn("reply_markup", self.api.calls[-1][1])

    def test_callback_force_reply_and_matching_origin(self):
        query = {"id": "q", "from": {"id": 7}, "data": "home:profile",
                 "message": {"chat": {"id": 7, "type": "private"}, "message_id": 5}}
        self.bot.handle({"callback_query": query})
        response = self.api.calls[-1][1]
        self.assertTrue(response["reply_markup"]["force_reply"])
        self.bot.handle(msg("someuser", reply_to_message={"text": response["text"], "from": {"id": 456, "is_bot": True}}))
        self.assertEqual(self.api.calls[-1][1]["reply_markup"]["inline_keyboard"][0][0]["url"],
                         "https://x.com/someuser")
        count = len(self.api.calls)
        self.bot.handle(msg("someuser", reply_to_message={"text": response["text"], "from": {"id": 789, "is_bot": True}}))
        self.assertEqual(len(self.api.calls), count)
        query["from"] = {"id": 8}
        self.bot.handle({"callback_query": query})
        self.assertEqual(self.api.calls[-1][0], "answerCallbackQuery")

    @patch("radar.bot.qr_png", return_value=b"fixture")
    def test_qr_preserves_whitespace_in_the_payload(self, encode):
        self.api.send_qr = lambda user, png: None
        self.bot.handle(msg("/qr first line\nsecond line  "))
        encode.assert_called_with("first line\nsecond line  ")
        self.bot.handle(msg("  keep both ends  ", reply_to_message={
            "text": media_text("en", "prompt_qr"), "from": {"id": 456, "is_bot": True},
        }))
        encode.assert_called_with("  keep both ends  ")

    def test_natural_input_and_qr_reply_priority(self):
        self.bot.handle(msg("https://v.redd.it/sample/DASH_720.mp4"))
        self.assertEqual(self.api.calls[-1][0], "sendVideo")
        self.bot.handle(msg("@sample"))
        self.assertEqual(self.api.calls[-1][1]["reply_markup"]["inline_keyboard"][0][0]["url"],
                         "https://x.com/sample")
        self.api.send_qr = lambda user, png: self.api.calls.append(("png", {"user": user, "png": png}))
        self.bot.handle(msg("https://example.com", reply_to_message={
            "text": media_text("hi", "prompt_qr"), "from": {"id": 456, "is_bot": True}}))
        self.assertEqual(self.api.calls[-1][0], "png")
        self.assertTrue(self.api.calls[-1][1]["png"].startswith(b"\x89PNG"))
