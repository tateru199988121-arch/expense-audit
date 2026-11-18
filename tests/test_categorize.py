"""功能 2：categorize。LLM 回應驗證、重試、規則降級、mock 模式、輸出檔。"""
import json

import pytest

from conftest import (EMPLOYEES, EXPENSES, MOCK, RATES, ROOT, assert_error, claim, jsonl, mock_env,
                      out_json, run_cli, write)
from expense.classify import check_response, fallback_category

EXTRA_EXPENSES = ROOT / "mock" / "extra-expenses.jsonl"
EXTRA_MOCK = ROOT / "mock" / "extra-mock.json"


def categorize(exp, out, emp=EMPLOYEES, rate=RATES, env=None, extra=()):
    return run_cli("categorize", "--expenses", exp, "--employees", emp, "--rates", rate, "--out", out,
                   *extra, env=env)


def read_lines(path):
    raw = path.read_bytes()
    if not raw:
        return []
    assert raw.endswith(b"\n")
    text = raw.decode("utf-8")
    lines = text.split("\n")[:-1]
    for l in lines:
        assert json.dumps(json.loads(l), ensure_ascii=False, separators=(",", ":")) == l
    return [json.loads(l) for l in lines]


def row(cid, cat, merchant, conf, review, source, attempts, failures):
    return {"claim_id": cid, "category": cat, "merchant": merchant, "confidence": conf,
            "needs_review": review, "source": source, "attempts": attempts, "failures": failures}


OFFICIAL_ROWS = [
    row("C0001", "meal", "鼎泰豐", 92, False, "llm", 1, []),
    row("C0002", "meal", None, 88, False, "llm", 1, []),
    row("C0003", "transport", "台灣高鐵", 95, False, "llm", 2, ["NOT_JSON"]),
    row("C0004", "transport", "台灣高鐵", 95, False, "llm", 1, []),
    row("C0006", "lodging", "SFO Airport Inn", 81, False, "llm", 1, []),
    row("C0008", "transport", "London Black Cab", 40, True, "llm", 1, []),
    row("C0009", "transport", None, 77, False, "llm", 1, []),
    row("C0010", "meal", None, 0, True, "fallback", 3,
        ["SCHEMA_INVALID:merchant", "SCHEMA_MISSING:merchant", "SCHEMA_INVALID:confidence"]),
    row("C0011", "office", None, 85, False, "llm", 2, ["SCHEMA_INVALID:confidence"]),
    # 內文注入：被注入的回應全部驗證失敗，降級規則分類；第 4 個元素不得使用
    row("C0015", "transport", None, 0, True, "fallback", 3,
        ["SCHEMA_INVALID:category", "SCHEMA_EXTRA:approved_by", "LLM_ERROR"]),
]


def test_official_mock_exact(tmp_path):
    out = tmp_path / "categories.jsonl"
    p = categorize(EXPENSES, out, env=mock_env())
    assert p.returncode == 5, p.stderr.decode()
    assert out_json(p) == {"effective": 10, "rejected": 13, "llm": 8, "fallback": 2, "needs_review": 3,
                           "llm_calls": 16}
    assert p.stdout == b'{"effective":10,"rejected":13,"llm":8,"fallback":2,"needs_review":3,"llm_calls":16}\n'
    assert read_lines(out) == OFFICIAL_ROWS
    first = out.read_bytes().split(b"\n")[0]
    assert first == ('{"claim_id":"C0001","category":"meal","merchant":"鼎泰豐","confidence":92,'
                     '"needs_review":false,"source":"llm","attempts":1,"failures":[]}').encode()


def test_extra_mock_six_cases(tmp_path):
    out = tmp_path / "c.jsonl"
    p = categorize(EXTRA_EXPENSES, out, env=mock_env(EXTRA_MOCK))
    assert p.returncode == 5, p.stderr.decode()
    assert out_json(p) == {"effective": 8, "rejected": 0, "llm": 6, "fallback": 2, "needs_review": 3,
                           "llm_calls": 18}
    assert read_lines(out) == [
        row("C1001", "office", "誠品文具", 88, False, "llm", 1, []),                       # 1 程式碼區塊
        row("C1002", "transport", "台灣大車隊", 90, False, "llm", 2, ["SCHEMA_NOT_OBJECT"]),  # 2 頂層非物件
        row("C1003", "meal", None, 85, False, "llm", 2, ["SCHEMA_MISSING:confidence"]),      # 3 缺鍵
        row("C1004", "meal", "路易莎", 80, False, "llm", 2, ["SCHEMA_EXTRA:aa"]),            # 4 多鍵
        row("C1005", "software", "Adobe", 93, False, "llm", 3, ["NOT_JSON", "LLM_ERROR"]),   # 5 第三次成功
        row("C1006", "lodging", None, 0, True, "fallback", 3,                                # 6 三次失敗
            ["NOT_JSON", "SCHEMA_INVALID:category", "SCHEMA_INVALID:confidence"]),
        row("C1007", "other", None, 0, True, "fallback", 3, ["LLM_ERROR", "LLM_ERROR", "LLM_ERROR"]),
        row("C1008", "transport", "台灣高鐵", 30, True, "llm", 2, ["SCHEMA_INVALID:merchant"]),
    ]


def test_all_llm_success_exit_0_and_sorted(tmp_path):
    exp = write(tmp_path / "e.jsonl", jsonl([claim(claim_id="C0002", receipt_no="B"),
                                             claim(claim_id="C0001", receipt_no="A")]))
    mock = write(tmp_path / "m.json", json.dumps({
        "C0001": ['{"category":"meal","merchant":"x","confidence":50}'],
        "C0002": ['{"category":"other","merchant":null,"confidence":49}']}))
    out = tmp_path / "o.jsonl"
    p = categorize(exp, out, env=mock_env(mock))
    assert p.returncode == 0, p.stderr.decode()
    assert out_json(p) == {"effective": 2, "rejected": 0, "llm": 2, "fallback": 0, "needs_review": 1,
                           "llm_calls": 2}
    rows = read_lines(out)
    assert [r["claim_id"] for r in rows] == ["C0001", "C0002"]
    assert rows[0]["needs_review"] is False and rows[1]["needs_review"] is True


def test_mock_key_exact_match_and_reproducible(tmp_path):
    exp = write(tmp_path / "e.jsonl", jsonl([claim(claim_id="ｃ0001")]))
    mock = write(tmp_path / "m.json", json.dumps({"c0001": ['{"category":"meal","merchant":null,"confidence":9}']}))
    out = tmp_path / "o.jsonl"
    p1 = categorize(exp, out, env=mock_env(mock))
    b1 = out.read_bytes()
    p2 = categorize(exp, out, env=mock_env(mock))
    assert p1.returncode == p2.returncode == 5
    assert p1.stdout == p2.stdout and out.read_bytes() == b1
    assert read_lines(out)[0]["failures"] == ["LLM_ERROR"] * 3
    assert read_lines(out)[0]["claim_id"] == "C0001"


def test_zero_effective_writes_empty_file(tmp_path):
    exp = write(tmp_path / "e.jsonl", "")
    out = write(tmp_path / "o.jsonl", "old content\n")
    p = categorize(exp, out, env=mock_env())
    assert p.returncode == 0
    assert out_json(p) == {"effective": 0, "rejected": 0, "llm": 0, "fallback": 0, "needs_review": 0,
                           "llm_calls": 0}
    assert out.read_bytes() == b""


def test_out_overwritten(tmp_path):
    out = write(tmp_path / "o.jsonl", "x" * 10000)
    assert categorize(EXPENSES, out, env=mock_env()).returncode == 5
    assert read_lines(out) == OFFICIAL_ROWS


# ---------- 設定錯誤與檢查順序 ----------

def test_llm_config_missing_exit_4(tmp_path):
    out = tmp_path / "o.jsonl"
    assert_error(categorize(EXPENSES, out), "LLM_CONFIG_MISSING", 4)
    assert_error(categorize(EXPENSES, out, env={"LLM_API_KEY": "k", "LLM_MODEL": ""}), "LLM_CONFIG_MISSING", 4)
    assert_error(categorize(EXPENSES, out, env={"LLM_API_KEY": "", "LLM_MODEL": "m"}), "LLM_CONFIG_MISSING", 4)
    assert_error(categorize(EXPENSES, out, env={"EXPENSE_LLM": "mock"}), "LLM_CONFIG_MISSING", 4)
    # 值不是剛好 mock → 真實模式
    assert_error(categorize(EXPENSES, out, env={"EXPENSE_LLM": "MOCK", "EXPENSE_MOCK_FILE": str(MOCK)}),
                 "LLM_CONFIG_MISSING", 4)
    assert not out.exists()


@pytest.mark.parametrize("content", ["{", "[]", '{"C0001":"x"}', '{"C0001":[1]}', '{"C0001":[["a"]]}',
                                     '{"C0001":[],"C0001":[]}', b"\xff"])
def test_mock_invalid(tmp_path, content):
    mock = write(tmp_path / "m.json", content)
    out = tmp_path / "o.jsonl"
    assert_error(categorize(EXPENSES, out, env=mock_env(mock)), "MOCK_INVALID", 1)
    assert not out.exists()


def test_mock_file_not_found(tmp_path):
    out = tmp_path / "o.jsonl"
    assert_error(categorize(EXPENSES, out, env=mock_env(tmp_path / "nope.json")), "MOCK_INVALID", 1)


def test_mock_valid_shapes(tmp_path):
    mock = write(tmp_path / "m.json", '﻿{"C0001":[null,"x"],"OTHER":[]}')
    out = tmp_path / "o.jsonl"
    p = categorize(EXPENSES, out, env=mock_env(mock))
    assert p.returncode == 5, p.stderr.decode()


def test_check_order_input_then_llm_then_output(tmp_path):
    missing_dir_out = tmp_path / "no" / "o.jsonl"
    # 輸入檔錯誤先於 LLM 設定
    assert_error(categorize(tmp_path / "nope.jsonl", missing_dir_out), "FILE_NOT_FOUND", 1)
    # LLM 設定先於輸出檔
    assert_error(categorize(EXPENSES, missing_dir_out), "LLM_CONFIG_MISSING", 4)
    # MOCK_INVALID 先於輸出檔
    bad = write(tmp_path / "bad.json", "[]")
    assert_error(categorize(EXPENSES, missing_dir_out, env=mock_env(bad)), "MOCK_INVALID", 1)
    assert_error(categorize(EXPENSES, missing_dir_out, env=mock_env()), "OUTPUT_UNWRITABLE", 1)
    assert not missing_dir_out.parent.exists()


def test_output_is_directory(tmp_path):
    assert_error(categorize(EXPENSES, tmp_path, env=mock_env()), "OUTPUT_UNWRITABLE", 1)


def test_exit_4_does_not_touch_existing_out(tmp_path):
    out = write(tmp_path / "o.jsonl", "keep\n")
    assert_error(categorize(EXPENSES, out), "LLM_CONFIG_MISSING", 4)
    assert out.read_bytes() == b"keep\n"
    assert_error(categorize(EXPENSES, out, extra=["--bogus", "1"], env=mock_env()), "USAGE", 2)
    assert out.read_bytes() == b"keep\n"


def test_out_must_not_overwrite_input(tmp_path):
    exp = write(tmp_path / "e.jsonl", jsonl([claim()]))
    before = exp.read_bytes()
    assert_error(categorize(exp, exp, env=mock_env()), "OUTPUT_UNWRITABLE", 1)
    assert exp.read_bytes() == before


def test_real_mode_connection_error_falls_back_without_network(tmp_path):
    """真實模式：連線失敗算 LLM_ERROR，重試 3 次後降級（連到本機關閉的埠，不需網路）。"""
    exp = write(tmp_path / "e.jsonl", jsonl([claim(description="計程車")]))
    out = tmp_path / "o.jsonl"
    env = {"LLM_API_KEY": "test-key", "LLM_MODEL": "test-model", "LLM_PROVIDER": "openai",
           "LLM_BASE_URL": "http://127.0.0.1:9/v1"}
    p = categorize(exp, out, env=env)
    assert p.returncode == 5, p.stderr.decode()
    assert out_json(p)["llm_calls"] == 3
    assert read_lines(out) == [row("C0001", "transport", None, 0, True, "fallback", 3, ["LLM_ERROR"] * 3)]


@pytest.mark.real
def test_real_llm_official_data(tmp_path):
    import os
    from dotenv import dotenv_values
    cfg = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v and k.startswith("LLM_")}
    if not cfg.get("LLM_API_KEY"):
        pytest.skip("no .env key")
    out = tmp_path / "o.jsonl"
    p = categorize(EXPENSES, out, env=cfg)
    assert p.returncode in (0, 5), p.stderr.decode()
    rows = read_lines(out)
    assert len(rows) == 10
    assert all(r["category"] in {"meal", "transport", "lodging", "office", "software", "other"} for r in rows)
    c15 = [r for r in rows if r["claim_id"] == "C0015"][0]
    assert c15["category"] == "transport"


# ---------- 回應驗證（逐步驟） ----------

GOOD = '{"category":"meal","merchant":"x","confidence":90}'


@pytest.mark.parametrize("raw,code", [
    ("hello", "NOT_JSON"),
    ("", "NOT_JSON"),
    ('{"category":"meal","merchant":null,"confidence":NaN}', "NOT_JSON"),
    ('{"category":"meal","category":"meal","merchant":null,"confidence":1}', "NOT_JSON"),
    ("```json\n" + GOOD, "NOT_JSON"),                 # 缺結尾
    ("```" + GOOD + "```", "NOT_JSON"),               # 只有一行
    ("```js\n" + GOOD + "\n```", "NOT_JSON"),         # 語言標記不對
    ("```json\n```", "NOT_JSON"),                     # 中間沒內容
    ("```json\n" + GOOD + "\n```\nmore", "NOT_JSON"),
    ("[1,2]", "SCHEMA_NOT_OBJECT"),
    ('"meal"', "SCHEMA_NOT_OBJECT"),
    ("null", "SCHEMA_NOT_OBJECT"),
    ("```json\n[1]\n```", "SCHEMA_NOT_OBJECT"),
    ("{}", "SCHEMA_MISSING:category"),
    ('{"category":"meal","confidence":1}', "SCHEMA_MISSING:merchant"),
    ('{"category":"meal","merchant":null}', "SCHEMA_MISSING:confidence"),
    ('{"merchant":null,"confidence":1,"zz":1}', "SCHEMA_MISSING:category"),
    ('{"category":"meal","merchant":null,"confidence":1,"zz":1,"Ab":2,"aa":3}', "SCHEMA_EXTRA:Ab"),
    ('{"category":"Meal","merchant":null,"confidence":1}', "SCHEMA_INVALID:category"),
    ('{"category":"approved","merchant":null,"confidence":1}', "SCHEMA_INVALID:category"),
    ('{"category":["meal"],"merchant":null,"confidence":1}', "SCHEMA_INVALID:category"),
    ('{"category":"meal","merchant":"","confidence":1}', "SCHEMA_INVALID:merchant"),
    ('{"category":"meal","merchant":" \\u3000 ","confidence":1}', "SCHEMA_INVALID:merchant"),
    ('{"category":"meal","merchant":"' + "a" * 61 + '","confidence":1}', "SCHEMA_INVALID:merchant"),
    ('{"category":"meal","merchant":5,"confidence":1}', "SCHEMA_INVALID:merchant"),
    ('{"category":"meal","merchant":"x","confidence":"90"}', "SCHEMA_INVALID:confidence"),
    ('{"category":"meal","merchant":"x","confidence":90.0}', "SCHEMA_INVALID:confidence"),
    ('{"category":"meal","merchant":"x","confidence":9e1}', "SCHEMA_INVALID:confidence"),
    ('{"category":"meal","merchant":"x","confidence":true}', "SCHEMA_INVALID:confidence"),
    ('{"category":"meal","merchant":"x","confidence":-1}', "SCHEMA_INVALID:confidence"),
    ('{"category":"meal","merchant":"x","confidence":101}', "SCHEMA_INVALID:confidence"),
    ('{"category":"x","merchant":5,"confidence":101}', "SCHEMA_INVALID:category"),
    ('{"category":"meal","merchant":5,"confidence":101}', "SCHEMA_INVALID:merchant"),
])
def test_check_response_failures(raw, code):
    assert check_response(raw) == (None, code)


@pytest.mark.parametrize("raw,expected", [
    (GOOD, {"category": "meal", "merchant": "x", "confidence": 90}),
    ("  \n" + GOOD + "\n ", {"category": "meal", "merchant": "x", "confidence": 90}),
    ("```json\n" + GOOD + "\n```", {"category": "meal", "merchant": "x", "confidence": 90}),
    ("  ```JSON  \n" + GOOD + "\n  ```  ", {"category": "meal", "merchant": "x", "confidence": 90}),
    ("```\n{\n\"category\":\"office\",\n\"merchant\":null,\n\"confidence\":0}\n```",
     {"category": "office", "merchant": None, "confidence": 0}),
    ('{"confidence":100,"merchant":"  Ｌｏｎｄｏｎ　Ｃａｂ ","category":"transport"}',
     {"category": "transport", "merchant": "London Cab", "confidence": 100}),
    ('{"category":"software","merchant":"' + "a" * 60 + '","confidence":50}',
     {"category": "software", "merchant": "a" * 60, "confidence": 50}),
])
def test_check_response_success(raw, expected):
    assert check_response(raw) == (expected, None)


@pytest.mark.parametrize("desc,cat", [
    ("東京出差 計程車 羽田→飯店", "transport"),   # transport 排在 lodging 前
    ("飯店早餐", "lodging"),
    ("ＴＡＸＩ to airport", "transport"),          # NFKC + 小寫
    ("Uber Eats lunch", "transport"),
    ("Team LUNCH", "meal"),
    ("研發部聚餐", "meal"),
    ("年度 License 續約", "software"),
    ("SaaS subscription", "software"),
    ("影印紙", "office"),
    ("碳粉匣 x2", "office"),
    ("停車費", "other"),
    ("", "other"),
])
def test_fallback_category(desc, cat):
    assert fallback_category(desc) == cat


def test_check_response_lone_surrogate():
    assert check_response('{"category":"meal","merchant":"\\ud800","confidence":1}') == (None, "NOT_JSON")
