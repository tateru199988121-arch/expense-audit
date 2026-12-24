"""EA-08 測試：標準庫結構化 JSON logging、請求追蹤 X-Request-ID，與移除 os.umask 行程級競態。"""
import io
import json
import logging
import os

from conftest import EMPLOYEES, RATES, claim
from expense.cache import ResultCache
from expense.categorize_cmd import _prepare_output
from expense.employees import HEADER as EMP_HEADER, validate_employees
from expense.logging_utils import JsonLogFormatter, configure_logging, get_logger
from expense.rates import HEADER as RATE_HEADER, validate_rates
from expense.readers import read_csv
from expense.server import App


class _OkLLM:
    model_name = "ok-test"

    def complete(self, claim_id, system, user):
        return '{"category":"meal","merchant":"店","confidence":90}'


def test_prepare_output_never_calls_os_umask(tmp_path, monkeypatch):
    """併發安全原則：_prepare_output 不得呼叫 os.umask() 修改行程全域遮罩，新建檔案應採用固定安全權限 0o644。"""
    def _forbid_umask(_mask):
        raise AssertionError("os.umask must not be called at runtime")

    monkeypatch.setattr(os, "umask", _forbid_umask)
    target = tmp_path / "new-categories.jsonl"
    temp_path, mode = _prepare_output(str(target), [])
    try:
        assert os.path.exists(temp_path)
        assert mode == 0o644
    finally:
        if os.path.exists(temp_path):
            os.unlink(temp_path)


def test_structured_json_logging_outputs_valid_json_to_stderr():
    """需求推導：結構化日誌必須輸出單行 JSON（含 timestamp、level、logger、event、request_id），供集中式觀測收集。"""
    buf = io.StringIO()
    logger = configure_logging(stream=buf, force=True)
    logger.info("request completed", extra={"event": "http_request", "request_id": "req-123", "status": 200})

    lines = [line for line in buf.getvalue().splitlines() if line.strip()]
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["level"] == "INFO"
    assert payload["event"] == "http_request"
    assert payload["request_id"] == "req-123"
    assert payload["status"] == 200
    assert "timestamp" in payload
    assert isinstance(JsonLogFormatter(), logging.Formatter)


def test_http_requests_emit_request_id_header_and_structured_log():
    """需求推導：HTTP 回應應附帶 X-Request-ID（沿用合法請求標頭或自動產生），並記錄結構化請求日誌。"""
    buf = io.StringIO()
    configure_logging(stream=buf, force=True)

    emps = validate_employees(read_csv(str(EMPLOYEES), EMP_HEADER))
    rates = validate_rates(read_csv(str(RATES), RATE_HEADER))
    app = App(emps, rates, _OkLLM())

    status1, hdrs1, _ = app.handle("GET", "/health", {"X-Request-ID": "trace-abc-1"}, lambda n: b"")
    h1 = {k.lower(): v for k, v in hdrs1}
    assert status1 == 200
    assert h1.get("x-request-id") == "trace-abc-1"

    body = json.dumps(claim(), ensure_ascii=False).encode("utf-8")
    stream = io.BytesIO(body)
    status2, hdrs2, _ = app.handle(
        "POST",
        "/v1/categorize",
        {"Content-Type": "application/json", "Content-Length": str(len(body))},
        stream.read,
    )
    h2 = {k.lower(): v for k, v in hdrs2}
    assert status2 == 200
    assert h2.get("x-request-id")

    entries = [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]
    req_logs = [e for e in entries if e.get("event") == "http_request"]
    assert len(req_logs) >= 2
    assert any(e.get("request_id") == "trace-abc-1" and e.get("path") == "/health" for e in req_logs)
    assert any(e.get("request_id") == h2["x-request-id"] and e.get("status") == 200 for e in req_logs)


def test_cache_warning_uses_structured_logging_not_print(tmp_path):
    """需求推導：ResultCache 警告應透過標準庫 logging（WARNING 等級）輸出，避免散落裸 print。"""
    buf = io.StringIO()
    configure_logging(stream=buf, force=True)
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x", encoding="utf-8")

    cache = ResultCache(str(blocker))
    assert cache.directory is None
    assert get_logger("expense.cache").name == "expense.cache"
    entries = [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]
    assert any(e.get("level") == "WARNING" and e.get("event") == "cache_disabled" for e in entries)
