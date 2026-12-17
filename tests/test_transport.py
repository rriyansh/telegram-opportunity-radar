import io
import json
import socket
import ssl
import unittest
from unittest.mock import MagicMock
from urllib.error import HTTPError, URLError

from radar.bot import ApiError, Telegram


class TransportTests(unittest.TestCase):
    def test_transport_hints_do_not_expose_exception_text(self):
        for failure, message in (
            (URLError(socket.gaierror("placeholder-sensitive-url")), "DNS lookup failed"),
            (URLError(ssl.SSLCertVerificationError("placeholder-sensitive-url")), "TLS certificate verification failed"),
            (TimeoutError("placeholder-sensitive-url"), "did not respond in time"),
            (OSError("placeholder-sensitive-url"), "Could not reach Telegram"),
        ):
            with self.subTest(message=message):
                api = Telegram("123:fixture")
                api.opener = MagicMock()
                api.opener.open.side_effect = failure
                with self.assertRaises(ApiError) as raised:
                    api.call("getUpdates")
                self.assertEqual(raised.exception.code, 0)
                self.assertIn(message, str(raised.exception))
                self.assertNotIn("placeholder-sensitive-url", str(raised.exception))
                self.assertTrue(raised.exception.__suppress_context__)

    def test_http_error_with_non_object_json_remains_an_api_error(self):
        api = Telegram("123:fixture")
        api.opener = MagicMock()
        api.opener.open.side_effect = HTTPError(
            "https://example.invalid", 503, "fixture", {}, io.BytesIO(b"[]")
        )
        with self.assertRaises(ApiError) as raised:
            api.call("getUpdates")
        self.assertEqual((raised.exception.code, raised.exception.retry_after), (503, 0))

    def test_error_envelope_uses_only_valid_integer_backoff(self):
        for params, delay in ((None, 0), ({"retry_after": "later"}, 0),
                              ({"retry_after": -1}, 0), ({"retry_after": 7}, 7)):
            with self.subTest(params=params):
                api = Telegram("123:fixture")
                api.opener = MagicMock()
                api.opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(
                    {"ok": False, "error_code": 429, "parameters": params}
                ).encode()
                with self.assertRaises(ApiError) as raised:
                    api.call("getUpdates")
                self.assertEqual((raised.exception.code, raised.exception.retry_after), (429, delay))

    def test_invalid_api_payloads(self):
        for payload, message in (
            (b"<html>placeholder-sensitive-url</html>", "unreadable response"),
            (json.dumps([]).encode(), "unexpected response"),
            (json.dumps({"ok": True}).encode(), "missing its result"),
        ):
            with self.subTest(message=message):
                api = Telegram("123:fixture")
                api.opener = MagicMock()
                api.opener.open.return_value.__enter__.return_value.read.return_value = payload
                with self.assertRaisesRegex(ApiError, message):
                    api.call("getUpdates")
