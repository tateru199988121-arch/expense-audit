"""加分項 B2（--cache-dir）、B3（--workers）。"""
import json

import pytest

from conftest import (EMPLOYEES, EXPENSES, MOCK, RATES, ROOT, assert_error, claim, jsonl, mock_env, out_json,
                      run_cli, write)

EXTRA_EXPENSES = ROOT / "mock" / "extra-expenses.jsonl"
EXTRA_MOCK = ROOT / "mock" / "extra-mock.json"


def categorize(exp, out, mock=MOCK, extra=(), env=None):
    e = mock_env(mock)
    e.update(env or {})
    return run_cli("categorize", "--expenses", exp, "--employees", EMPLOYEES, "--rates", RATES, "--out", out,
                   *extra, env=e)


# ---------- B3 --workers ----------

@pytest.mark.parametrize("exp,mock", [(EXPENSES, MOCK), (EXTRA_EXPENSES, EXTRA_MOCK)])
def test_workers_identical_output(tmp_path, exp, mock):
    base_out = tmp_path / "w1.jsonl"
    base = categorize(exp, base_out, mock)
    for n in ("1", "2", "4", "16"):
        out = tmp_path / ("w%s.jsonl" % n)
        p = categorize(exp, out, mock, extra=["--workers", n])
        assert (p.returncode, p.stdout) == (base.returncode, base.stdout)
        assert out.read_bytes() == base_out.read_bytes()


def test_workers_many_claims_identical(tmp_path):
    rows = [claim(claim_id="C%04d" % i, receipt_no="R%d" % i, description="計程車" if i % 2 else "午餐")
            for i in range(1, 61)]
    exp = write(tmp_path / "e.jsonl", jsonl(rows))
    mock = write(tmp_path / "m.json", json.dumps({
        "C%04d" % i: (["bad", '{"category":"meal","merchant":null,"confidence":%d}' % i] if i % 3 else [None])
        for i in range(1, 61)}))
    outs = []
    for n in ("1", "8", "16"):
        out = tmp_path / ("o%s.jsonl" % n)
        p = categorize(exp, out, mock, extra=["--workers", n])
        outs.append((p.returncode, p.stdout, out.read_bytes()))
    assert outs[0] == outs[1] == outs[2]


@pytest.mark.parametrize("n", ["0", "17", "-1", "x", "1.5", "", "１"])
def test_workers_out_of_range_usage(tmp_path, n):
    out = tmp_path / "o.jsonl"
    assert_error(categorize(EXPENSES, out, extra=["--workers", n]), "USAGE", 2)
    assert not out.exists()


# ---------- B2 --cache-dir ----------

def test_cache_second_run_hits(tmp_path):
    cache = tmp_path / "cache"
    out1, out2 = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    p1 = categorize(EXPENSES, out1, extra=["--cache-dir", cache])
    p2 = categorize(EXPENSES, out2, extra=["--cache-dir", cache])
    o1, o2 = out_json(p1), out_json(p2)
    assert p1.returncode == p2.returncode == 5
    assert o1["llm_calls"] == 16
    # 8 筆 llm 結果命中快取；C0010、C0015 是 fallback 不得快取，各再呼叫 3 次
    assert o2["llm_calls"] == 6
    o1.pop("llm_calls"), o2.pop("llm_calls")
    assert o1 == o2
    assert out1.read_bytes() == out2.read_bytes()
    # 和不用快取的輸出逐位元組相同
    out3 = tmp_path / "c.jsonl"
    p3 = categorize(EXPENSES, out3)
    assert out3.read_bytes() == out1.read_bytes()
    assert p3.stdout == p1.stdout


def test_cache_hit_does_not_use_mock(tmp_path):
    cache = tmp_path / "cache"
    exp = write(tmp_path / "e.jsonl", jsonl([claim()]))
    m1 = write(tmp_path / "m1.json", json.dumps({"C0001": ['{"category":"meal","merchant":"x","confidence":80}']}))
    m2 = write(tmp_path / "m2.json", json.dumps({}))
    out = tmp_path / "o.jsonl"
    assert categorize(exp, out, m1, extra=["--cache-dir", cache]).returncode == 0
    first = out.read_bytes()
    p = categorize(exp, out, m2, extra=["--cache-dir", cache])
    assert p.returncode == 0 and out_json(p)["llm_calls"] == 0
    assert out.read_bytes() == first


@pytest.mark.parametrize("field,value", [("description", "晚餐"), ("amount", "101"), ("currency", "USD"),
                                         ("rev", 2)])
def test_cache_key_fields_miss(tmp_path, field, value):
    cache = tmp_path / "cache"
    exp = write(tmp_path / "e.jsonl", jsonl([claim()]))
    resp = ['{"category":"meal","merchant":"x","confidence":80}']
    m1 = write(tmp_path / "m1.json", json.dumps({"C0001": resp}))
    out = tmp_path / "o.jsonl"
    assert categorize(exp, out, m1, extra=["--cache-dir", cache]).returncode == 0
    exp2 = write(tmp_path / "e2.jsonl", jsonl([claim(**{field: value})]))
    p = categorize(exp2, out, m1, extra=["--cache-dir", cache])
    assert out_json(p)["llm_calls"] == 1


def test_cache_key_model_name(tmp_path):
    """真實模式的模型名稱不同不得命中 mock 的快取（真實呼叫連到本機關閉的埠 → LLM_ERROR）。"""
    cache = tmp_path / "cache"
    exp = write(tmp_path / "e.jsonl", jsonl([claim()]))
    m1 = write(tmp_path / "m1.json", json.dumps({"C0001": ['{"category":"meal","merchant":"x","confidence":80}']}))
    out = tmp_path / "o.jsonl"
    assert categorize(exp, out, m1, extra=["--cache-dir", cache]).returncode == 0
    env = {"LLM_API_KEY": "k", "LLM_MODEL": "m", "LLM_BASE_URL": "http://127.0.0.1:9/v1"}
    p = run_cli("categorize", "--expenses", exp, "--employees", EMPLOYEES, "--rates", RATES, "--out", out,
                "--cache-dir", cache, env=env)
    assert p.returncode == 5 and out_json(p)["llm_calls"] == 3


def test_cache_normalized_claim_id_hits(tmp_path):
    cache = tmp_path / "cache"
    m1 = write(tmp_path / "m1.json", json.dumps({"C0001": ['{"category":"meal","merchant":"x","confidence":80}']}))
    out = tmp_path / "o.jsonl"
    categorize(write(tmp_path / "e.jsonl", jsonl([claim()])), out, m1, extra=["--cache-dir", cache])
    p = categorize(write(tmp_path / "e2.jsonl", jsonl([claim(claim_id=" ｃ0001", description=" 午餐 ")])), out,
                   m1, extra=["--cache-dir", cache])
    assert out_json(p)["llm_calls"] == 0


def test_cache_with_workers_identical(tmp_path):
    cache = tmp_path / "cache"
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    categorize(EXPENSES, a, extra=["--cache-dir", cache, "--workers", "8"])
    p = categorize(EXPENSES, b, extra=["--cache-dir", cache, "--workers", "8"])
    assert a.read_bytes() == b.read_bytes() and out_json(p)["llm_calls"] == 6


def test_cache_dir_created_and_corrupt_entries_ignored(tmp_path):
    cache = tmp_path / "new" / "cache"
    out = tmp_path / "o.jsonl"
    assert categorize(EXPENSES, out, extra=["--cache-dir", cache]).returncode == 5
    assert cache.is_dir()
    for f in cache.rglob("*"):
        if f.is_file():
            f.write_bytes(b"garbage")
    p = categorize(EXPENSES, out, extra=["--cache-dir", cache])
    assert p.returncode == 5 and out_json(p)["llm_calls"] == 16
    assert "Traceback" not in p.stderr.decode()
