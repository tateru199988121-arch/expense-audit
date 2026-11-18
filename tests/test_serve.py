"""功能 4：serve。狀態碼判定順序、錯誤格式、冪等鍵（重放、衝突、並行）。
伺服器測試會綁本機埠，由 Claude 在沙箱外執行。"""
import http.client
import json
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import (EMPLOYEES, RATES, ROOT, assert_error, base_env, claim, mock_env, run_cli, write)

JSON_CT = "application/json; charset=utf-8"


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def good(conf):
    return json.dumps({"category": "meal", "merchant": "店", "confidence": conf})


MOCK = {
    "C0001": [good(10), good(20), good(30)],
    "C0002": [good(i) for i in range(1, 40)],
    "C0003": ["not json", good(70)],
    "C0004": [good(41), good(42)],
    "C0005": [good(51), good(52)],
}


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    d = tmp_path_factory.mktemp("srv")
    mock = write(d / "mock.json", json.dumps(MOCK))
    port = free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "expense", "serve", "--port", str(port), "--employees", str(EMPLOYEES),
         "--rates", str(RATES)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=base_env(mock_env(mock)), cwd=ROOT)
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
            c.request("GET", "/health")
            if c.getresponse().status == 200:
                break
        except OSError:
            time.sleep(0.1)
    else:
        proc.kill()
        raise RuntimeError("server did not start: " + proc.stderr.read().decode())
    yield port
    proc.terminate()
    out, _ = proc.communicate(timeout=10)
    assert out == b"", "serve 不得在 stdout 輸出"


def req(port, method, path, body=None, headers=None, ct=JSON_CT):
    h = dict(headers or {})
    if ct is not None and method == "POST":
        h.setdefault("Content-Type", ct)
    if isinstance(body, (dict, list)):
        body = json.dumps(body, ensure_ascii=False).encode()
    elif isinstance(body, str):
        body = body.encode()
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, data


def err_body(code, details=()):
    return json.dumps({"error": code, "details": list(details)}, separators=(",", ":")).encode()


def post(port, body, key=None, ct=JSON_CT, headers=None):
    h = dict(headers or {})
    if key is not None:
        h["Idempotency-Key"] = key
    return req(port, "POST", "/v1/categorize", body, h, ct=ct)


# ---------- 端點與 404/405 ----------

def test_health(server):
    s, h, b = req(server, "GET", "/health")
    assert (s, b) == (200, b'{"status":"ok"}')
    assert h["content-type"] == JSON_CT
    assert req(server, "GET", "/health?x=1")[0] == 200


@pytest.mark.parametrize("method,path", [("GET", "/health/"), ("GET", "/nope"), ("POST", "/nope"),
                                         ("GET", "//health"), ("POST", "//v1/categorize"),
                                         ("GET", "/v1/categorize/"), ("DELETE", "/x"), ("FOO", "/nope"),
                                         ("GET", "/HEALTH")])
def test_not_found(server, method, path):
    s, h, b = req(server, method, path)
    assert (s, b) == (404, err_body("NOT_FOUND"))
    assert h["content-type"] == JSON_CT


@pytest.mark.parametrize("method,path,allow", [
    ("POST", "/health", "GET"), ("PUT", "/health", "GET"), ("DELETE", "/health", "GET"),
    ("PATCH", "/health", "GET"), ("FOO", "/health", "GET"),
    ("GET", "/v1/categorize", "POST"), ("PUT", "/v1/categorize", "POST"), ("DELETE", "/v1/categorize", "POST"),
    ("GET", "/v1/categorize?a=1", "POST"),
])
def test_method_not_allowed(server, method, path, allow):
    s, h, b = req(server, method, path, body=b"{}" if method != "GET" else None)
    assert (s, b) == (405, err_body("METHOD_NOT_ALLOWED"))
    assert h["allow"] == allow


# ---------- 413 / 415 / 400 判定順序 ----------

def test_payload_too_large_before_content_type(server):
    body = b" " * 65537
    s, h, b = post(server, body, ct="text/plain", key="bad key!")
    assert (s, b) == (413, err_body("PAYLOAD_TOO_LARGE"))


def test_body_exactly_65536_accepted(server):
    raw = json.dumps(claim(claim_id="C0009", receipt_no="Z")).encode()
    raw = raw + b" " * (65536 - len(raw))
    assert len(raw) == 65536
    s, h, b = post(server, raw)
    assert s == 200, b
    assert json.loads(b)["source"] == "fallback"


@pytest.mark.parametrize("ct", [None, "text/plain", "application/jsonx", "application/json; charset=latin-1",
                                "application/json; foo=bar", "application/json; charset=utf-8; foo=bar",
                                "application/*", "text/json"])
def test_unsupported_media_type(server, ct):
    s, h, b = post(server, claim(), ct=ct, key="bad key!")
    assert (s, b) == (415, err_body("UNSUPPORTED_MEDIA_TYPE"))


@pytest.mark.parametrize("ct", ["application/json", "APPLICATION/JSON", "application/json;charset=UTF-8",
                                "Application/Json ; Charset = utf-8"])
def test_accepted_media_types(server, ct):
    s, h, b = post(server, "[]", ct=ct)
    assert (s, b) == (400, err_body("NOT_AN_OBJECT"))


@pytest.mark.parametrize("key", ["", "has space", "a" * 65, "中文", "a.b", "a/b"])
def test_invalid_idempotency_key(server, key):
    # http.client 只能送 latin-1 標頭字串；非 ASCII 鍵用 UTF-8 位元組送出
    s, h, b = post(server, "not json", key=key.encode("utf-8") if not key.isascii() else key)
    assert (s, b) == (400, err_body("INVALID_IDEMPOTENCY_KEY"))
    assert "idempotent-replayed" not in h


@pytest.mark.parametrize("body", [b"", b"{", b'{"a":NaN}', b'{"a":1,"a":2}', b'{"a":"\xff"}', b"   "])
def test_invalid_json(server, body):
    s, h, b = post(server, body)
    assert (s, b) == (400, err_body("INVALID_JSON"))


@pytest.mark.parametrize("body", [b"[1]", b'"x"', b"null", b"3"])
def test_not_an_object(server, body):
    assert post(server, body)[:3:2] == (400, err_body("NOT_AN_OBJECT"))


def test_validation_failed_details(server):
    rec = claim(submitted_at=None, amount=300)
    del rec["submitted_at"]
    s, h, b = post(server, rec)
    assert (s, b) == (422, err_body("VALIDATION_FAILED", ["MISSING_FIELD:submitted_at", "TYPE_ERROR:amount"]))
    s, h, b = post(server, claim(employee_id="E006", currency="GBP", submitted_at="2026-11-01T00:00:00Z"))
    assert (s, b) == (422, err_body("VALIDATION_FAILED", ["INACTIVE_EMPLOYEE", "NO_RATE", "SUBMITTED_BEFORE_SPENT"]))
    assert h["content-type"] == JSON_CT


# ---------- 200 ----------

def test_success_body_and_retry(server):
    s, h, b = post(server, claim(claim_id=" ｃ0003 "))
    assert s == 200 and h["content-type"] == JSON_CT
    assert b == ('{"claim_id":"C0003","category":"meal","merchant":"店","confidence":70,"needs_review":false,'
                 '"source":"llm","attempts":2,"failures":["NOT_JSON"]}').encode()
    assert "idempotent-replayed" not in h


def test_no_dedup_stage(server):
    # 不做去重：同一筆送兩次都會分類（mock 位置跨請求累計）
    a = json.loads(post(server, claim(claim_id="C0004"))[2])
    b = json.loads(post(server, claim(claim_id="C0004"))[2])
    assert (a["confidence"], b["confidence"]) == (41, 42)


# ---------- 冪等 ----------

def test_idempotent_replay_does_not_advance_mock(server):
    body = json.dumps(claim(claim_id="C0001")).encode()
    s1, h1, b1 = post(server, body, key="key-A_1")
    assert s1 == 200 and h1["idempotent-replayed"] == "false"
    assert json.loads(b1)["confidence"] == 10
    s2, h2, b2 = post(server, body, key="key-A_1")
    assert (s2, b2) == (s1, b1) and h2["idempotent-replayed"] == "true"
    # 重放沒有推進 mock：下一個新請求拿到第 2 個元素
    s3, h3, b3 = post(server, body)
    assert json.loads(b3)["confidence"] == 20
    # 鍵區分大小寫
    s4, h4, b4 = post(server, body, key="KEY-A_1")
    assert h4["idempotent-replayed"] == "false" and json.loads(b4)["confidence"] == 30


def test_idempotency_conflict_keeps_original(server):
    body = json.dumps(claim(claim_id="C0005")).encode()
    s1, _, b1 = post(server, body, key="conflict-1")
    s2, h2, b2 = post(server, body + b" ", key="conflict-1")
    assert (s2, b2) == (409, err_body("IDEMPOTENCY_CONFLICT"))
    assert h2["idempotent-replayed"] == "false"
    s3, h3, b3 = post(server, body, key="conflict-1")
    assert (s3, b3) == (s1, b1) and h3["idempotent-replayed"] == "true"


def test_idempotency_records_4xx_after_step_7(server):
    s1, h1, b1 = post(server, b"{bad", key="k-json")
    assert s1 == 400 and h1["idempotent-replayed"] == "false"
    s2, h2, b2 = post(server, b"{bad", key="k-json")
    assert (s2, b2) == (400, b1) and h2["idempotent-replayed"] == "true"
    s3, h3, _ = post(server, claim(claim_id="C0009", receipt_no="x"), key="k-json")
    assert s3 == 409
    s4, h4, b4 = post(server, claim(employee_id="E999"), key="k-422")
    s5, h5, b5 = post(server, claim(employee_id="E999"), key="k-422")
    assert s4 == s5 == 422 and b4 == b5 and h5["idempotent-replayed"] == "true"


def test_idempotency_not_recorded_before_step_7(server):
    body = claim(claim_id="C0009", receipt_no="y")
    s1, h1, _ = post(server, body, key="k-415", ct="text/plain")
    assert s1 == 415
    s2, h2, _ = post(server, body, key="k-415")
    assert s2 == 200 and h2["idempotent-replayed"] == "false"


def test_concurrent_same_key_processed_once(server):
    body = json.dumps(claim(claim_id="C0002")).encode()
    with ThreadPoolExecutor(max_workers=12) as ex:
        results = list(ex.map(lambda _: post(server, body, key="parallel-1"), range(12)))
    assert len({(s, b) for s, h, b in results}) == 1
    assert results[0][0] == 200
    assert sorted(h["idempotent-replayed"] for s, h, b in results) == ["false"] + ["true"] * 11
    # 只處理一次 → mock 只推進一格
    nxt = json.loads(post(server, body)[2])
    assert nxt["confidence"] == json.loads(results[0][2])["confidence"] + 1


def test_many_concurrent_requests_never_5xx(server):
    bodies = [b"", b"{", b"[1]", json.dumps(claim(employee_id="E999")).encode(),
              json.dumps(claim(claim_id="C0009", receipt_no="z")).encode()]

    def one(i):
        return post(server, bodies[i % len(bodies)], key=None if i % 2 else "load-%d" % (i % 7))[0]

    with ThreadPoolExecutor(max_workers=20) as ex:
        statuses = list(ex.map(one, range(100)))
    assert all(s < 500 for s in statuses)
    assert req(server, "GET", "/health")[0] == 200


# ---------- 啟動失敗 ----------

def test_serve_llm_config_missing():
    assert_error(run_cli("serve", "--port", str(free_port()), "--employees", EMPLOYEES, "--rates", RATES),
                 "LLM_CONFIG_MISSING", 4)


def test_serve_file_errors_before_llm(tmp_path):
    assert_error(run_cli("serve", "--port", str(free_port()), "--employees", tmp_path / "x", "--rates", RATES),
                 "FILE_NOT_FOUND", 1)


def test_serve_mock_invalid(tmp_path):
    bad = write(tmp_path / "m.json", "[]")
    assert_error(run_cli("serve", "--port", str(free_port()), "--employees", EMPLOYEES, "--rates", RATES,
                         env=mock_env(bad)), "MOCK_INVALID", 1)


def test_serve_port_unavailable(server):
    assert_error(run_cli("serve", "--port", str(server), "--employees", EMPLOYEES, "--rates", RATES,
                         env=mock_env(ROOT / "mock-llm.json"), timeout=20), "PORT_UNAVAILABLE", 1)


def _start(port, extra=()):
    proc = subprocess.Popen(
        [sys.executable, "-m", "expense", "serve", "--port", str(port), "--employees", str(EMPLOYEES),
         "--rates", str(RATES), *extra],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=base_env(mock_env(ROOT / "mock-llm.json")), cwd=ROOT)
    deadline = time.time() + 3
    while time.time() < deadline:
        try:
            if req(port, "GET", "/health")[0] == 200:
                return proc, time.time()
        except OSError:
            if proc.poll() is not None:
                return proc, None
            time.sleep(0.05)
    return proc, None


def test_restart_same_port_after_requests():
    """驗收問題 2：處理過請求後停掉，馬上用同一個埠重啟要成功（TIME_WAIT 不得擋住）。"""
    port = free_port()
    p1, ok = _start(port)
    assert ok, p1.stderr.read().decode() if p1.poll() is not None else "not started"
    for _ in range(5):
        req(port, "GET", "/health")
    p1.terminate()
    p1.communicate(timeout=10)
    p2, ok = _start(port)
    try:
        assert ok, p2.stderr.read().decode() if p2.poll() is not None else "not started"
    finally:
        p2.terminate()
        p2.communicate(timeout=10)


def test_host_all_interfaces_starts_fast():
    """--host 0.0.0.0 不得因反查主機名稱而延遲（Docker 也用這個）。"""
    port = free_port()
    t0 = time.time()
    p, ok = _start(port, ["--host", "0.0.0.0"])
    try:
        assert ok and ok - t0 < 2.5
    finally:
        p.terminate()
        p.communicate(timeout=10)


@pytest.mark.parametrize("family,addr", [(socket.AF_INET, "0.0.0.0"), (socket.AF_INET6, "::")])
def test_port_held_on_all_interfaces(family, addr):
    """驗收問題：埠被「所有介面」的監聽占用時，綁 127.0.0.1 也要回 PORT_UNAVAILABLE（macOS 的 SO_REUSEADDR 會放行）。"""
    try:
        holder = socket.socket(family, socket.SOCK_STREAM)
    except OSError:
        pytest.skip("no IPv6")
    with holder:
        holder.bind((addr, 0))
        holder.listen()
        port = holder.getsockname()[1]
        assert_error(run_cli("serve", "--port", str(port), "--employees", EMPLOYEES, "--rates", RATES,
                             env=mock_env(ROOT / "mock-llm.json"), timeout=20), "PORT_UNAVAILABLE", 1)
