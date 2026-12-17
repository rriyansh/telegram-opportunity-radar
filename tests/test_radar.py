import json
import sqlite3
from dataclasses import asdict
import tempfile
import threading
import unittest
import zlib
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from radar.bot import ApiError, Bot, DEMO, Opportunity, Store, Telegram, WIDGET, load_catalog, plain, rich, widget_state


def msg(text, user=7, chat=7, kind="private", **more):
    return {"message":{"text":text, "from":{"id":user},
                       "chat":{"id":chat, "type":kind}, **more}}


def callback(action, user=7, chat=7, message=1):
    return {"callback_query":{"id":"c1", "data":"radar:"+action, "from":{"id":user},
                              "message":{"chat":{"id":chat}, "message_id":message}}}


class Fake:
    def __init__(self, failures=None):
        self.calls, self.failures = [], dict(failures or {})
        self.sent = 0

    def call(self, method, **kwargs):
        self.calls.append((method, kwargs))
        if self.failures.get(method):
            raise ApiError(method, self.failures[method].pop(0))
        if method.startswith("send"):
            self.sent += 1
            return {"message_id":self.sent}
        return True


class BotTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.db.close)

    def test_rich_card_edit_and_foreign_callback(self):
        api = Fake()
        b = Bot(api, self.store, [])
        b.handle(msg("/demo"))
        b.handle(callback("save", user=8))
        b.handle(callback("save"))
        self.assertEqual([m for m, _ in api.calls],
                         ["sendRichMessage","answerCallbackQuery","answerCallbackQuery","editMessageText"])
        edit = api.calls[-1][1]
        self.assertEqual(edit["message_id"], 1)
        self.assertIn("Saved", json.dumps(edit["rich_message"]))
        self.assertEqual([k["style"] for k in rich(DEMO,"new")["blocks"][-1]["buttons"]],
                         ["primary", "success", "danger"])
        self.assertEqual(self.store.saved(7), [])  # demo never pollutes real saves

    def test_fallback_to_unstyled_in_same_forum_topic(self):
        api = Fake({"sendWidget":[404], "sendRichMessage":[400], "sendMessage":[400]})
        b = Bot(api, self.store, [])
        b.handle(msg("/widget", chat=-17, kind="supergroup", is_topic_message=True, message_thread_id=26))
        self.assertEqual([m for m, _ in api.calls], ["sendRichMessage", "sendMessage", "sendMessage"])
        self.assertEqual(api.calls[-1][1]["message_thread_id"], 26)
        self.assertNotIn("style", json.dumps(api.calls[-1][1]["reply_markup"]))
        b.handle(callback("skip", chat=-17))
        self.assertIn("Skipped", api.calls[-1][1]["text"])

    def test_widget_state_and_response_are_chat_scoped(self):
        api = Fake()
        b = Bot(api, self.store, [])
        b.handle(msg("/widget"))
        w = {"widget_query":{"id":"w1","from":{"id":7},"chat":{"id":7,"type":"private"},
                             "message_id":1,"type":{"type":"data"},"data":"save"}}
        b.handle(w)
        self.assertEqual([m for m,_ in api.calls], ["sendWidget", "answerWidgetQuery", "editMessageWidgetData"])
        state = json.loads(api.calls[-1][1]["chat_data"])
        self.assertEqual(state["status"],"saved")
        w["widget_query"]["from"]["id"] = 17
        b.handle(w)
        self.assertEqual(api.calls[-1][0],"answerWidgetQuery")
        self.assertIn("unavailable", api.calls[-1][1]["data"])
        self.assertLessEqual(len(zlib.compress(WIDGET.encode(),9)),4096)

    def test_widget_failure_falls_back_to_rich(self):
        api = Fake({"sendWidget":[404]})
        Bot(api, self.store, []).handle(msg("/widget"))
        self.assertEqual([m for m,_ in api.calls], ["sendWidget","sendRichMessage"])

    def test_timeout_never_sends_duplicate_with_fallback(self):
        api = Fake({"sendRichMessage":[0]})
        with self.assertRaises(ApiError):
            Bot(api, self.store, []).handle(msg("/demo"))
        self.assertEqual(len(api.calls), 1)

    def test_allowed_users(self):
        api = Fake()
        Bot(api, self.store, [], {8}).handle(msg("/demo"))
        self.assertEqual(api.calls, [])

    def test_only_current_entries_saved_privately_and_escape(self):
        api = Fake()
        live = Opportunity("x", "<Developer>", "A & B", "Tech role", "https://example.com/job")
        old = Opportunity("old", "Expired", "Other", "Old", "https://example.com/old", "2000-01-01T10:00:00+05:30")
        b = Bot(api, self.store, [old, live])
        b.handle(msg("/radar", chat=-1, kind="group"))
        self.assertEqual(api.sent, 1)
        b.handle(callback("save", chat=-1))
        b.handle(msg("/saved"))
        self.assertIn(live.source, api.calls[-1][1]["text"])
        self.assertIn("&lt;Developer&gt;", plain(live,"new")["text"])
        self.assertNotIn("Expired", json.dumps(api.calls))

    def test_radar_pages_reach_listings_beyond_the_first_three(self):
        api = Fake()
        listings = [
            Opportunity(f"role-{i}", f"Listing {i}", "Org", "Role", f"https://example.com/{i}")
            for i in range(1, 6)
        ]
        expired = Opportunity("expired", "Expired opening", "Org", "Role",
                              "https://example.com/expired", "2000-01-01T00:00:00Z")
        bot = Bot(api, self.store, [expired, *listings])
        topic = dict(chat=-17, kind="supergroup", is_topic_message=True, message_thread_id=26)
        bot.handle(msg("/radar", **topic))
        bot.handle(msg("/radar 2", **topic))
        cards = [payload["rich_message"]["blocks"][0]["text"] for method, payload in api.calls
                 if method == "sendRichMessage"]
        self.assertEqual(cards, [item.title for item in listings])
        self.assertTrue(all(payload["message_thread_id"] == 26 for _, payload in api.calls))
        self.assertIn("page 2 of 2", api.calls[-1][1]["text"])

        api.calls.clear()
        bot.handle(msg("/radar 3", **topic))
        self.assertEqual([method for method, _ in api.calls], ["sendMessage"])
        self.assertIn("1 to 2", api.calls[0][1]["text"])
        bot.handle(msg("/radar 2 extra", **topic))
        self.assertIn("select a page", api.calls[-1][1]["text"])

    def test_saved_keeps_expired_bookmarks_but_marks_them(self):
        api = Fake()
        bot = Bot(api, self.store, [])
        closed = Opportunity("past", "Closed opening", "Org", "Role",
                             "https://example.com/closed", "2000-01-01T00:00:00Z")
        open_ = Opportunity("soon", "Current opening", "Org", "Role",
                            "https://example.com/current", "2099-01-01T00:00:00Z")
        for message, entry in enumerate((closed, open_), 1):
            self.store.add(7, message, 7, entry, "plain")
            self.store.act(7, message, 7, "save")
        self.store.set_language(7, "hi")

        bot.handle(msg("/saved"))

        self.assertEqual(api.calls[-1][1]["text"].splitlines(), [
            "• Current opening — https://example.com/current",
            "• Closed opening (समय समाप्त) — https://example.com/closed",
        ])

    def test_saved_order_follows_the_save_action_not_card_creation(self):
        old = Opportunity("old-card", "Old card", "Org", "Role", "https://example.com/old")
        recent = Opportunity("later-card", "Later card", "Org", "Role", "https://example.com/later")
        self.store.add(7, 1, 7, old, "plain")
        self.store.add(7, 2, 7, recent, "plain")
        self.store.act(7, 2, 7, "save")
        self.store.act(7, 1, 7, "save")
        self.store.act(7, 2, 7, "details")

        self.assertEqual(self.store.saved(7), [old, recent])

    def test_saved_order_migrates_existing_bookmarks_and_survives_restart(self):
        old = Opportunity("old-card", "Old card", "Org", "Role", "https://example.com/old")
        recent = Opportunity("later-card", "Later card", "Org", "Role", "https://example.com/later")
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "legacy.sqlite3")
            with closing(sqlite3.connect(path)) as legacy, legacy:
                legacy.execute("""CREATE TABLE card (
                    chat INTEGER, message INTEGER, owner INTEGER NOT NULL,
                    opportunity TEXT NOT NULL, mode TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'new', PRIMARY KEY (chat, message)
                )""")
                for message, entry in enumerate((old, recent), 1):
                    legacy.execute("INSERT INTO card VALUES (7, ?, 7, ?, 'plain', 'saved')",
                                   (message, json.dumps(asdict(entry))))
            store = Store(path)
            with closing(store.db):
                self.assertEqual(store.saved(7), [recent, old])
                store.act(7, 1, 7, "save")
            reopened = Store(path)
            with closing(reopened.db):
                self.assertEqual(reopened.saved(7), [old, recent])

    def test_saved_uses_current_catalog_link_and_deadline_with_snapshot_fallback(self):
        api = Fake()
        stored = Opportunity("reopened", "Old opening", "Org", "Role",
                             "https://example.com/old", "2000-01-01T00:00:00Z")
        refreshed = Opportunity("reopened", "Reopened listing", "Org", "Role",
                                 "https://example.com/new", "2099-01-01T00:00:00Z")
        removed = Opportunity("archive", "Archived bookmark", "Org", "Role",
                              "https://example.com/archive", "2000-01-01T00:00:00Z")
        for message, entry in enumerate((removed, stored), 1):
            self.store.add(7, message, 7, entry, "plain")
            self.store.act(7, message, 7, "save")

        Bot(api, self.store, [refreshed]).handle(msg("/saved"))

        self.assertEqual(api.calls[-1][1]["text"].splitlines(), [
            "• Reopened listing — https://example.com/new",
            "• Archived bookmark (expired) — https://example.com/archive",
        ])
        self.assertEqual(self.store.saved(7), [stored, removed])

    def test_saved_keeps_complete_links_across_message_boundaries(self):
        api = Fake()
        b = Bot(api, self.store, [])
        listings = [
            Opportunity(f"job-{i}", "Developer " + "🧪" * 80, "Org", "Role",
                        f"https://example.com/{i}/" + "p" * 995)
            for i in range(11)
        ]
        for message, listing in enumerate(listings, 1):
            self.store.add(7, message, 7, listing, "plain")
            self.store.act(7, message, 7, "save")

        b.handle(msg("/saved"))
        self.assertGreater(len(api.calls), 1)
        actual = []
        for method, payload in api.calls:
            self.assertEqual((method, payload["chat_id"]), ("sendMessage", 7))
            text = payload["text"]
            self.assertLessEqual(len(text.encode("utf-16-le")) // 2, 3900)
            actual.extend(line for line in text.splitlines() if line.startswith("• "))
        self.assertEqual(actual, [
            f"• {entry.title} — {entry.source}" for entry in reversed(listings[1:])
        ])
        self.assertIn("page 1 of 2", api.calls[-1][1]["text"])

    def test_saved_pagination_keeps_old_bookmarks_reachable_and_updated(self):
        api = Fake()
        renewed = Opportunity("first", "Renewed opening", "Org", "Role",
                              "https://example.com/new", "2099-01-01T00:00:00Z")
        old = Opportunity(renewed.id, "Older snapshot", "Org", "Role",
                          "https://example.com/old", "2000-01-01T00:00:00Z")
        removed = Opportunity("second", "Removed bookmark", "Org", "Role",
                              "https://example.com/removed", "2000-01-01T00:00:00Z")
        for message, item in enumerate([old, removed] + [
            Opportunity(f"job-{i}", f"Listing {i}", "Org", "Role", f"https://example.com/{i}")
            for i in range(10)
        ], 1):
            self.store.add(7, message, 7, item, "plain")
            self.store.act(7, message, 7, "save")

        bot = Bot(api, self.store, [renewed])
        bot.handle(msg("/saved 2", chat=-100, kind="supergroup"))
        self.assertIn("privately", api.calls[-1][1]["text"])
        api.calls.clear()
        bot.handle(msg("/saved 2"))
        self.assertEqual(api.calls[0][1]["text"].splitlines(), [
            "• Removed bookmark (expired) — https://example.com/removed",
            "• Renewed opening — https://example.com/new",
        ])
        self.assertEqual(len(api.calls), 2)
        self.assertIn("page 2 of 2", api.calls[-1][1]["text"])

        bot.handle(msg("/saved 3"))
        self.assertIn("1 to 2", api.calls[-1][1]["text"])
        bot.handle(msg("/saved 0"))
        self.assertIn("select a bookmark page", api.calls[-1][1]["text"])

    def test_poll_rejects_a_malformed_batch_before_sending_or_checkpointing(self):
        class Poll(Fake):
            def __init__(self, result):
                super().__init__()
                self.result = result

            def call(self, method, **kwargs):
                if method == "getUpdates":
                    self.calls.append((method, kwargs))
                    return self.result
                return super().call(method, **kwargs)

        self.store.set_offset(41)
        valid = {"update_id": 41, **msg("/demo")}
        for result in ({"updates": []}, [valid, {}], [valid, {"update_id": "42"}]):
            with self.subTest(result=result):
                api = Poll(result)
                with self.assertRaisesRegex(ApiError, "invalid update batch"):
                    Bot(api, self.store, []).poll(once=True)
                self.assertEqual([method for method, _ in api.calls], ["getUpdates"])
                self.assertEqual(self.store.get_offset(), 41)

    def test_poll_does_not_replay_duplicates_or_regress_the_offset(self):
        class Poll(Fake):
            def call(self, method, **kwargs):
                if method == "getUpdates":
                    self.calls.append((method, kwargs))
                    return [
                        {"update_id": 42, **msg("/demo")},
                        {"update_id": 40, **msg("/demo")},
                        {"update_id": 42, **msg("/demo")},
                        {"update_id": 41, **msg("/help")},
                    ]
                return super().call(method, **kwargs)

        self.store.set_offset(41)
        api = Poll()
        Bot(api, self.store, []).poll(once=True)
        self.assertEqual([method for method, _ in api.calls],
                         ["getUpdates", "sendMessage", "sendRichMessage"])
        self.assertEqual(api.calls[0][1]["offset"], 41)
        self.assertEqual(self.store.get_offset(), 43)

        # Simulate an old batch being returned again after the poller restarts.
        api.calls.clear()
        Bot(api, self.store, []).poll(once=True)
        self.assertEqual([method for method, _ in api.calls], ["getUpdates"])
        self.assertEqual(api.calls[0][1]["offset"], 43)
        self.assertEqual(self.store.get_offset(), 43)

    def test_poll_checkpoint_survives_restart(self):
        class Poll(Fake):
            def call(self, method, **kwargs):
                if method == "getUpdates":
                    self.calls.append((method,kwargs))
                    return [{"update_id": 41, **msg("/demo")}] if kwargs["offset"] == 0 else []
                return super().call(method, **kwargs)
        with tempfile.TemporaryDirectory() as d:
            db = str(Path(d)/"store.db")
            api = Poll()
            for _ in range(2):
                store = Store(db)
                with closing(store.db):
                    Bot(api, store, []).poll(once=True)
            self.assertEqual(api.sent, 1)
            self.assertEqual(api.calls[-1][1]["offset"], 42)

    def test_catalog_rejects_duplicates_credentials_and_naive_time(self):
        good = dict(id="one", title="One", organizer="Org", summary="Text",
                    source="https://example.com/listing", deadline="2030-01-02T16:00:00+05:30")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "catalog.json"
            for rows in ([good,good], [{**good,"source":"https://foo@host.test"}],
                         [{**good,"deadline":"2030-01-02T16:00:00"}]):
                path.write_text(json.dumps(rows))
                with self.assertRaises(ValueError):
                    load_catalog(path)
            path.write_text(json.dumps([good]))
            self.assertTrue(load_catalog(path)[0].live(datetime.now(timezone.utc)))

    def test_catalog_rejects_incomplete_unicode_but_accepts_valid_emoji(self):
        row = dict(id="unicode", title="Research role 🧪", organizer="Équipe",
                   summary="समय की जानकारी", source="https://example.com/role")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.json"
            path.write_text(json.dumps([row]), encoding="utf-8")
            self.assertEqual(load_catalog(path)[0].title, row["title"])
            for field in ("title", "organizer", "summary", "source"):
                with self.subTest(field=field):
                    # Models an incomplete escaped emoji in an exported JSON catalog.
                    malformed = {**row, field: row[field] + chr(0xD83D)}
                    path.write_text(json.dumps([malformed]), encoding="utf-8")
                    with self.assertRaisesRegex(
                        ValueError, rf"^Catalog entry #1: {field} must contain valid Unicode text\."
                    ):
                        load_catalog(path)

    def test_catalog_source_validates_the_https_port(self):
        good = dict(id="one", title="One", organizer="Org", summary="Text")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.json"
            for port in ("not-a-port", "65536", "0"):
                with self.subTest(port=port):
                    path.write_text(json.dumps([{**good, "source": f"https://example.com:{port}/apply"}]))
                    with self.assertRaisesRegex(ValueError, "source must be an official HTTPS page"):
                        load_catalog(path)
            path.write_text(json.dumps([{**good, "source": "https://example.com:443/apply"}]))
            self.assertEqual(load_catalog(path)[0].source, "https://example.com:443/apply")

    def test_catalog_does_not_silently_override_repeated_fields(self):
        row = dict(id="opening", title="Opening", organizer="Org", summary="Description",
                   source="https://example.com/opening")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.json"
            repeated = json.dumps(row)[:-1] + ', "title": "Unintended replacement"}'
            path.write_text("[" + repeated + "]", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must not repeat object fields") as error:
                load_catalog(path)
            self.assertNotIn("Unintended replacement", str(error.exception))

    def test_catalog_errors_identify_row_and_field_without_echoing_values(self):
        good = dict(id="one", title="One", organizer="Org", summary="Text",
                    source="https://example.com/listing")
        cases = [
            ({"id": "two"}, "missing fields: organizer, source, summary, title"),
            ({**good, "id": 17}, "id must be a lowercase slug"),
            ({**good, "id": "two", "title": []}, "title must be non-empty text"),
            ({**good, "id": "two", "source": "https://private-note@[bad"}, "source must be"),
            (good, "duplicate id"),
        ]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "catalog.json"
            for row, expected in cases:
                with self.subTest(expected=expected):
                    path.write_text(json.dumps([good, row]))
                    with self.assertRaisesRegex(ValueError, "^Catalog entry #2: " + expected) as error:
                        load_catalog(path)
                    self.assertNotIn("private-note", str(error.exception))

    def test_catalog_deadline_requires_a_string_or_an_explicit_empty_value(self):
        good = dict(id="one", title="One", organizer="Org", summary="Text",
                    source="https://example.com/listing")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "catalog.json"
            for malformed in (None, False, 0, [], {}, "not a date"):
                with self.subTest(deadline=malformed):
                    path.write_text(json.dumps([{**good, "deadline": malformed}]))
                    with self.assertRaisesRegex(ValueError, "ISO 8601 string or empty"):
                        load_catalog(path)
            for valid in (good, {**good, "deadline": ""}):
                path.write_text(json.dumps([valid]))
                self.assertEqual(load_catalog(path)[0].deadline, "")

    def test_language_selection_persists_and_replies_use_it(self):
        api = Fake()
        with tempfile.TemporaryDirectory() as d:
            database = str(Path(d) / "radar.db")
            store = Store(database)
            with closing(store.db):
                bot = Bot(api, store, [])
                bot.handle(msg("/lang"))
                options = api.calls[-1][1]["reply_markup"]["inline_keyboard"][0]
                self.assertEqual([x["callback_data"] for x in options], ["lang:en", "lang:hi", "lang:hinglish"])
                selection = callback("unused")
                selection["callback_query"]["data"] = "lang:hi"
                selection["callback_query"]["message"]["chat"]["type"] = "private"
                bot.handle(selection)
                self.assertIn("भाषा सेट हो गई", api.calls[-1][1]["text"])
            store = Store(database)
            with closing(store.db):
                bot = Bot(api, store, [])
                bot.handle(msg("/demo"))
                out = api.calls[-1][1]["rich_message"]["blocks"]
                self.assertEqual(out[0]["text"], "इंटर्नशिप का नमूना")
                self.assertEqual(out[-1]["buttons"][1]["text"], "सेव करें")
                bot.handle(callback("save", message=api.sent))
                self.assertIn("सेव हो गया", str(api.calls[-1]))

    def test_language_callback_rejects_group_and_other_accounts(self):
        for actor, chat, chat_type in ((17,7,"private"), (7,-17,"group")):
            api = Fake()
            selection = callback("unused", user=actor, chat=chat)
            selection["callback_query"]["message"]["chat"]["type"] = chat_type
            selection["callback_query"]["data"] = "lang:hi"
            Bot(api, self.store, []).handle(selection)
            self.assertIsNone(self.store.get_language(actor))
            self.assertEqual([m for m,_ in api.calls], ["answerCallbackQuery"])

    def test_localized_widget_is_byte_bounded(self):
        long = Opportunity("one","Role","Org","📝" * 400,"https://example.com")
        data = widget_state(long,"reviewed",expanded=True,locale="hi")
        self.assertLessEqual(len(data.encode("utf-8")),1024)
        parsed = json.loads(data)
        self.assertEqual(parsed["labels"]["save"],"सेव करें")
        self.assertIn("📝",parsed["label"])

    def test_hindi_language_code_and_custom_default(self):
        api = Fake()
        bot = Bot(api,self.store,[],default_locale="hinglish")
        entry = msg("/start")
        entry["message"]["from"]["language_code"] = "hi-IN"
        bot.handle(entry)
        self.assertIn("खुले अवसर",api.calls[-1][1]["text"])
        bot.handle(msg("/start",user=8,chat=8))
        self.assertIn("listings dekho",api.calls[-1][1]["text"])

    def test_http_mock_round_trip(self):
        history = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                history.append((self.path, payload))
                result = [{"update_id":1, **msg("/demo")}] if self.path.endswith("getUpdates") else {"message_id":99}
                body = json.dumps({"ok":True, "result":result}).encode()
                self.send_response(200)
                self.send_header("Content-Length",str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                api = Telegram("100:mock-test-token",base_url=f"http://127.0.0.1:{server.server_port}")
                Bot(api,self.store,[]).poll(once=True)
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual([p.rsplit("/",1)[1] for p,_ in history], ["getUpdates","sendRichMessage"])
        self.assertEqual(history[1][1]["rich_message"]["blocks"][0]["size"],2)
        self.assertEqual(self.store.get_offset(),2)


if __name__ == "__main__":
    unittest.main()
