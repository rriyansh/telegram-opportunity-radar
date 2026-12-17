"""Long-polling Telegram Bot API client and workflow. Python 3.11+, stdlib only."""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from getpass import GetPassWarning, getpass
from html import escape
from http.client import HTTPException
import json
import logging
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import sqlite3
import ssl
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import warnings
import zlib

from .media import MediaError, media_text, menu, menu_action, profile_links, qr_png, video_url
from .i18n import LANGUAGES, LANGUAGE_NAMES, auto_language, tr

LOG = logging.getLogger("radar")
ACTIONS = {"details", "save", "skip"}
RADAR_PAGE_SIZE = 3
SAVED_PAGE_SIZE = 10
TOKEN = re.compile(r"\d+:[\w-]+", re.ASCII)
WIDGET = Path(__file__).with_name("widget.html").read_text(encoding="utf-8")


class ApiError(Exception):
    def __init__(self, method: str, code: int, retry_after: int = 0, *, detail: str | None = None):
        message = f"{method} failed (code {code})"
        super().__init__(f"{message}: {detail}" if detail else message)
        self.code, self.retry_after = code, retry_after


def transport_hint(error: BaseException) -> str:
    # Never show the original exception; it may include the request URL or token.
    reason = error.reason if isinstance(error, URLError) else error
    if isinstance(reason, ssl.SSLCertVerificationError):
        return "TLS certificate verification failed. Check Python's trusted certificates."
    if isinstance(reason, ssl.SSLError):
        return "TLS connection failed. Check your network or proxy."
    if isinstance(reason, socket.gaierror):
        return "DNS lookup failed. Check whether api.telegram.org resolves."
    if isinstance(reason, TimeoutError):
        return "Telegram did not respond in time. Check your connection."
    if isinstance(reason, ValueError):
        return "Telegram returned an unreadable response. Check your network or proxy."
    return "Could not reach Telegram. Check your connection or proxy."


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def retry_after(payload) -> int:
    parameters = payload.get("parameters") if isinstance(payload, dict) else None
    delay = parameters.get("retry_after") if isinstance(parameters, dict) else None
    return delay if type(delay) is int and delay >= 0 else 0


class Telegram:
    def __init__(self, token: str, *, base_url: str = "https://api.telegram.org"):
        if not TOKEN.fullmatch(token):
            raise ValueError("Set TELEGRAM_BOT_TOKEN to your BotFather token.")
        self.bot_user_id = int(token.split(":", 1)[0])
        self.endpoint = base_url.rstrip("/") + "/bot" + token + "/"
        self.opener = build_opener(NoRedirect())

    def call(self, method: str, **params):
        request = Request(
            self.endpoint + method, json.dumps(params, ensure_ascii=False).encode(),
            {"Content-Type": "application/json"}, method="POST",
        )
        return self._request(method, request)

    def send_qr(self, chat_id: int, png: bytes):
        return self.upload_png("sendPhoto", "photo", "qr.png", png, {"chat_id": f"{chat_id:d}"})

    def upload_png(self, method: str, field: str, filename: str, png: bytes, fields: dict):
        # Callers supply only fixed field names, file names and bot-owned payloads.
        boundary = secrets.token_hex(24)
        parts = [
            (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n"
             f"{value}\r\n").encode("utf-8") for key, value in fields.items()
        ]
        parts.extend([
            (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; "
             f"filename=\"{filename}\"\r\nContent-Type: image/png\r\n\r\n").encode("ascii"),
            png, f"\r\n--{boundary}--\r\n".encode("ascii"),
        ])
        request = Request(self.endpoint + method, b"".join(parts),
                          {"Content-Type": f"multipart/form-data; boundary={boundary}"}, method="POST")
        return self._request(method, request)

    def _request(self, method: str, request: Request):
        try:
            with self.opener.open(request, timeout=35) as response:
                result = json.load(response)
        except HTTPError as exc:
            with exc:
                try:
                    error = json.load(exc)
                except (ValueError, OSError, HTTPException):
                    error = {}
            raise ApiError(method, exc.code, retry_after(error)) from None
        except (OSError, HTTPException, ValueError) as exc:
            raise ApiError(method, 0, detail=transport_hint(exc)) from None
        if not isinstance(result, dict) or type(result.get("ok")) is not bool:
            raise ApiError(method, 0, detail="Telegram returned an unexpected response.") from None
        if not result["ok"]:
            code = result.get("error_code")
            raise ApiError(method, code if type(code) is int else 0, retry_after(result))
        if "result" not in result:
            raise ApiError(method, 0, detail="Telegram response was missing its result.") from None
        return result["result"]


@dataclass(frozen=True)
class Opportunity:
    id: str
    title: str
    organizer: str
    summary: str
    source: str = ""
    deadline: str = ""
    demo: bool = False

    def live(self, now: datetime) -> bool:
        deadline = datetime.fromisoformat(self.deadline) if self.deadline else None
        return not self.demo and (deadline is None or deadline > now)


def load_catalog(path: Path, *, require_file: bool = False) -> list[Opportunity]:
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if require_file:
            raise ValueError(f"Catalog file is missing: {path}") from None
        return []
    def read_unique_fields(pairs):
        fields = {}
        for key, value in pairs:
            if key in fields:
                raise ValueError("Catalog JSON must not repeat object fields.")
            fields[key] = value
        return fields

    catalog = json.loads(raw, object_pairs_hook=read_unique_fields)
    if not isinstance(catalog, list) or len(catalog) > 250:
        raise ValueError("Catalog must be an array of up to 250 entries.")
    required = {"id", "title", "organizer", "summary", "source"}
    seen = set()
    rows = []
    for number, entry in enumerate(catalog, 1):
        prefix = f"Catalog entry #{number}"
        if not isinstance(entry, dict):
            raise ValueError(f"{prefix}: expected a JSON object.")
        missing = required - entry.keys()
        if missing:
            raise ValueError(f"{prefix}: missing fields: {', '.join(sorted(missing))}.")
        if entry.keys() - (required | {"deadline"}):
            raise ValueError(f"{prefix}: unknown fields.")
        item = Opportunity(**entry)
        for name, limit in (("title", 100), ("organizer", 80), ("summary", 400), ("source", 1024)):
            value = getattr(item, name)
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise ValueError(f"{prefix}: {name} must be non-empty text of at most {limit} characters.")
            # Escaped lone surrogates can survive JSON parsing but cannot be
            # encoded in the bot's UTF-8 transport or saved message output.
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                raise ValueError(f"{prefix}: {name} must contain valid Unicode text.") from None
        if not isinstance(item.id, str) or not re.fullmatch(r"[a-z0-9-]{1,32}", item.id):
            raise ValueError(f"{prefix}: id must be a lowercase slug of at most 32 characters.")
        if item.id in seen:
            raise ValueError(f"{prefix}: duplicate id; use unique lowercase slugs.")
        url_error = f"{prefix}: source must be an official HTTPS page without credentials."
        try:
            url = urlsplit(item.source)
            port = url.port
        except ValueError:
            raise ValueError(url_error) from None
        if (url.scheme != "https" or not url.hostname or url.username or url.password or port == 0 or
                any(c.isspace() or ord(c) < 32 or c == "\\" for c in item.source)):
            raise ValueError(url_error)
        deadline_error = f"{prefix}: deadline must be an ISO 8601 string or empty."
        if not isinstance(item.deadline, str):
            raise ValueError(deadline_error)
        if item.deadline:
            try:
                deadline = datetime.fromisoformat(item.deadline)
            except ValueError:
                raise ValueError(deadline_error) from None
            if deadline.utcoffset() is None:
                raise ValueError(f"{prefix}: deadline needs an explicit time zone.")
        rows.append(item)
        seen.add(item.id)
    return rows


DEMO = Opportunity("demo", "Sample internship card", "Opportunity Radar",
                   "Demonstration only. This is not a live internship or an application link.", demo=True)


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS card (
                chat INTEGER, message INTEGER, owner INTEGER NOT NULL,
                opportunity TEXT NOT NULL, mode TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new',
                save_order INTEGER,
                PRIMARY KEY (chat, message)
            );
            CREATE TABLE IF NOT EXISTS preference (owner INTEGER PRIMARY KEY, locale TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS cursor (id INTEGER PRIMARY KEY CHECK (id=1), offset INTEGER);
        """)
        # Older databases keep their last known row order, but new saves rank
        # by the action rather than the time Telegram first showed the card.
        if not any(column["name"] == "save_order" for column in self.db.execute("PRAGMA table_info(card)")):
            self.db.execute("ALTER TABLE card ADD COLUMN save_order INTEGER")
        self.db.execute("CREATE INDEX IF NOT EXISTS card_save_order ON card(save_order)")

    def add(self, chat: int, message: int, owner: int, item: Opportunity, mode: str):
        with self.db:
            self.db.execute("INSERT INTO card(chat,message,owner,opportunity,mode) VALUES (?,?,?,?,?)",
                            (chat, message, owner, json.dumps(asdict(item)), mode))

    def act(self, chat: int, message: int, owner: int, action: str):
        with self.db:
            row = self.db.execute("SELECT * FROM card WHERE chat=? AND message=? AND owner=?",
                                  (chat, message, owner)).fetchone()
            if row is None:
                return None
            status = row["status"]
            next_status = {"save":"saved", "skip":"skipped", "details":"reviewed"}[action]
            if action == "details" and status != "new":
                next_status = status
            if action == "save":
                self.db.execute(
                    """UPDATE card SET status=?,
                       save_order=(SELECT COALESCE(MAX(save_order), 0) + 1 FROM card)
                       WHERE chat=? AND message=?""",
                    (next_status, chat, message),
                )
            else:
                self.db.execute("UPDATE card SET status=? WHERE chat=? AND message=?",
                                (next_status, chat, message))
        return Opportunity(**json.loads(row["opportunity"])), row["mode"], next_status

    def saved(self, owner: int) -> list[Opportunity]:
        rows = self.db.execute("SELECT opportunity FROM card WHERE owner=? AND status='saved' "
                               "ORDER BY save_order DESC, rowid DESC", (owner,))
        items = {}
        for row in rows:
            entry = Opportunity(**json.loads(row[0]))
            if not entry.demo:
                items.setdefault(entry.id, entry)
        return list(items.values())

    def get_language(self, owner: int):
        row = self.db.execute("SELECT locale FROM preference WHERE owner=?", (owner,)).fetchone()
        return row[0] if row else None

    def set_language(self, owner: int, locale: str):
        if locale not in LANGUAGES:
            raise ValueError("Unsupported locale.")
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO preference VALUES (?,?)", (owner, locale))

    def get_offset(self):
        row = self.db.execute("SELECT offset FROM cursor WHERE id=1").fetchone()
        return row[0] if row else 0

    def set_offset(self, offset):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO cursor VALUES (1,?)", (offset,))


def flow(status: str, locale: str = "en") -> str:
    active = {"new": "review", "reviewed": "decide", "saved": "follow", "skipped": "decide"}[status]
    return " → ".join(f"[{tr(locale, step)}]" if step == active else tr(locale, step)
                      for step in ("review", "decide", "follow"))


def title(item: Opportunity, locale: str) -> str:
    return tr(locale, "demo_title") if item.demo else item.title


def details(item: Opportunity, locale: str = "en") -> str:
    if item.demo:
        return tr(locale, "demo_body")
    due = item.deadline or tr(locale, "unknown")
    if item.deadline and not item.live(datetime.now(timezone.utc)):
        due += f" ({tr(locale, 'expired')})"
    return f"{item.summary}\n{tr(locale, 'deadline')}: {due}"


def buttons(item: Opportunity, locale: str = "en"):
    row = [
        {"text":tr(locale, "details"), "callback_data":"radar:details", "style":"primary"},
        {"text":tr(locale, "save"), "callback_data":"radar:save", "style":"success"},
        {"text":tr(locale, "skip"), "callback_data":"radar:skip", "style":"danger"},
    ]
    if item.source:
        row.append({"text":tr(locale, "source"), "url":item.source, "style":"primary"})
    return row


def rich(item: Opportunity, status: str, locale: str = "en") -> dict:
    row = buttons(item, locale)
    return {"blocks":[
        {"type":"heading", "text":title(item, locale), "size":2}, {"type":"paragraph", "text":item.organizer},
        {"type":"paragraph", "text":flow(status, locale)}, {"type":"paragraph", "text":tr(locale, status)},
        {"type":"paragraph", "text":details(item, locale)},
        {"type":"buttons", "buttons":row[:3]},
        *([{"type":"buttons", "buttons":row[3:]}] if item.source else []),
    ]}


def plain(item: Opportunity, status: str, *, colored: bool = True, locale: str = "en") -> dict:
    row = buttons(item, locale)
    if not colored:
        row = [{k:v for k,v in button.items() if k != "style"} for button in row]
    return {"text": f"<b>{escape(title(item, locale))}</b>\n{escape(item.organizer)}\n\n"
                    f"<code>{escape(flow(status, locale))}</code>\n{escape(tr(locale, status))}\n\n{escape(details(item, locale))}",
            "parse_mode":"HTML", "reply_markup":{"inline_keyboard":[row[:3], *([row[3:]] if len(row) > 3 else [])]}}


def widget_state(item: Opportunity, status: str, *, expanded: bool = False, locale: str = "en") -> str:
    state = {"status":status, "label":tr(locale, status),
             "labels":{key:tr(locale, key) for key in ("review", "decide", "follow", "details", "save", "skip", "retry")}}
    def dump():
        return json.dumps(state, ensure_ascii=False, separators=(",",":"))

    base = len(dump().encode("utf-8"))
    if expanded:
        # Shrink at codepoint boundaries; include escaping and non-ASCII bytes in the Telegram limit.
        body = details(item, locale)[:240]
        while body:
            state["label"] = f"{tr(locale, status)}: {body}"
            if len(dump().encode("utf-8")) <= 1024:
                break
            body = body[:-1]
        if not body:
            state["label"] = tr(locale, status)
    assert base <= 1024
    return dump()


class Bot:
    def __init__(self, api, store: Store, catalog: list[Opportunity], allowed_users: set[int] | None = None, default_locale: str = "en"):
        self.api, self.store, self.catalog = api, store, catalog
        self.allowed_users = allowed_users or set()
        self.default_locale = default_locale

    def locale(self, user: dict) -> str:
        return self.store.get_language(user.get("id", 0)) or auto_language(user.get("language_code"), self.default_locale)

    def permit(self, user: int) -> bool:
        return user > 0 and (not self.allowed_users or user in self.allowed_users)

    def send_card(self, chat, owner, item, private, widget=False, thread=None, locale="en"):
        target = {"chat_id":chat, **({"message_thread_id":thread} if thread else {})}
        response = None
        if widget and private:
            try:
                response = self.api.call("sendWidget", **target, html=WIDGET, allow_queries=True,
                                         chat_data=widget_state(item, "new", locale=locale),
                                         caption=title(item, locale) + (f"\n{item.source}" if item.source else ""))
                mode = "widget"
            except ApiError as exc:
                if exc.code not in (400, 404, 501):
                    raise
        if response is None:
            try:
                response = self.api.call("sendRichMessage", **target, rich_message=rich(item, "new", locale))
                mode = "rich"
            except ApiError as exc:
                if exc.code not in (400, 404, 501):
                    raise
                try:
                    response = self.api.call("sendMessage", **target, **plain(item, "new", locale=locale))
                    mode = "plain"
                except ApiError as secondary:
                    if secondary.code != 400:
                        raise
                    response = self.api.call("sendMessage", **target, **plain(item, "new", colored=False, locale=locale))
                    mode = "plain_unstyled"
        self.store.add(chat, response["message_id"], owner, item, mode)

    def handle(self, update):
        if query := update.get("callback_query"):
            self.callback(query)
            return
        if query := update.get("widget_query"):
            self.widget(query)
            return
        message = update.get("message") or {}
        raw_text = message.get("text", "")
        text = raw_text.strip()
        if not text:
            return
        chat, user = message["chat"], message.get("from", {}).get("id", 0)
        if not self.permit(user):
            return
        locale = self.locale(message["from"])
        if text.startswith("/"):
            command, *parts = raw_text.lstrip().split(maxsplit=1)
            command = command.split("@", 1)[0]
        elif chat["type"] == "private" and chat["id"] == user:
            reply = message.get("reply_to_message") or {}
            sender = reply.get("from") or {}
            own_id = getattr(self.api, "bot_user_id", None)
            action = (menu_action(reply.get("text", "")) if own_id is not None and
                      sender.get("id") == own_id and sender.get("is_bot") is True else None)
            if action:
                command, parts = "/" + action, [raw_text]
            elif text.startswith("https://") and not any(c.isspace() for c in text):
                command, parts = "/video", [text]
            elif text.startswith("@") and not any(c.isspace() for c in text):
                command, parts = "/profile", [text]
            else:
                return
        else:
            return
        thread = message.get("message_thread_id") if message.get("is_topic_message") else None
        target = {"chat_id":chat["id"], **({"message_thread_id":thread} if thread else {})}
        if command in ("/tools", "/qr", "/video", "/profile"):
            if chat["type"] != "private" or chat["id"] != user:
                self.api.call("sendMessage", **target, text=tr(locale, "private"))
                return
            argument = parts[0] if parts else ""
            if command != "/qr":
                argument = argument.strip()
            try:
                if command == "/qr":
                    png = qr_png(argument)
                    self.api.send_qr(chat["id"], png)
                elif command == "/video":
                    url = video_url(argument)
                    try:
                        self.api.call("sendVideo", **target, video=url, supports_streaming=True)
                    except ApiError as error:
                        if error.code not in (400, 413):
                            raise
                        self.api.call("sendMessage", **target, text=media_text(locale, "video_refused"))
                elif command == "/profile":
                    markup = {"inline_keyboard": [[{"text": label, "url": url}]
                                                  for label, url in profile_links(argument)]}
                    self.api.call("sendMessage", **target, text=media_text(locale, "profiles"),
                                  reply_markup=markup)
                else:
                    self.api.call("sendMessage", **target, **menu(locale))
            except MediaError as error:
                self.api.call("sendMessage", **target, text=media_text(locale, str(error)))
        elif command == "/lang":
            if chat["type"] != "private":
                self.api.call("sendMessage", **target, text=tr(locale, "private"))
                return
            choice = parts[0].strip().lower() if parts else ""
            if choice in LANGUAGES:
                self.store.set_language(user, choice)
                self.api.call("sendMessage", **target, text=tr(choice, "changed").format(language=LANGUAGE_NAMES[choice]))
            elif choice:
                self.api.call("sendMessage", **target, text=tr(locale, "usage"))
            else:
                self.api.call("sendMessage", **target, text=tr(locale, "choose"), reply_markup={
                    "inline_keyboard":[[{"text":LANGUAGE_NAMES[key], "callback_data":f"lang:{key}"} for key in LANGUAGES]]
                })
        elif command in ("/demo", "/widget"):
            self.send_card(chat["id"], user, DEMO, chat["type"]=="private",
                           widget=command=="/widget", thread=thread, locale=locale)
        elif command == "/radar":
            raw_page = parts[0].strip() if parts else "1"
            if not re.fullmatch(r"[1-9][0-9]{0,2}", raw_page):
                self.api.call("sendMessage", **target, text=tr(locale, "radar_page_usage"))
                return
            now = datetime.now(timezone.utc)
            live = [entry for entry in self.catalog if entry.live(now)]
            if not live:
                self.api.call("sendMessage", **target, text=tr(locale, "empty"))
                return
            page = int(raw_page)
            page_count = (len(live) + RADAR_PAGE_SIZE - 1) // RADAR_PAGE_SIZE
            if page > page_count:
                self.api.call("sendMessage", **target,
                              text=tr(locale, "radar_page_missing").format(total=page_count))
                return
            start = (page - 1) * RADAR_PAGE_SIZE
            for entry in live[start:start + RADAR_PAGE_SIZE]:
                self.send_card(chat["id"], user, entry, chat["type"]=="private", thread=thread, locale=locale)
            if page_count > 1:
                self.api.call("sendMessage", **target,
                              text=tr(locale, "radar_page_status").format(page=page, total=page_count))
        elif command == "/saved":
            if chat["type"] != "private":
                self.api.call("sendMessage", **target, text=tr(locale, "private"))
                return
            raw_page = parts[0].strip() if parts else "1"
            if not re.fullmatch(r"[1-9][0-9]{0,18}", raw_page):
                self.api.call("sendMessage", **target, text=tr(locale, "saved_page_usage"))
                return
            items = self.store.saved(user)
            if not items:
                self.api.call("sendMessage", **target, text=tr(locale, "empty_saved"))
                return
            page = int(raw_page)
            page_count = (len(items) + SAVED_PAGE_SIZE - 1) // SAVED_PAGE_SIZE
            if page > page_count:
                self.api.call("sendMessage", **target,
                              text=tr(locale, "saved_page_missing").format(total=page_count))
                return
            start = (page - 1) * SAVED_PAGE_SIZE
            lines, units = [], 0
            now = datetime.now(timezone.utc)
            current_catalog = {entry.id: entry for entry in self.catalog if not entry.demo}
            for snapshot in items[start:start + SAVED_PAGE_SIZE]:
                entry = current_catalog.get(snapshot.id, snapshot)
                label = entry.title
                if entry.deadline and not entry.live(now):
                    label += f" ({tr(locale, 'expired')})"
                line = f"• {label} — {entry.source}"
                # Fit whole entries and budget conservatively for emoji and other
                # non-BMP characters Telegram may represent as two UTF-16 units.
                line_units = len(line.encode("utf-16-le")) // 2
                if lines and units + 1 + line_units > 3900:
                    self.api.call("sendMessage", **target, text="\n".join(lines))
                    lines, units = [], 0
                units += line_units + bool(lines)
                lines.append(line)
            self.api.call("sendMessage", **target, text="\n".join(lines))
            if page_count > 1:
                self.api.call("sendMessage", **target,
                              text=tr(locale, "saved_page_status").format(page=page, total=page_count))
        elif command in ("/start", "/help"):
            if command == "/start" and chat["type"] == "private" and chat["id"] == user:
                self.api.call("sendMessage", **target, **menu(locale))
            else:
                self.api.call("sendMessage", **target, text=tr(locale, "help"))

    def callback(self, query):
        prefix, _, action = query.get("data", "").partition(":")
        user = query.get("from", {}).get("id", 0)
        message = query.get("message") or {}
        locale = self.locale(query.get("from", {}))
        if prefix == "home":
            chat = message.get("chat") or {}
            if (action not in {"qr", "profile", "video"} or not self.permit(user) or
                    chat.get("type") != "private" or chat.get("id") != user or not message.get("message_id")):
                self.api.call("answerCallbackQuery", callback_query_id=query["id"], text=tr(locale, "unavailable"))
                return
            self.api.call("answerCallbackQuery", callback_query_id=query["id"])
            self.api.call("sendMessage", chat_id=user, text=media_text(locale, "prompt_" + action),
                          reply_markup={"force_reply": True})
            return
        if prefix == "lang":
            chat = message.get("chat", {})
            if self.permit(user) and action in LANGUAGES and chat.get("type") == "private" and chat.get("id") == user:
                self.store.set_language(user, action)
                label = tr(action, "changed").format(language=LANGUAGE_NAMES[action])
                self.api.call("answerCallbackQuery", callback_query_id=query["id"], text=label)
                if message.get("message_id"):
                    self.api.call("editMessageText", chat_id=user, message_id=message["message_id"],
                                  text=label, reply_markup={"inline_keyboard":[]})
            else:
                self.api.call("answerCallbackQuery", callback_query_id=query["id"], text=tr(locale, "unavailable"))
            return
        result = None
        if prefix == "radar" and action in ACTIONS and self.permit(user) and message.get("chat") and message.get("message_id"):
            result = self.store.act(message["chat"]["id"], message["message_id"], user, action)
        self.api.call("answerCallbackQuery", callback_query_id=query["id"],
                      text=tr(locale, result[2] if result else "unavailable"))
        if result:
            item, mode, status = result
            target = {"chat_id":message["chat"]["id"], "message_id":message["message_id"]}
            try:
                if mode == "rich":
                    self.api.call("editMessageText", **target, rich_message=rich(item, status, locale))
                elif mode in ("plain", "plain_unstyled"):
                    self.api.call("editMessageText", **target, **plain(item, status, colored=mode=="plain", locale=locale))
            except ApiError as exc:
                if exc.code != 400:
                    raise
                LOG.debug("Telegram declined an edit; it may already show the current state.")

    def widget(self, query):
        user = query.get("from", {}).get("id", 0)
        chat, message = query.get("chat") or {}, query.get("message_id")
        action = query.get("data")
        locale = self.locale(query.get("from", {}))
        result = None
        if (action in ACTIONS and self.permit(user) and chat.get("type") == "private"
                and chat.get("id") == user and message and query.get("type", {}).get("type") == "data"):
            result = self.store.act(chat["id"], message, user, action)
        if result is None or result[1] != "widget":
            self.api.call("answerWidgetQuery", widget_query_id=query["id"], data=json.dumps({"label":tr(locale, "unavailable")}, ensure_ascii=False))
            return
        item, _, status = result
        data = widget_state(item, status, expanded=action=="details", locale=locale)
        self.api.call("answerWidgetQuery", widget_query_id=query["id"], data=data)
        self.api.call("editMessageWidgetData", chat_id=chat["id"], message_id=message, chat_data=data)

    def poll(self, *, once=False):
        delay = 1
        LOG.info("Telegram poller started")
        while True:
            offset = self.store.get_offset()
            try:
                updates = self.api.call("getUpdates", offset=offset,
                                        timeout=0 if once else 25,
                                        allowed_updates=["message", "callback_query", "widget_query"])
                # Check the complete response before sending anything so a
                # malformed batch can be polled again without partial replay.
                if not isinstance(updates, list) or any(
                    not isinstance(update, dict) or type(update.get("update_id")) is not int
                    or update["update_id"] < 0 for update in updates
                ):
                    raise ApiError("getUpdates", 0, detail="Telegram returned an invalid update batch.")
            except ApiError as error:
                if once or error.code in (401, 404, 409):
                    raise
                LOG.warning("%s", error)
                time.sleep(max(delay, error.retry_after))
                delay = min(delay * 2, 30)
                continue
            # A repeated or out-of-order batch must not resend completed
            # replies or move the durable checkpoint backwards.
            for update in sorted(updates, key=lambda item: item["update_id"]):
                update_id = update["update_id"]
                if update_id < offset:
                    continue
                try:
                    self.handle(update)
                except ApiError as error:
                    LOG.warning("%s; update skipped without replaying outbound messages", error)
                    if error.retry_after:
                        time.sleep(error.retry_after)
                offset = update_id + 1
                self.store.set_offset(offset)
            if once:
                return
            delay = 1


def resolve_token(*, force_prompt: bool = False, prompt_allowed: bool = True) -> str:
    """Read a token without echo or writeback; never read it from a pipe."""
    configured = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if configured and not force_prompt:
        return configured
    if not prompt_allowed or not sys.stdin.isatty() or not sys.stderr.isatty():
        raise ValueError("Set TELEGRAM_BOT_TOKEN for unattended use, or run ./run.sh in a terminal.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            value = getpass("Enter your Telegram bot token (hidden): ").strip()
    except (EOFError, GetPassWarning):
        raise ValueError("Could not read the token without echo. Use a private terminal or a runtime secret.") from None
    if not value:
        raise ValueError("No bot token was entered.")
    return value


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--catalog", type=Path, help="Use this existing catalog (default: opportunities.json).")
    p.add_argument("--db", default=os.environ.get("RADAR_DB", "radar.sqlite3"))
    p.add_argument("--language", choices=LANGUAGES, default=os.environ.get("RADAR_DEFAULT_LANGUAGE", "en"),
                   help="Default locale; with --preview it selects the preview language.")
    operation = p.add_mutually_exclusive_group()
    operation.add_argument("--preview", action="store_true", help="Emit demo API payloads; no token or network.")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--prompt-token", action="store_true", help="Prompt securely even if a token is configured.")
    mode.add_argument("--no-prompt", action="store_true", help="Require an environment token; never prompt.")
    operation.add_argument("--check", action="store_true", help="Verify bot identity and polling readiness without sending messages.")
    operation.add_argument("--once", action="store_true", help="Process one poll, then exit.")
    operation.add_argument("--validate-catalog", action="store_true",
                           help="Check the catalog locally without a token or network.")
    args = p.parse_args()
    if len(WIDGET.encode()) > 32768 or len(zlib.compress(WIDGET.encode(), level=9)) > 4096:
        p.error("Widget exceeds Telegram limits.")
    if args.language not in LANGUAGES:
        p.error("RADAR_DEFAULT_LANGUAGE must be en, hi or hinglish.")
    if args.preview:
        print(json.dumps({"rich_message":rich(DEMO,"new",args.language), "fallback":plain(DEMO,"new",locale=args.language),
                          "widget_state":json.loads(widget_state(DEMO,"new",locale=args.language))}, ensure_ascii=False, indent=2))
        return
    try:
        catalog = load_catalog(
            args.catalog if args.catalog is not None else Path("opportunities.json"),
            require_file=args.validate_catalog or args.catalog is not None,
        )
        if args.validate_catalog:
            now = datetime.now(timezone.utc)
            current = sum(entry.live(now) for entry in catalog)
            print(f"Catalog valid: {len(catalog)} entries, {current} current, "
                  f"{len(catalog) - current} expired.")
            return
        token = resolve_token(force_prompt=args.prompt_token, prompt_allowed=not args.no_prompt)
        users = {int(value) for value in os.environ.get("RADAR_ALLOWED_USERS", "").split(",") if value.strip()}
        if any(uid <= 0 for uid in users):
            raise ValueError("RADAR_ALLOWED_USERS must use positive Telegram user IDs.")
        api = Telegram(token)
    except KeyboardInterrupt:
        p.exit(130, "\nStartup cancelled.\n")
    except (ValueError, TypeError, OSError) as exc:
        p.error(str(exc))
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.check:
        try:
            account = api.call("getMe")
            username = account.get("username") if isinstance(account, dict) else None
            if not isinstance(username, str) or not re.fullmatch(r"[A-Za-z0-9_]{1,32}", username):
                p.exit(1, "Telegram preflight could not verify the bot username.\n")
            webhook = api.call("getWebhookInfo")
            webhook_url = webhook.get("url") if isinstance(webhook, dict) else None
            if not isinstance(webhook_url, str):
                p.exit(1, "Telegram preflight could not verify webhook status.\n")
        except ApiError as error:
            p.exit(1, f"{error}\n")
        if webhook_url:
            p.exit(1, "A webhook is configured. Remove it intentionally before switching to polling.\n")
        # Neither token nor webhook URL is output.
        print(f"Polling preflight OK for @{username}; catalog entries: {len(catalog)}.")
        return
    os.umask(0o077)

    def shutdown(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, shutdown)
    try:
        store = Store(args.db)
    except sqlite3.Error:
        p.exit(1, "Could not open or initialize the radar database. Check --db or RADAR_DB and its directory permissions.\n")
    with closing(store.db):
        try:
            Bot(api, store, catalog, users, args.language).poll(once=args.once)
        except KeyboardInterrupt:
            return
        except ApiError as error:
            p.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
