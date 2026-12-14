"""Long-polling Telegram Bot API client and workflow. Python 3.11+, stdlib only."""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from html import escape
from http.client import HTTPException
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import zlib

LOG = logging.getLogger("radar")
ACTIONS = {"details", "save", "skip"}
LABELS = {"new": "Ready to review", "reviewed": "Details viewed", "saved": "Saved", "skipped": "Skipped"}
TOKEN = re.compile(r"\d+:[\w-]+", re.ASCII)
WIDGET = Path(__file__).with_name("widget.html").read_text(encoding="utf-8")


class ApiError(Exception):
    def __init__(self, method: str, code: int, retry_after: int = 0):
        super().__init__(f"{method} failed (code {code})")
        self.code, self.retry_after = code, retry_after


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Telegram:
    def __init__(self, token: str, *, base_url: str = "https://api.telegram.org"):
        if not TOKEN.fullmatch(token):
            raise ValueError("Set TELEGRAM_BOT_TOKEN to your BotFather token.")
        self.endpoint = base_url.rstrip("/") + "/bot" + token + "/"
        self.opener = build_opener(NoRedirect())

    def call(self, method: str, **params):
        request = Request(
            self.endpoint + method, json.dumps(params, ensure_ascii=False).encode(),
            {"Content-Type": "application/json"}, method="POST",
        )
        try:
            with self.opener.open(request, timeout=35) as response:
                result = json.load(response)
        except HTTPError as exc:
            with exc:
                try:
                    error = json.load(exc)
                except (ValueError, OSError, HTTPException):
                    error = {}
            retry = error.get("parameters", {}).get("retry_after", 0)
            raise ApiError(method, exc.code, int(retry)) from None
        except (OSError, URLError, HTTPException, ValueError):
            # Network errors may include the token-bearing request URL.
            raise ApiError(method, 0) from None
        if not result.get("ok"):
            raise ApiError(method, int(result.get("error_code", 0)),
                           int(result.get("parameters", {}).get("retry_after", 0)))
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


def load_catalog(path: Path) -> list[Opportunity]:
    if not path.exists():
        return []
    catalog = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(catalog, list) or len(catalog) > 250:
        raise ValueError("Catalog must be an array of up to 250 entries.")
    seen = set()
    rows = []
    for entry in catalog:
        if not isinstance(entry, dict) or set(entry) - {"id", "title", "organizer", "summary", "source", "deadline"}:
            raise ValueError("Unknown catalog fields.")
        item = Opportunity(**entry)
        for value, limit in [(item.title, 100), (item.organizer, 80), (item.summary, 400), (item.source, 1024)]:
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise ValueError("Catalog text is empty or too long.")
        if not re.fullmatch(r"[a-z0-9-]{1,32}", item.id) or item.id in seen:
            raise ValueError("Catalog IDs must be unique lowercase slugs.")
        url = urlsplit(item.source)
        if (url.scheme != "https" or not url.hostname or url.username or url.password or
                any(c.isspace() or ord(c) < 32 or c == "\\" for c in item.source)):
            raise ValueError("Use an official HTTPS page without credentials.")
        if item.deadline and datetime.fromisoformat(item.deadline).utcoffset() is None:
            raise ValueError("Deadline needs an explicit time zone.")
        rows.append(item)
        seen.add(item.id)
    return rows


DEMO = Opportunity("demo", "Sample internship card", "Opportunity Radar",
                   "Demonstration only. This is not a live internship or an application link.", demo=True)


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS card (
                chat INTEGER, message INTEGER, owner INTEGER NOT NULL,
                opportunity TEXT NOT NULL, mode TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new',
                PRIMARY KEY (chat, message)
            );
            CREATE TABLE IF NOT EXISTS cursor (id INTEGER PRIMARY KEY CHECK (id=1), offset INTEGER);
        """)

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
            self.db.execute("UPDATE card SET status=? WHERE chat=? AND message=?",
                            (next_status, chat, message))
        return Opportunity(**json.loads(row["opportunity"])), row["mode"], next_status

    def saved(self, owner: int) -> list[Opportunity]:
        rows = self.db.execute("SELECT opportunity FROM card WHERE owner=? AND status='saved' "
                               "ORDER BY rowid DESC", (owner,))
        items = {}
        for row in rows:
            entry = Opportunity(**json.loads(row[0]))
            if not entry.demo:
                items.setdefault(entry.id, entry)
        return list(items.values())

    def get_offset(self):
        row = self.db.execute("SELECT offset FROM cursor WHERE id=1").fetchone()
        return row[0] if row else 0

    def set_offset(self, offset):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO cursor VALUES (1,?)", (offset,))


def flow(status: str) -> str:
    step = {"new": "Review", "reviewed": "Decide", "saved": "Follow up", "skipped": "Decide"}[status]
    return " → ".join(f"[{name}]" if name == step else name for name in ("Review", "Decide", "Follow up"))


def details(item: Opportunity) -> str:
    if item.demo:
        return item.summary
    due = item.deadline or "Deadline not independently verified"
    if item.deadline and not item.live(datetime.now(timezone.utc)):
        due += " (expired)"
    return f"{item.summary}\nDeadline: {due}"


def buttons(item: Opportunity):
    row = [
        {"text":"Details", "callback_data":"radar:details", "style":"primary"},
        {"text":"Save", "callback_data":"radar:save", "style":"success"},
        {"text":"Skip", "callback_data":"radar:skip", "style":"danger"},
    ]
    if item.source:
        row.append({"text":"Official source", "url":item.source, "style":"primary"})
    return row


def rich(item: Opportunity, status: str) -> dict:
    return {"blocks":[
        {"type":"heading", "text":item.title, "size":2}, {"type":"paragraph", "text":item.organizer},
        {"type":"paragraph", "text":flow(status)}, {"type":"paragraph", "text":LABELS[status]},
        {"type":"paragraph", "text":details(item)},
        {"type":"buttons", "buttons":buttons(item)[:3]},
        *([{"type":"buttons", "buttons":buttons(item)[3:]}] if item.source else []),
    ]}


def plain(item: Opportunity, status: str, *, colored: bool = True) -> dict:
    row = buttons(item)
    if not colored:
        row = [{k:v for k,v in item.items() if k != "style"} for item in row]
    return {"text": f"<b>{escape(item.title)}</b>\n{escape(item.organizer)}\n\n"
                    f"<code>{escape(flow(status))}</code>\n{escape(LABELS[status])}\n\n{escape(details(item))}",
            "parse_mode":"HTML", "reply_markup":{"inline_keyboard":[row[:3], *([row[3:]] if len(row) > 3 else [])]}}


def widget_state(item: Opportunity, status: str, *, expanded: bool = False) -> str:
    label = LABELS[status] + (": " + details(item)[:185] if expanded else ".")
    data = json.dumps({"status":status, "label":label}, ensure_ascii=False, separators=(",",":"))
    if len(data.encode()) > 1024:
        return json.dumps({"status":status, "label":LABELS[status]})
    return data


class Bot:
    def __init__(self, api, store: Store, catalog: list[Opportunity], allowed_users: set[int] | None = None):
        self.api, self.store, self.catalog = api, store, catalog
        self.allowed_users = allowed_users or set()

    def permit(self, user: int) -> bool:
        return user > 0 and (not self.allowed_users or user in self.allowed_users)

    def send_card(self, chat, owner, item, private, widget=False, thread=None):
        target = {"chat_id":chat, **({"message_thread_id":thread} if thread else {})}
        response = None
        if widget and private:
            try:
                response = self.api.call("sendWidget", **target, html=WIDGET, allow_queries=True,
                                         chat_data=widget_state(item, "new"),
                                         caption=item.title + (f"\n{item.source}" if item.source else ""))
                mode = "widget"
            except ApiError as exc:
                if exc.code not in (400, 404, 501):
                    raise
        if response is None:
            try:
                response = self.api.call("sendRichMessage", **target, rich_message=rich(item, "new"))
                mode = "rich"
            except ApiError as exc:
                if exc.code not in (400, 404, 501):
                    raise
                try:
                    response = self.api.call("sendMessage", **target, **plain(item, "new"))
                    mode = "plain"
                except ApiError as secondary:
                    if secondary.code != 400:
                        raise
                    response = self.api.call("sendMessage", **target, **plain(item, "new", colored=False))
                    mode = "plain_unstyled"
        self.store.add(chat, response["message_id"], owner, item, mode)

    def handle(self, update):
        if query := update.get("callback_query"):
            self.callback(query)
            return
        if query := update.get("widget_query"):
            self.widget(query)
            return
        if not (message := update.get("message", {})).get("text", "").startswith("/"):
            return
        chat, user = message["chat"], message.get("from", {}).get("id", 0)
        if not self.permit(user):
            return
        command = message["text"].split(maxsplit=1)[0]
        command = command.split("@", 1)[0]
        thread = message.get("message_thread_id") if message.get("is_topic_message") else None
        target = {"chat_id":chat["id"], **({"message_thread_id":thread} if thread else {})}
        if command in ("/demo", "/widget"):
            self.send_card(chat["id"], user, DEMO, chat["type"]=="private",
                           widget=command=="/widget", thread=thread)
        elif command == "/radar":
            now = datetime.now(timezone.utc)
            live = [entry for entry in self.catalog if entry.live(now)]
            if live:
                for entry in live[:3]:
                    self.send_card(chat["id"], user, entry, chat["type"]=="private", thread=thread)
            else:
                self.api.call("sendMessage", **target, text="No current listings in the curated catalog. Use /demo to try the workflow.")
        elif command == "/saved":
            if chat["type"] != "private":
                self.api.call("sendMessage", **target, text="Open the bot privately to view saved opportunities.")
                return
            items = self.store.saved(user)[:10]
            self.api.call("sendMessage", **target, text="\n".join(
                f"• {entry.title} — {entry.source}" for entry in items)[:3900] or "No saved opportunities yet.")
        elif command in ("/start", "/help"):
            self.api.call("sendMessage", **target, text="Opportunity Radar\n/radar – current catalog\n/demo – colorful message card\n/widget – interactive private-chat flowchart\n/saved – your saved opportunities")

    def callback(self, query):
        prefix, _, action = query.get("data", "").partition(":")
        user = query.get("from", {}).get("id", 0)
        message = query.get("message") or {}
        result = None
        if prefix == "radar" and action in ACTIONS and self.permit(user) and message.get("chat") and message.get("message_id"):
            result = self.store.act(message["chat"]["id"], message["message_id"], user, action)
        self.api.call("answerCallbackQuery", callback_query_id=query["id"],
                      text=LABELS[result[2]] if result else "This card belongs to another user or has expired.")
        if result:
            item, mode, status = result
            target = {"chat_id":message["chat"]["id"], "message_id":message["message_id"]}
            try:
                if mode == "rich":
                    self.api.call("editMessageText", **target, rich_message=rich(item, status))
                elif mode in ("plain", "plain_unstyled"):
                    self.api.call("editMessageText", **target, **plain(item, status, colored=mode=="plain"))
            except ApiError as exc:
                if exc.code != 400:
                    raise
                LOG.debug("Telegram declined an edit; it may already show the current state.")

    def widget(self, query):
        user = query.get("from", {}).get("id", 0)
        chat, message = query.get("chat") or {}, query.get("message_id")
        action = query.get("data")
        result = None
        if (action in ACTIONS and self.permit(user) and chat.get("type") == "private"
                and chat.get("id") == user and message and query.get("type", {}).get("type") == "data"):
            result = self.store.act(chat["id"], message, user, action)
        if result is None or result[1] != "widget":
            self.api.call("answerWidgetQuery", widget_query_id=query["id"], data='{"label":"This card is not available."}')
            return
        item, _, status = result
        data = widget_state(item, status, expanded=action=="details")
        self.api.call("answerWidgetQuery", widget_query_id=query["id"], data=data)
        self.api.call("editMessageWidgetData", chat_id=chat["id"], message_id=message, chat_data=data)

    def poll(self, *, once=False):
        delay = 1
        while True:
            try:
                updates = self.api.call("getUpdates", offset=self.store.get_offset(),
                                        timeout=0 if once else 25,
                                        allowed_updates=["message", "callback_query", "widget_query"])
            except ApiError as error:
                if once or error.code in (401, 404, 409):
                    raise
                LOG.warning("%s", error)
                time.sleep(max(delay, error.retry_after))
                delay = min(delay * 2, 30)
                continue
            for update in updates:
                try:
                    self.handle(update)
                except ApiError as error:
                    LOG.warning("%s; update skipped without replaying outbound messages", error)
                    if error.retry_after:
                        time.sleep(error.retry_after)
                self.store.set_offset(update["update_id"] + 1)
            if once:
                return
            delay = 1


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--catalog", type=Path, default=Path("opportunities.json"))
    p.add_argument("--db", default=os.environ.get("RADAR_DB", "radar.sqlite3"))
    p.add_argument("--preview", action="store_true", help="Emit demo API payloads; no token or network.")
    p.add_argument("--once", action="store_true", help="Process one poll, then exit.")
    args = p.parse_args()
    if len(WIDGET.encode()) > 32768 or len(zlib.compress(WIDGET.encode(), level=9)) > 4096:
        p.error("Widget exceeds Telegram limits.")
    if args.preview:
        print(json.dumps({"rich_message":rich(DEMO,"new"), "fallback":plain(DEMO,"new"),
                          "widget_state":json.loads(widget_state(DEMO,"new"))}, ensure_ascii=False, indent=2))
        return
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    try:
        catalog = load_catalog(args.catalog)
        users = {int(value) for value in os.environ.get("RADAR_ALLOWED_USERS", "").split(",") if value.strip()}
        if any(uid <= 0 for uid in users):
            raise ValueError("RADAR_ALLOWED_USERS must use positive Telegram user IDs.")
        api = Telegram(token)
    except (ValueError, TypeError, OSError) as exc:
        p.error(str(exc))
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    store = Store(args.db)
    with closing(store.db):
        try:
            Bot(api, store, catalog, users).poll(once=args.once)
        except KeyboardInterrupt:
            return
        except ApiError as error:
            p.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
