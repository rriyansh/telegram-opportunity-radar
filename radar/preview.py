"""Local, token-free HTTP demo that exercises the real bot's widget handlers."""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import secrets
from urllib.parse import urlsplit

from .bot import ACTIONS, Bot, Store, WIDGET
from .i18n import LANGUAGES, LANGUAGE_NAMES

UI = Path(__file__).with_name("preview.html").read_text(encoding="utf-8")


class PreviewTelegram:
    """In-memory boundary standing in for Telegram, with no outbound calls."""

    def __init__(self):
        self.messages = {}
        self.next_id = 1
        self.answer = {}

    def call(self, method, **fields):
        if method == "sendWidget":
            msg_id = self.next_id
            self.next_id += 1
            self.messages[msg_id] = fields
            return {"message_id": msg_id}
        if method == "answerWidgetQuery":
            self.answer = json.loads(fields["data"])
            return True
        if method == "editMessageWidgetData":
            self.messages[fields["message_id"]]["chat_data"] = fields["chat_data"]
            return True
        raise ValueError("Method outside preview surface")


class Preview:
    def __init__(self):
        self.store = Store(":memory:")
        self.api = PreviewTelegram()
        self.bot = Bot(self.api, self.store, [], {1})
        self.csrf = secrets.token_urlsafe(24)
        self.message_id = 0
        self.locale = "en"
        self.reset("en")

    def reset(self, locale):
        if locale not in LANGUAGES:
            raise ValueError("Unsupported language")
        self.locale = locale
        self.store.set_language(1, locale)
        self.store.db.execute("DELETE FROM card")
        self.api.messages.clear()
        chat = {"id":1, "type":"private"}
        self.bot.handle({"message":{"text":"/widget","chat":chat,"from":{"id":1}}})
        self.message_id = self.api.next_id - 1

    def state(self):
        return json.loads(self.api.messages[self.message_id]["chat_data"])

    def act(self, action, message_id):
        if action not in ACTIONS or message_id != self.message_id:
            raise ValueError("Invalid action or stale card. Reload the preview.")
        self.bot.handle({"widget_query":{
            "id":"local-demo", "from":{"id":1}, "chat":{"id":1,"type":"private"},
            "message_id":message_id, "type":{"type":"data"}, "data":action,
        }})
        return self.api.answer


def make_handler(preview: Preview):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def allowed_host(self):
            return self.headers.get("Host") in {f"127.0.0.1:{self.server.server_port}",
                                                f"localhost:{self.server.server_port}"}

        def send_body(self, status, body, kind="application/json; charset=utf-8"):
            result = (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(result)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                             "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'")
            self.end_headers()
            self.wfile.write(result)

        def do_GET(self):
            if not self.allowed_host():
                self.send_body(403, {"error":"Not a loopback host"})
                return
            path = urlsplit(self.path).path
            if path == "/":
                self.send_body(200, UI.replace("__PREVIEW_CONFIG__", json.dumps({
                    "csrf":preview.csrf, "locale":preview.locale, "languages":LANGUAGE_NAMES,
                })), "text/html; charset=utf-8")
            elif path == "/widget":
                config = json.dumps({"csrf":preview.csrf,"state":preview.state(),
                                     "message_id":preview.message_id}, ensure_ascii=True).replace("<", "\\u003c")
                bridge = """<script>
const demo = CONFIG;
window.TelegramWidget = {
 chatData: JSON.stringify(demo.state),
 onEvent() {},
 ready() { parent.postMessage({radar:'ready',state:demo.state.status},location.origin); },
 async request(action) {
   const res = await fetch('/api/action', {
     method:'POST', headers:{'Content-Type':'application/json','X-Radar-Preview':demo.csrf},
     body:JSON.stringify({action, message_id:demo.message_id})
   });
   const state = await res.json();
   if (!res.ok) throw Error('Preview update failed');
   this.chatData = JSON.stringify(state);
   parent.postMessage({radar:'update',action,state:state.status},location.origin);
   return {data:this.chatData};
 }
};
</script>""".replace("CONFIG", config)
                self.send_body(200, "<!doctype html><meta charset=utf-8>"
                               "<meta name=viewport content='width=device-width,initial-scale=1'>"
                               "<style>body{margin:0;color:#f4f7fc;font:15px system-ui}"
                               "main button{background:#263850;color:#f4f7fc;border:0;border-radius:8px;cursor:pointer;min-height:44px}"
                               "main button#save{background:#215848}main button#skip{background:#67394b}"
                               "</style>" + bridge + WIDGET, "text/html; charset=utf-8")
            elif path == "/health":
                self.send_body(200, {"status":"ok", "mode":"local-simulation"})
            else:
                self.send_body(404, {"error":"Not found"})

        def do_POST(self):
            if not self.allowed_host() or not secrets.compare_digest(self.headers.get("X-Radar-Preview",""), preview.csrf):
                self.send_body(403, {"error":"Not authorized"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 1024 or self.headers.get_content_type() != "application/json":
                    raise ValueError("Request must be a small JSON object")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("JSON object expected")
                if self.path == "/api/action":
                    value = preview.act(body.get("action"), body.get("message_id"))
                elif self.path == "/api/reset":
                    preview.reset(body.get("locale"))
                    value = {"ok":True}
                else:
                    self.send_body(404, {"error":"Not found"})
                    return
            except (ValueError, TypeError, UnicodeError):
                self.send_body(400, {"error":"Invalid input or stale demo card"})
                return
            self.send_body(200, value)
    return Handler


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", type=int, default=8768)
    args = p.parse_args()
    preview = Preview()
    with HTTPServer(("127.0.0.1", args.port), make_handler(preview)) as server:
        print(f"Open http://127.0.0.1:{server.server_port} (local demo only; no Telegram traffic)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            preview.store.db.close()


if __name__ == "__main__":
    main()
