"""HTTP transport and a socket-independent application for single claims."""

import os
import re
import signal
import socket
import socketserver
import sys
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

from expense.claims import check_claim
from expense.classify import categorize_claim
from expense.employees import HEADER as EMPLOYEE_HEADER, validate_employees
from expense.errors import ExpenseError
from expense.jsonout import dumps
from expense.jsonparse import JSONParseError, parse_strict
from expense.llm import make_llm
from expense.rates import HEADER as RATE_HEADER, validate_rates
from expense.readers import read_csv
from expense.web import HTML


JSON_TYPE = "application/json; charset=utf-8"
MAX_BODY = 65536
_KEY = re.compile(r"[A-Za-z0-9_-]{1,64}", re.ASCII)
_ROUTES = {"/": "GET", "/health": "GET", "/v1/categorize": "POST"}


def _response(status, obj, headers=()):
    return status, [("Content-Type", JSON_TYPE)] + list(headers), dumps(obj).encode("utf-8")


def _error(status, code, details=(), headers=()):
    return _response(status, {"error": code, "details": list(details)}, headers)


def _unexpected(exc):
    message = str(exc).replace("\r", " ").replace("\n", " ")
    print("request failed: {}: {}".format(type(exc).__name__, message), file=sys.stderr)
    return _error(400, "INVALID_JSON")


def _json_content_type(value):
    if value is None:
        return False
    parts = value.split(";")
    if parts[0].strip().lower() != "application/json":
        return False
    charset_seen = False
    for part in parts[1:]:
        name, separator, value = part.strip().partition("=")
        if (not separator or name.strip().lower() != "charset"
                or value.strip().lower() != "utf-8" or charset_seen):
            return False
        charset_seen = True
    return True


@dataclass
class Entry:
    body_bytes: bytes
    event: threading.Event = field(default_factory=threading.Event)
    status: Optional[int] = None
    body: Optional[bytes] = None


class IdempotencyStore:
    def __init__(self):
        self._entries = {}
        self._lock = threading.Lock()

    def reserve(self, key, body):
        """Return (entry, is_processor), without holding a lock during work."""
        with self._lock:
            if key in self._entries:
                return self._entries[key], False
            entry = Entry(body)
            self._entries[key] = entry
            return entry, True


class App:
    def __init__(self, employees, rates, llm):
        self.employees = employees
        self.rates = rates
        self.llm = llm
        self.idempotency = IdempotencyStore()

    def handle(self, method, path, headers, read_body):
        """Return (status, headers, bytes), using read_body(n) instead of a socket.

        Only the injected reader and LLM, and this app's idempotency store,
        have side effects; routing and response creation need no HTTP server.
        """
        try:
            return self._handle(method, path, headers, read_body)
        except Exception as exc:
            return _unexpected(exc)

    def _handle(self, method, path, headers, read_body):
        route = path.split("?", 1)[0]
        allowed = _ROUTES.get(route)
        if allowed is None:
            return _error(404, "NOT_FOUND")
        if method != allowed:
            return _error(405, "METHOD_NOT_ALLOWED", headers=[("Allow", allowed)])
        if method == "GET":
            if route == "/":
                return 200, [("Content-Type", "text/html; charset=utf-8")], HTML.encode("utf-8")
            return _response(200, {"status": "ok"})

        headers = {name.lower(): value for name, value in headers.items()}
        try:
            length = max(0, int(headers.get("content-length", "0")))
        except (TypeError, ValueError):
            length = 0
        if length > MAX_BODY:
            # Drain in bounded chunks before closing, even for rejected media.
            try:
                remaining = length
                while remaining:
                    chunk = read_body(min(remaining, MAX_BODY))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            except OSError:
                pass
            return _error(413, "PAYLOAD_TOO_LARGE", headers=[("Connection", "close")])
        if not _json_content_type(headers.get("content-type")):
            return _error(415, "UNSUPPORTED_MEDIA_TYPE")
        key = headers.get("idempotency-key")
        if key is not None and _KEY.fullmatch(key) is None:
            return _error(400, "INVALID_IDEMPOTENCY_KEY")

        chunks = []
        remaining = length
        try:
            while remaining:
                chunk = read_body(remaining)
                if not chunk:
                    return _error(400, "INVALID_JSON")
                chunks.append(chunk)
                remaining -= len(chunk)
        except OSError:
            return _error(400, "INVALID_JSON")
        body = b"".join(chunks)

        if key is None:
            return self._process_body(body)
        entry, processor = self.idempotency.reserve(key, body)
        if not processor:
            if body != entry.body_bytes:
                return _error(409, "IDEMPOTENCY_CONFLICT",
                              headers=[("Idempotent-Replayed", "false")])
            entry.event.wait()
            return entry.status, [("Content-Type", JSON_TYPE),
                                  ("Idempotent-Replayed", "true")], entry.body

        # Publish even unexpected processing failures, so waiters always finish.
        try:
            status, response_headers, response_body = self._process_body(body)
        except Exception as exc:
            status, response_headers, response_body = _unexpected(exc)
        entry.status, entry.body = status, response_body
        entry.event.set()
        return status, response_headers + [("Idempotent-Replayed", "false")], response_body

    def _process_body(self, body):
        try:
            obj = parse_strict(body)
        except JSONParseError:
            return _error(400, "INVALID_JSON")
        if not isinstance(obj, dict):
            return _error(400, "NOT_AN_OBJECT")
        claim, errors = check_claim(obj, self.employees, self.rates)
        if errors:
            return _error(422, "VALIDATION_FAILED", errors)
        return _response(200, categorize_claim(claim, self.llm))


class RequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def __getattr__(self, name):
        if name.startswith("do_"):
            return self._dispatch
        raise AttributeError(name)

    def send_error(self, code, message=None, explain=None):
        status, headers, body = _error(400 if code >= 500 else code, "BAD_REQUEST",
                                       headers=[("Connection", "close")])
        self.close_connection = True
        # Malformed request lines may leave the HTTP/0.9 default in place,
        # which otherwise suppresses the status line and all headers.
        if self.request_version == "HTTP/0.9":
            self.request_version = self.protocol_version
        try:
            self.send_response(status)
            for name, value in headers:
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _dispatch(self):
        self.connection.settimeout(10)
        parts = self.requestline.split(" ")
        path = parts[1] if len(parts) > 1 else self.path
        status, headers, body = self.server.app.handle(
            self.command, path, self.headers, self.rfile.read)
        try:
            self.send_response(status)
            for name, value in headers:
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


class ExpenseHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128

    def server_bind(self):
        host, port = self.server_address[:2]
        addresses = ["127.0.0.1", "::1"]
        if host not in ("0.0.0.0", "::", "127.0.0.1", "localhost", "::1"):
            addresses.append(host)
        # SO_REUSEADDR is needed for restarts, but BSD may also allow binding
        # a specific address while a wildcard listener already owns the port.
        for address in addresses:
            try:
                connection = socket.create_connection((address, port), timeout=0.5)
            except OSError:
                continue
            connection.close()
            raise ExpenseError("PORT_UNAVAILABLE", 1,
                               "listener already using {}:{}".format(address, port))
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host
        self.server_port = port


def _terminate(signum, frame):
    raise KeyboardInterrupt


def run_serve(options):
    employees = validate_employees(read_csv(options["employees"], EMPLOYEE_HEADER))
    rates = validate_rates(read_csv(options["rates"], RATE_HEADER))
    llm = make_llm(os.environ)
    app = App(employees, rates, llm)
    host, port = options.get("host", "127.0.0.1"), options["port"]
    try:
        server = ExpenseHTTPServer((host, port), RequestHandler)
    except OSError as exc:
        raise ExpenseError("PORT_UNAVAILABLE", 1, "cannot bind {}:{}: {}".format(host, port, exc)) from exc
    server.app = app
    previous_sigterm = None
    try:
        if threading.current_thread() is threading.main_thread():
            previous_sigterm = signal.signal(signal.SIGTERM, _terminate)
        print("listening on http://{}:{}".format(host, port), file=sys.stderr, flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if previous_sigterm is not None:
            signal.signal(signal.SIGTERM, previous_sigterm)
    return 0
