"""HTTP transport and a socket-independent application for single claims."""

import hmac
import math
import os
import re
import signal
import socket
import socketserver
import threading
import time
import uuid
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Deque, Dict, List, Optional, Tuple

from expense.cache import ResultCache, cache_key
from expense.claims import check_claim
from expense.classify import categorize_claim
from expense.employees import HEADER as EMPLOYEE_HEADER, validate_employees
from expense.errors import ExpenseError
from expense.jsonout import dumps
from expense.jsonparse import JSONParseError, parse_strict
from expense.llm import make_llm
from expense.logging_utils import get_logger
from expense.rates import HEADER as RATE_HEADER, validate_rates
from expense.readers import read_csv
from expense.web import HTML

_LOGGER = get_logger("expense.server")
_REQUEST_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,64}", re.ASCII)


JSON_TYPE = "application/json; charset=utf-8"
MAX_BODY = 65536
_KEY = re.compile(r"[A-Za-z0-9_-]{1,64}", re.ASCII)
_ROUTES = {"/": "GET", "/health": "GET", "/v1/categorize": "POST"}
_DEFAULT_IDEMPOTENCY_MAX_ENTRIES = 10000
_DEFAULT_IDEMPOTENCY_TTL_SECONDS = 3600.0
_DEFAULT_RATE_LIMIT = 300
_DEFAULT_RATE_WINDOW_SECONDS = 60.0
_DEFAULT_MAX_CONCURRENCY = 32
_SECURITY_HEADERS_JSON: Tuple[Tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    ("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'"),
)
_SECURITY_HEADERS_HTML: Tuple[Tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    (
        "Content-Security-Policy",
        "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    ),
)


def _response(status, obj, headers=()):
    return (
        status,
        [("Content-Type", JSON_TYPE), *_SECURITY_HEADERS_JSON, *list(headers)],
        dumps(obj).encode("utf-8"),
    )


def _error(status, code, details=(), headers=()):
    return _response(status, {"error": code, "details": list(details)}, headers)


def _unexpected(exc, request_id: Optional[str] = None):
    message = str(exc).replace("\r", " ").replace("\n", " ")
    _LOGGER.error(
        "request failed: %s: %s",
        type(exc).__name__,
        message,
        extra={
            "event": "request_failed",
            "request_id": request_id,
            "error_type": type(exc).__name__,
        },
    )
    return _error(500, "INTERNAL_ERROR")


def _extract_request_id(headers) -> str:
    if hasattr(headers, "items"):
        for name, value in headers.items():
            if name.lower() == "x-request-id" and isinstance(value, str):
                candidate = value.strip()
                if _REQUEST_ID_RE.fullmatch(candidate):
                    return candidate
    return uuid.uuid4().hex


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


def _parse_positive_int_env(name: str, default: int, allow_zero: bool = False) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        return default
    if value < 0 or (value == 0 and not allow_zero):
        return default
    return value


def _parse_positive_float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        return default
    return value if value > 0 else default


@dataclass
class Entry:
    body_bytes: bytes
    created_at: float = 0.0
    event: threading.Event = field(default_factory=threading.Event)
    status: Optional[int] = None
    body: Optional[bytes] = None


class IdempotencyStore:
    def __init__(
        self,
        max_entries: int = _DEFAULT_IDEMPOTENCY_MAX_ENTRIES,
        ttl_seconds: float = _DEFAULT_IDEMPOTENCY_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._max_entries = max(1, int(max_entries))
        self._ttl_seconds = float(ttl_seconds)
        self._clock = clock
        self._entries: "OrderedDict[str, Entry]" = OrderedDict()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def _purge_expired_locked(self, now: float) -> None:
        expired = [
            key
            for key, entry in self._entries.items()
            if entry.event.is_set() and (now - entry.created_at) >= self._ttl_seconds
        ]
        for key in expired:
            del self._entries[key]

    def _evict_if_needed_locked(self) -> None:
        if len(self._entries) < self._max_entries:
            return
        for key in list(self._entries.keys()):
            if len(self._entries) < self._max_entries:
                break
            if self._entries[key].event.is_set():
                del self._entries[key]

    def reserve(self, key: str, body: bytes) -> Tuple[Entry, bool]:
        """Return (entry, is_processor), without holding a lock during work."""
        now = self._clock()
        with self._lock:
            self._purge_expired_locked(now)
            existing = self._entries.get(key)
            if existing is not None:
                self._entries.move_to_end(key)
                return existing, False
            self._evict_if_needed_locked()
            entry = Entry(body_bytes=body, created_at=now)
            self._entries[key] = entry
            return entry, True

    def release(self, key: str, entry: Entry) -> None:
        """Remove an uncacheable entry (e.g. 5xx failure) so clients may retry."""
        with self._lock:
            if self._entries.get(key) is entry:
                del self._entries[key]


class RateLimiter:
    """In-memory sliding-window rate limiter bounded by max tracked clients."""

    def __init__(
        self,
        limit: Optional[int],
        window_seconds: float = _DEFAULT_RATE_WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        max_clients: int = 10000,
    ):
        self._limit = limit if (limit is not None and limit > 0) else None
        self._window = float(window_seconds)
        self._clock = clock
        self._max_clients = max(1, max_clients)
        self._hits: "OrderedDict[str, Deque[float]]" = OrderedDict()
        self._lock = threading.Lock()

    def allow(self, client_key: str) -> Tuple[bool, int]:
        if self._limit is None:
            return True, 0
        now = self._clock()
        cutoff = now - self._window
        with self._lock:
            bucket = self._hits.get(client_key)
            if bucket is None:
                while len(self._hits) >= self._max_clients:
                    self._hits.popitem(last=False)
                bucket = deque()
                self._hits[client_key] = bucket
            else:
                self._hits.move_to_end(client_key)
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self._limit:
                retry_after = max(1, math.ceil(self._window - (now - bucket[0])))
                return False, retry_after
            bucket.append(now)
            return True, 0


class App:
    def __init__(
        self,
        employees,
        rates,
        llm,
        *,
        api_token: Optional[str] = None,
        rate_limit: Optional[int] = _DEFAULT_RATE_LIMIT,
        rate_window_seconds: float = _DEFAULT_RATE_WINDOW_SECONDS,
        max_concurrency: Optional[int] = _DEFAULT_MAX_CONCURRENCY,
        idempotency_max_entries: int = _DEFAULT_IDEMPOTENCY_MAX_ENTRIES,
        idempotency_ttl_seconds: float = _DEFAULT_IDEMPOTENCY_TTL_SECONDS,
        cache: Optional[ResultCache] = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.employees = employees
        self.rates = rates
        self.llm = llm
        self.cache = cache
        self._api_token = api_token or None
        self._rate_limiter = RateLimiter(rate_limit, rate_window_seconds, clock=clock)
        self._semaphore = (
            threading.BoundedSemaphore(max_concurrency)
            if max_concurrency is not None and max_concurrency > 0
            else None
        )
        self.idempotency = IdempotencyStore(
            max_entries=idempotency_max_entries,
            ttl_seconds=idempotency_ttl_seconds,
            clock=clock,
        )

    def _authorized(self, headers: Dict[str, str]) -> bool:
        if not self._api_token:
            return True
        auth = headers.get("authorization", "")
        scheme, _, token = auth.partition(" ")
        if scheme.lower() == "bearer" and token and hmac.compare_digest(token, self._api_token):
            return True
        api_key = headers.get("x-api-key", "")
        if api_key and hmac.compare_digest(api_key, self._api_token):
            return True
        return False

    def handle(self, method, path, headers, read_body, client_ip="local"):
        """Return (status, headers, bytes), using read_body(n) instead of a socket.

        Only the injected reader and LLM, and this app's idempotency store,
        have side effects; routing and response creation need no HTTP server.
        """
        started = time.perf_counter()
        request_id = _extract_request_id(headers)
        route = path.split("?", 1)[0] if isinstance(path, str) else ""
        try:
            status, resp_headers, resp_body = self._handle(method, path, headers, read_body, client_ip)
        except Exception as exc:
            status, resp_headers, resp_body = _unexpected(exc, request_id=request_id)
        latency_ms = round((time.perf_counter() - started) * 1000.0, 3)
        _LOGGER.info(
            "%s %s -> %s",
            method,
            route,
            status,
            extra={
                "event": "http_request",
                "request_id": request_id,
                "method": method,
                "path": route,
                "status": status,
                "latency_ms": latency_ms,
                "client_ip": client_ip,
            },
        )
        return status, list(resp_headers) + [("X-Request-ID", request_id)], resp_body

    def _handle(self, method, path, headers, read_body, client_ip="local"):
        route = path.split("?", 1)[0]
        allowed = _ROUTES.get(route)
        if allowed is None:
            return _error(404, "NOT_FOUND")
        if method != allowed:
            return _error(405, "METHOD_NOT_ALLOWED", headers=[("Allow", allowed)])
        if method == "GET":
            if route == "/":
                return (
                    200,
                    [("Content-Type", "text/html; charset=utf-8"), *_SECURITY_HEADERS_HTML],
                    HTML.encode("utf-8"),
                )
            return _response(200, {"status": "ok"})

        lower_headers = {name.lower(): value for name, value in headers.items()}
        if not self._authorized(lower_headers):
            return _error(401, "UNAUTHORIZED", headers=[("WWW-Authenticate", "Bearer")])
        allowed_rate, retry_after = self._rate_limiter.allow(client_ip)
        if not allowed_rate:
            return _error(429, "RATE_LIMIT_EXCEEDED", headers=[("Retry-After", str(retry_after))])

        try:
            length = max(0, int(lower_headers.get("content-length", "0")))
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
        if not _json_content_type(lower_headers.get("content-type")):
            return _error(415, "UNSUPPORTED_MEDIA_TYPE")
        key = lower_headers.get("idempotency-key")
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
            status = entry.status if entry.status is not None else 500
            payload = entry.body if entry.body is not None else dumps(
                {"error": "INTERNAL_ERROR", "details": []}).encode("utf-8")
            replay_headers: List[Tuple[str, str]] = [
                ("Content-Type", JSON_TYPE),
                *_SECURITY_HEADERS_JSON,
            ]
            if status < 500:
                replay_headers.append(("Idempotent-Replayed", "true"))
            return status, replay_headers, payload

        # Publish failures to waiters so they never block, but do not cache 5xx.
        try:
            status, response_headers, response_body = self._process_body(body)
        except Exception as exc:
            status, response_headers, response_body = _unexpected(exc)
        entry.status, entry.body = status, response_body
        if status >= 500:
            self.idempotency.release(key, entry)
            entry.event.set()
            return status, response_headers, response_body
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
        if self.cache is not None and self.cache.directory is not None:
            key = cache_key(self.llm.model_name, claim)
            cached = self.cache.get(key, claim.claim_id, claim.description)
            if cached is not None:
                return _response(200, cached)
        if self._semaphore is not None and not self._semaphore.acquire(blocking=False):
            return _error(503, "SERVER_BUSY", headers=[("Retry-After", "1")])
        try:
            row = categorize_claim(claim, self.llm)
        finally:
            if self._semaphore is not None:
                self._semaphore.release()
        if self.cache is not None and self.cache.directory is not None:
            self.cache.put(cache_key(self.llm.model_name, claim), row)
        return _response(200, row)


class RequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, format, *args):
        # Structured request logs are emitted by App.handle via logging_utils.
        return

    def __getattr__(self, name):
        if name.startswith("do_"):
            return self._dispatch
        raise AttributeError(name)

    def send_error(self, code, message=None, explain=None):
        error_code = "INTERNAL_ERROR" if code >= 500 else "BAD_REQUEST"
        status, headers, body = _error(code, error_code, headers=[("Connection", "close")])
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
        client_ip = self.client_address[0] if self.client_address else "local"
        status, headers, body = self.server.app.handle(
            self.command, path, self.headers, self.rfile.read, client_ip=client_ip)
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
    rate_limit = _parse_positive_int_env("EXPENSE_RATE_LIMIT", _DEFAULT_RATE_LIMIT, allow_zero=True)
    cache_dir = options.get("cache-dir") or os.environ.get("EXPENSE_CACHE_DIR") or None
    cache = ResultCache(cache_dir) if cache_dir else None
    app = App(
        employees,
        rates,
        llm,
        api_token=os.environ.get("EXPENSE_API_TOKEN") or None,
        rate_limit=rate_limit if rate_limit > 0 else None,
        rate_window_seconds=_parse_positive_float_env("EXPENSE_RATE_WINDOW", _DEFAULT_RATE_WINDOW_SECONDS),
        max_concurrency=_parse_positive_int_env("EXPENSE_MAX_CONCURRENCY", _DEFAULT_MAX_CONCURRENCY),
        idempotency_max_entries=_parse_positive_int_env(
            "EXPENSE_IDEMPOTENCY_MAX_ENTRIES", _DEFAULT_IDEMPOTENCY_MAX_ENTRIES
        ),
        idempotency_ttl_seconds=_parse_positive_float_env(
            "EXPENSE_IDEMPOTENCY_TTL_SECONDS", _DEFAULT_IDEMPOTENCY_TTL_SECONDS
        ),
        cache=cache,
    )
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
        _LOGGER.info(
            "listening on http://%s:%s",
            host,
            port,
            extra={"event": "server_started", "host": host, "port": port},
        )
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if previous_sigterm is not None:
            signal.signal(signal.SIGTERM, previous_sigterm)
    return 0
