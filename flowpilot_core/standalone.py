"""Short-lived loopback transport for one terminal-selected project."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
from threading import Event, Lock
from time import monotonic
import webbrowser

from . import bundle
from .sessions import WorkspaceSessions
from .store import MapError

LAUNCH_SECONDS = 120
IDLE_SECONDS = 30 * 60


class CanvasServer(ThreadingHTTPServer):
    daemon_threads = False  # Join handlers before releasing the workspace.

    def __init__(self, folder):
        self.sessions = WorkspaceSessions(bundle.BASE)
        self.workspace = str(folder.absolute())
        self.store = self.sessions._workspace(self.workspace).store
        bridge = (bundle.BASE / "explorer/browser-host.js").read_text(encoding="utf-8")
        html = bundle.render_canvas("AI", bundle.COMMAND_VERSION, bridge)
        # Keep the embedded host's stricter policy unchanged.
        self.page = html.replace("default-src 'none';", "default-src 'none';connect-src 'self';", 1).encode()
        self.lock = Lock()
        self.stopping = Event()
        self.token = None
        self.key = secrets.token_hex(32)
        self.expires = monotonic() + LAUNCH_SECONDS
        super().__init__(("127.0.0.1", 0), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.host
        self.timeout = .25

    def serve(self):
        try:
            while not self.stopping.is_set() and monotonic() < self.expires:
                self.handle_request()
        finally:
            self.stopping.set()
            self.server_close()
            self.sessions.shutdown()

    def dispatch(self, path, auth, payload):
        with self.lock:
            if (self.stopping.is_set() or monotonic() >= self.expires
                    or not secrets.compare_digest(auth.encode(), ("Bearer " + self.key).encode())):
                return 403, {}
            if path == "/connect":
                if payload != {}:
                    return 400, {}
                self.store.check_root()
                # A reload starts with saved state. Do not retain run approvals or private values.
                data = self.sessions.open({"workspace": self.workspace})
                self.sessions.close(self.token)
                self.token = self.key = data["token"]
            elif not self.token:
                return 403, {}
            elif path == "/close" and payload == {}:
                self.stopping.set()
                return 200, {}
            elif path == "/action" and isinstance(payload, dict) and set(payload) == {"operation", "version", "args"}:
                data = self.sessions.action(self.token, **payload)
            else:
                return 400, {}
            if path != "/action" or payload["operation"] != "sync":
                self.expires = monotonic() + IDLE_SECONDS
            return 200, data

    def handle_error(self, request, client_address):
        # Never log headers, bodies, project data or request targets.
        pass


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *args):
        pass

    def reply(self, status, data):
        page = isinstance(data, bytes)
        body = data if page else json.dumps(data, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8" if page else "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        return self.headers.get_all("Host") == [self.server.host]

    def do_GET(self):
        if not self.valid_host() or self.path != "/":
            return self.reply(404, {})
        self.reply(200, self.server.page)

    def do_POST(self):
        forbidden = not self.valid_host() or self.headers.get_all("Origin") != [self.server.origin]
        if "Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length", [])) != 1:
            return self.reply(400, {})
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 1024 * 1024:
                return self.reply(413, {})
            # Closing a socket with an unread body can reset the response on Windows.
            # Consume only bounded frames. Untrusted origins never reach JSON parsing.
            raw = self.rfile.read(size)
            if forbidden:
                return self.reply(403, {})
            if len(raw) != size or self.headers.get_content_type() != "application/json":
                return self.reply(400, {})
            payload = json.loads(raw)
            result = self.server.dispatch(self.path, self.headers.get("Authorization", ""), payload)
        except MapError as exc:
            result = 409, {"error": str(exc)}
        except (ValueError, KeyError, TypeError, RecursionError, OSError):
            result = 400, {}
        self.reply(*result)


def launch(folder, no_browser):
    with CanvasServer(folder) as server:
        link = server.origin + "/#" + server.key
        try:
            if no_browser or not webbrowser.open(link):
                print("Private one-use link (expires in 2 minutes)", link, flush=True)
            print("TraceRibbon canvas - End session in the browser or press Ctrl+C here.", flush=True)
            server.serve()
        except KeyboardInterrupt:
            pass
