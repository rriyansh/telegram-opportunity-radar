import json
import threading
import unittest
from http.server import HTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from radar.preview import Preview, make_handler


class PreviewTests(unittest.TestCase):
    def test_local_http_workflow_and_host_protection(self):
        # SQLite belongs to this same serving thread.
        ready = threading.Event()
        context = {}

        def serve():
            context["preview"] = preview = Preview()
            with HTTPServer(("127.0.0.1", 0), make_handler(preview)) as server:
                context["server"] = server
                ready.set()
                try:
                    server.serve_forever()
                finally:
                    preview.store.db.close()

        worker = threading.Thread(target=serve, daemon=True)
        worker.start()
        self.assertTrue(ready.wait(5))
        server = context["server"]
        self.addCleanup(worker.join, 5)
        self.addCleanup(server.shutdown)
        ctx = context["preview"]
        base = f"http://127.0.0.1:{server.server_port}"

        def post(path, body, token=None):
            request = Request(base+path, json.dumps(body).encode(),
                              {"Content-Type":"application/json","X-Radar-Preview":token or ""})
            with urlopen(request,timeout=5) as res:
                return json.load(res)

        with urlopen(base+"/health",timeout=5) as res:
            self.assertEqual(json.load(res)["mode"],"local-simulation")
        with urlopen(base+"/",timeout=5) as res:
            self.assertIn(b"Workflow Lab",res.read())
        with urlopen(base+"/widget",timeout=5) as res:
            self.assertIn(b"TelegramWidget",res.read())
        with self.assertRaises(HTTPError) as error:
            post("/api/action",{"action":"save","message_id":1})
        self.assertEqual(error.exception.code,403)
        state=post("/api/action",{"action":"save","message_id":1},ctx.csrf)
        self.assertEqual(state["status"],"saved")
        post("/api/reset",{"locale":"hi"},ctx.csrf)
        with self.assertRaises(HTTPError) as error:
            post("/api/action",{"action":"skip","message_id":1},ctx.csrf)
        self.assertEqual(error.exception.code,400)
        state=post("/api/action",{"action":"details","message_id":2},ctx.csrf)
        self.assertEqual(state["status"],"reviewed")
        self.assertEqual(state["labels"]["save"],"सेव करें")
        with self.assertRaises(HTTPError) as error:
            urlopen(Request(base+"/health",headers={"Host":"example.com"}),timeout=5)
        self.assertEqual(error.exception.code,403)
