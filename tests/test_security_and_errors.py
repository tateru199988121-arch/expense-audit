"""EA-01 與 EA-02 測試：HTTP 500 語意、冪等失敗不快取、LRU/TTL 上限、驗證、限流、併發上限與安全標頭。"""
from concurrent.futures import ThreadPoolExecutor
import io
import json
import threading

from conftest import EMPLOYEES, RATES, claim
from expense.employees import HEADER as EMP_HEADER, validate_employees
from expense.rates import HEADER as RATE_HEADER, validate_rates
from expense.readers import read_csv
from expense.server import App, IdempotencyStore, RequestHandler


def _load_refs():
    emps = validate_employees(read_csv(str(EMPLOYEES), EMP_HEADER))
    rates = validate_rates(read_csv(str(RATES), RATE_HEADER))
    return emps, rates


def _claim_bytes(**over):
    return json.dumps(claim(**over), ensure_ascii=False).encode("utf-8")


def _call(app, method, path, body=b"", headers=None):
    hdrs = dict(headers or {})
    if method == "POST":
        hdrs.setdefault("Content-Type", "application/json; charset=utf-8")
        hdrs.setdefault("Content-Length", str(len(body)))
    stream = io.BytesIO(body)
    status, resp_headers, resp_body = app.handle(method, path, hdrs, stream.read)
    return status, {k.lower(): v for k, v in resp_headers}, resp_body


class _FlakyUnexpectedLLM:
    """前 fail_times 次拋出未預期 RuntimeError，之後回傳合法分類 JSON。"""

    model_name = "flaky-test"

    def __init__(self, fail_times=1, started=None, gate=None):
        self._fail_times = fail_times
        self.calls = 0
        self._lock = threading.Lock()
        self._started = started
        self._gate = gate

    def complete(self, claim_id, system, user):
        if self._started is not None:
            self._started.set()
        if self._gate is not None:
            self._gate.wait(timeout=5)
        with self._lock:
            self.calls += 1
            n = self.calls
        if n <= self._fail_times:
            raise RuntimeError("simulated internal crash")
        return '{"category":"meal","merchant":"測試店","confidence":90}'


# ---------- EA-01：500 INTERNAL_ERROR 與 5xx 不快取 ----------

def test_unexpected_exception_returns_500_internal_error():
    """需求推導：後端發生未預期例外屬伺服器端故障，必須回傳 HTTP 500 與 INTERNAL_ERROR，不可偽裝成 400 INVALID_JSON。"""
    emps, rates = _load_refs()
    app = App(emps, rates, _FlakyUnexpectedLLM(fail_times=1))
    status, headers, body = _call(app, "POST", "/v1/categorize", _claim_bytes())
    assert status == 500
    assert json.loads(body) == {"error": "INTERNAL_ERROR", "details": []}


def test_500_error_not_cached_in_idempotency_store_and_retry_succeeds():
    """需求推導：5xx 暫時性伺服器錯誤不得永久寫入 IdempotencyStore，
    客戶端以同 Idempotency-Key 重試時須重新執行並成功。"""
    emps, rates = _load_refs()
    llm = _FlakyUnexpectedLLM(fail_times=1)
    app = App(emps, rates, llm)
    payload = _claim_bytes()
    s1, h1, b1 = _call(app, "POST", "/v1/categorize", payload, {"Idempotency-Key": "retry-500"})
    assert s1 == 500
    assert json.loads(b1) == {"error": "INTERNAL_ERROR", "details": []}

    s2, h2, b2 = _call(app, "POST", "/v1/categorize", payload, {"Idempotency-Key": "retry-500"})
    assert s2 == 200
    assert h2["idempotent-replayed"] == "false"
    assert json.loads(b2)["category"] == "meal"
    assert llm.calls == 2


def test_concurrent_waiters_wake_on_500_and_subsequent_retry_succeeds():
    """需求推導：同一 Idempotency-Key 並行請求遇到處理者拋出 500 時，
    等待者不可永久阻塞，且 key 須釋放供後續重試成功。"""
    emps, rates = _load_refs()
    started = threading.Event()
    gate = threading.Event()
    llm = _FlakyUnexpectedLLM(fail_times=1, started=started, gate=gate)
    app = App(emps, rates, llm)
    payload = _claim_bytes()

    # 第二個請求確實成為等待者後才放行處理者，避免它晚到而自行重試（時序造成的間歇失敗）。
    waiting = threading.Event()
    reserve = app.idempotency.reserve

    def _reserve(key, body):
        entry, is_processor = reserve(key, body)
        if not is_processor:
            waiting.set()
        return entry, is_processor

    app.idempotency.reserve = _reserve

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_call, app, "POST", "/v1/categorize", payload, {"Idempotency-Key": "par-500"})
        assert started.wait(timeout=3)
        f2 = pool.submit(_call, app, "POST", "/v1/categorize", payload, {"Idempotency-Key": "par-500"})
        assert waiting.wait(timeout=3)
        gate.set()
        r1 = f1.result(timeout=5)
        r2 = f2.result(timeout=5)

    assert r1[0] == 500 and r2[0] == 500
    s3, h3, _ = _call(app, "POST", "/v1/categorize", payload, {"Idempotency-Key": "par-500"})
    assert s3 == 200 and h3["idempotent-replayed"] == "false"


def test_send_error_preserves_5xx_status_code():
    """需求推導：RequestHandler.send_error 收到 >=500 狀態碼時應保留 5xx 並回傳 INTERNAL_ERROR，不可降級成 400。"""
    handler = RequestHandler.__new__(RequestHandler)
    handler.request_version = "HTTP/1.0"
    handler.command = "GET"
    handler.close_connection = False
    sent = {"status": None, "headers": [], "body": b""}
    handler.send_response = lambda code: sent.__setitem__("status", code)
    handler.send_header = lambda k, v: sent["headers"].append((k, v))
    handler.end_headers = lambda: None
    handler.wfile = io.BytesIO()

    handler.send_error(500, "boom")
    assert sent["status"] == 500
    assert json.loads(handler.wfile.getvalue()) == {"error": "INTERNAL_ERROR", "details": []}


# ---------- EA-02：IdempotencyStore LRU/TTL、Token 驗證、限流、併發限制、安全標頭 ----------

def test_idempotency_store_lru_eviction_bounds_memory():
    """安全原則：IdempotencyStore 必須有容量上限並按 LRU 淘汰，防止惡意隨機 Idempotency-Key 造成 OOM。"""
    now = [100.0]
    store = IdempotencyStore(max_entries=3, ttl_seconds=3600.0, clock=lambda: now[0])
    e1, p1 = store.reserve("k1", b"1")
    e1.status, e1.body = 200, b"ok1"
    e1.event.set()
    e2, p2 = store.reserve("k2", b"2")
    e2.status, e2.body = 200, b"ok2"
    e2.event.set()
    e3, p3 = store.reserve("k3", b"3")
    e3.status, e3.body = 200, b"ok3"
    e3.event.set()
    assert (p1, p2, p3) == (True, True, True)

    # 讀取 k1 使其成為最近使用，接著加入 k4 應淘汰最久未用的 k2
    hit1, proc_hit1 = store.reserve("k1", b"1")
    assert proc_hit1 is False and hit1 is e1

    e4, p4 = store.reserve("k4", b"4")
    e4.status, e4.body = 200, b"ok4"
    e4.event.set()
    assert p4 is True
    assert len(store) <= 3

    # k2 應已被淘汰，重新 reserve 須視為新請求
    _, p2_again = store.reserve("k2", b"2")
    assert p2_again is True


def test_idempotency_store_ttl_expiration():
    """安全原則：IdempotencyStore 項目超過 TTL 後須失效淘汰，避免過期資料無限累積。"""
    now = [1000.0]
    store = IdempotencyStore(max_entries=10, ttl_seconds=60.0, clock=lambda: now[0])
    e1, p1 = store.reserve("ttl-key", b"abc")
    e1.status, e1.body = 200, b"ok"
    e1.event.set()
    assert p1 is True

    now[0] = 1059.0
    _, p_before = store.reserve("ttl-key", b"abc")
    assert p_before is False

    now[0] = 1061.0
    e2, p_after = store.reserve("ttl-key", b"abc")
    assert p_after is True and e2 is not e1


def test_api_token_auth_rejects_missing_or_wrong_token_and_accepts_valid():
    """安全原則：啟用 API Token 時，/v1/categorize 必須拒絕缺少或錯誤憑證（401），
    僅接受正確 Bearer/X-API-Key；/health 維持公開。"""
    emps, rates = _load_refs()
    app = App(emps, rates, _FlakyUnexpectedLLM(fail_times=0), api_token="top-secret-token")
    payload = _claim_bytes()

    assert _call(app, "GET", "/health")[0] == 200

    s_no, h_no, b_no = _call(app, "POST", "/v1/categorize", payload)
    assert s_no == 401
    assert json.loads(b_no) == {"error": "UNAUTHORIZED", "details": []}
    assert h_no.get("www-authenticate") == "Bearer"

    s_bad, _, _ = _call(app, "POST", "/v1/categorize", payload, {"Authorization": "Bearer wrong"})
    assert s_bad == 401

    s_ok1, _, _ = _call(app, "POST", "/v1/categorize", payload, {"Authorization": "Bearer top-secret-token"})
    assert s_ok1 == 200

    s_ok2, _, _ = _call(app, "POST", "/v1/categorize", payload, {"X-API-Key": "top-secret-token"})
    assert s_ok2 == 200


def test_rate_limit_enforced_with_429_and_retry_after():
    """安全原則：超出速率限制時必須回傳 429 RATE_LIMIT_EXCEEDED 與 Retry-After，防止 LLM 帳單爆衝。"""
    emps, rates = _load_refs()
    now = [500.0]
    app = App(
        emps,
        rates,
        _FlakyUnexpectedLLM(fail_times=0),
        rate_limit=2,
        rate_window_seconds=60.0,
        clock=lambda: now[0],
    )
    payload = _claim_bytes()

    assert _call(app, "POST", "/v1/categorize", payload)[0] == 200
    assert _call(app, "POST", "/v1/categorize", payload)[0] == 200

    s3, h3, b3 = _call(app, "POST", "/v1/categorize", payload)
    assert s3 == 429
    assert json.loads(b3) == {"error": "RATE_LIMIT_EXCEEDED", "details": []}
    assert int(h3["retry-after"]) >= 1

    now[0] = 561.0
    assert _call(app, "POST", "/v1/categorize", payload)[0] == 200


def test_concurrency_limit_returns_503_and_does_not_cache_idempotency():
    """安全原則：併發超過 max_concurrency 時應立即回傳 503 SERVER_BUSY 保護系統，且不得寫入冪等快取。"""
    emps, rates = _load_refs()
    started = threading.Event()
    gate = threading.Event()
    llm = _FlakyUnexpectedLLM(fail_times=0, started=started, gate=gate)
    app = App(emps, rates, llm, max_concurrency=1)
    payload = _claim_bytes()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_call, app, "POST", "/v1/categorize", payload, {"Idempotency-Key": "slot-1"})
        assert started.wait(timeout=3)
        s2, h2, b2 = _call(app, "POST", "/v1/categorize", payload, {"Idempotency-Key": "slot-2"})
        gate.set()
        s1, _, _ = f1.result(timeout=5)

    assert s1 == 200
    assert s2 == 503
    assert json.loads(b2) == {"error": "SERVER_BUSY", "details": []}
    assert "retry-after" in h2

    # slot-2 未被寫入快取，待負載解除後重試可成功
    s_retry, h_retry, _ = _call(app, "POST", "/v1/categorize", payload, {"Idempotency-Key": "slot-2"})
    assert s_retry == 200 and h_retry["idempotent-replayed"] == "false"


def test_security_headers_present_on_json_and_html_responses():
    """安全原則：所有 HTTP 回應必須附帶基本安全標頭
    （X-Content-Type-Options、X-Frame-Options、Referrer-Policy、CSP）。"""
    emps, rates = _load_refs()
    app = App(emps, rates, _FlakyUnexpectedLLM(fail_times=0))

    _, h_health, _ = _call(app, "GET", "/health")
    assert h_health.get("x-content-type-options") == "nosniff"
    assert h_health.get("x-frame-options") == "DENY"
    assert h_health.get("referrer-policy") == "no-referrer"
    assert "default-src 'none'" in h_health.get("content-security-policy", "")

    _, h_html, _ = _call(app, "GET", "/")
    assert h_html.get("x-content-type-options") == "nosniff"
    assert h_html.get("x-frame-options") == "DENY"
    assert "frame-ancestors 'none'" in h_html.get("content-security-policy", "")

    _, h_post, _ = _call(app, "POST", "/v1/categorize", _claim_bytes())
    assert h_post.get("x-content-type-options") == "nosniff"
    assert h_post.get("x-frame-options") == "DENY"
    assert "default-src 'none'" in h_post.get("content-security-policy", "")
