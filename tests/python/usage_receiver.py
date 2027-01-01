"""Somewhere to send usage data to, on this computer: keeps what comes the way the real one does, and can be made to misbehave."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Receiver:
    def __init__(self, status=200, slow=0.0, say=None):
        self.bodies, self.forgotten, self.rows, self.dropped = [], [], {}, {}
        self.status, self.slow, self.say, self.refuse, self.lose = status, slow, say or {}, (), lambda n: False
        self.asked, self.requests, self._lock = threading.Event(), 0, threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"])).decode("utf-8")
                with outer._lock:
                    outer.requests += 1
                    n = outer.requests
                outer.asked.set()
                time.sleep(outer.slow)
                said = outer.take(self.path, body) if outer.status == 200 else {}
                if outer.lose(n):  # It arrived, and the answer does not.
                    self.connection.close()
                    return
                answer = said if isinstance(said, bytes) else json.dumps(said).encode()
                try:
                    self.send_response(outer.status)
                    self.send_header("Content-Length", str(len(answer)))
                    self.end_headers()
                    self.wfile.write(answer)
                except OSError:
                    pass

            def log_message(self, *_):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        self.http.handle_error = lambda *_: None
        self.address = f"http://127.0.0.1:{self.http.server_port}/usage"
        self.destination = {"url": self.address, "notice": 1, "name": "Test"}
        threading.Thread(target=self.http.serve_forever, args=(0.02,), daemon=True).start()

    def take(self, path, body):
        told = json.loads(body)
        with self._lock:
            if path.endswith("/forget"):
                self.forgotten.append(told["install"])
                self.rows = {key: row for key, row in self.rows.items() if key[0] != told["install"]}
                return {}
            self.bodies.append(body)
            refused = [r["id"] for r in told["records"] if r["kind"] in self.refuse]
            received = [r["id"] for r in told["records"] if r["id"] not in refused]
            for record in told["records"]:
                if record["id"] in received:
                    self.rows.setdefault((told["install"], record["id"]), record)
            self.dropped[told["install"]] = told["dropped"]
        return {"received": received, "refused": refused, **self.say}

    @property
    def text(self):
        return "\n".join(self.bodies)

    @property
    def records(self):
        return list(self.rows.values())

    def close(self):
        self.http.shutdown()
        self.http.server_close()
