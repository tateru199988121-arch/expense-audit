"""通用規定 G2–G7、G11：參數、stdout/stderr、JSON 輸出、正規化、讀檔。"""
import hashlib
import json
from decimal import Decimal

import pytest

from conftest import (EMP_HEADER, EMPLOYEES, EXPENSES, RATE_HEADER, RATES, assert_error,
                      claim, jsonl, out_json, run_cli, validate, write)
from expense.jsonout import dumps
from expense.jsonparse import JSONParseError, parse_strict
from expense.text import id_norm, t_norm


# ---------- G5 正規化 ----------

def test_t_norm_nfkc_and_whitespace():
    assert t_norm("　ＡＢＣ　１２３　") == "ABC 123"
    assert t_norm("a\t\n  b") == "a b"
    assert t_norm("　\u0085x ") == "x"
    assert t_norm("碳粉匣　x2") == "碳粉匣 x2"
    assert t_norm("") == ""
    assert t_norm(" 　 ") == ""


def test_t_norm_keeps_non_whitespace_controls():
    # U+001C–U+001F 不是 White_Space（Python 的 isspace 會誤判）
    assert t_norm("\x1fa\x1f") == "\x1fa\x1f"
    # U+200B 不是 White_Space
    assert t_norm("​a") == "​a"


def test_id_norm_upper_ascii_only():
    assert id_norm(" ｃ００１５ ") == "C0015"
    assert id_norm("r-1002 ") == "R-1002"
    assert id_norm("é") == "é"  # 非 ASCII 不轉大寫


# ---------- G4 JSON 輸出 ----------

def test_dumps_compact_utf8_and_escapes():
    assert dumps({"a": 1, "b": [True, False, None], "c": "中文/斜線"}) == \
        '{"a":1,"b":[true,false,null],"c":"中文/斜線"}'
    assert dumps("\"\\\b\t\n\f\r\x01\x1f") == '"\\"\\\\\\b\\t\\n\\f\\r\\u0001\\u001f"'


def test_dumps_keeps_key_order():
    assert dumps({"z": 1, "a": 2}) == '{"z":1,"a":2}'


# ---------- 嚴格 JSON 解析（共用規則 C） ----------

@pytest.mark.parametrize("bad", [
    '{"a":1', '{"a":NaN}', '{"a":Infinity}', '{"a":-Infinity}', '{"a":1,"a":2}',
    '{"x":{"b":1,"b":2}}', b'{"a":"\xff"}', "", "   ",
])
def test_parse_strict_rejects(bad):
    with pytest.raises(JSONParseError):
        parse_strict(bad)


def test_parse_strict_number_types():
    obj = parse_strict('{"i":1,"f":1.0,"e":1e0,"n":null,"t":true}')
    assert type(obj["i"]) is int
    assert isinstance(obj["f"], Decimal) and isinstance(obj["e"], Decimal)
    assert obj["n"] is None and obj["t"] is True
    assert parse_strict(b"[1]") == [1]  # 頂層型別不在這裡檢查


# ---------- G2 參數錯誤 ----------

@pytest.mark.parametrize("args", [
    [],
    ["nope"],
    ["validate"],
    ["validate", "--expenses", EXPENSES, "--employees", EMPLOYEES],
    ["validate", "--expenses", EXPENSES, "--employees", EMPLOYEES, "--rates", RATES, "--bogus", "x"],
    ["validate", "--expenses", EXPENSES, "--expenses", EXPENSES, "--employees", EMPLOYEES, "--rates", RATES],
    ["validate", "--expenses", EXPENSES, "--employees", EMPLOYEES, "--rates"],
    ["validate", "--expenses", EXPENSES, "--employees", EMPLOYEES, "--rates", RATES, "stray"],
    ["validate", "--help"],
    ["serve", "--port", "0", "--employees", EMPLOYEES, "--rates", RATES],
    ["serve", "--port", "65536", "--employees", EMPLOYEES, "--rates", RATES],
    ["serve", "--port", "abc", "--employees", EMPLOYEES, "--rates", RATES],
    ["serve", "--port", "８０８０", "--employees", EMPLOYEES, "--rates", RATES],
    ["serve", "--port", "18080", "--employees", EMPLOYEES, "--rates", RATES, "--host", ""],
    ["audit", "--expenses", EXPENSES, "--employees", EMPLOYEES, "--rates", RATES],
    ["categorize", "--expenses", EXPENSES, "--employees", EMPLOYEES, "--rates", RATES],
])
def test_usage_errors_exit_2(args):
    assert_error(run_cli(*args), "USAGE", 2)


def test_usage_checked_before_files():
    assert_error(run_cli("validate", "--expenses", "/no/such", "--employees", "/no/such"), "USAGE", 2)


# ---------- G9 檔案層級錯誤與檢查順序 ----------

def test_file_not_found(tmp_path):
    assert_error(validate(tmp_path / "missing.jsonl", EMPLOYEES, RATES), "FILE_NOT_FOUND", 1)
    assert_error(validate(EXPENSES, tmp_path / "missing.csv", RATES), "FILE_NOT_FOUND", 1)
    assert_error(validate(EXPENSES, EMPLOYEES, tmp_path / "missing.csv"), "FILE_NOT_FOUND", 1)


def test_files_checked_in_option_order(tmp_path):
    bad_emp = write(tmp_path / "e.csv", "wrong,header\n")
    # expenses 不存在先報；employees 標題錯在 rates 不存在之前
    assert_error(validate(tmp_path / "x", bad_emp, tmp_path / "y"), "FILE_NOT_FOUND", 1)
    assert_error(validate(EXPENSES, bad_emp, tmp_path / "y"), "BAD_HEADER", 1)


def test_directory_is_unreadable(tmp_path):
    assert_error(validate(tmp_path, EMPLOYEES, RATES), "FILE_UNREADABLE", 1)


@pytest.mark.parametrize("content", ["", "\n", "employee_id,name\n", "Employee_id,name,department,tz,active\n",
                                     "employee_id,name,department,tz,active \n"])
def test_employees_bad_header(tmp_path, content):
    emp = write(tmp_path / "e.csv", content)
    assert_error(validate(EXPENSES, emp, RATES), "BAD_HEADER", 1)


def test_rates_bad_header(tmp_path):
    rate = write(tmp_path / "r.csv", "currency,date,twd_per_unit\n")
    assert_error(validate(EXPENSES, EMPLOYEES, rate), "BAD_HEADER", 1)


def test_csv_non_utf8_is_unreadable(tmp_path):
    emp = write(tmp_path / "e.csv", (EMP_HEADER + "\nE001,\xff\n").encode("latin-1"))
    assert_error(validate(EXPENSES, emp, RATES), "FILE_UNREADABLE", 1)
    rate = write(tmp_path / "r.csv", (RATE_HEADER + "\n").encode() + b"USD,2026-10-01,3\xff\n")
    assert_error(validate(EXPENSES, EMPLOYEES, rate), "FILE_UNREADABLE", 1)


# ---------- G6 讀檔：BOM、CRLF、檔尾無換行、空白行 ----------

def test_bom_crlf_no_trailing_newline(tmp_path):
    rec = json.dumps(claim(), ensure_ascii=False)
    exp = write(tmp_path / "x.jsonl", ("﻿" + rec + "\r\n\r\n 　\r\n" + rec.replace("C0001", "C0002")
                                        .replace('"receipt_no": null', '"receipt_no": "Z"')).encode("utf-8"))
    emp = write(tmp_path / "e.csv", ("﻿" + EMP_HEADER + "\r\nE001,陳怡安,業務部,Asia/Taipei,true").encode())
    rate = write(tmp_path / "r.csv", (RATE_HEADER + "\r\n").encode())
    p = validate(exp, emp, rate)
    assert p.returncode == 0, p.stderr.decode()
    o = out_json(p)
    assert o["expenses"] == {"total_lines": 4, "blank_lines": 2, "records": 2, "effective": 2, "rejected": []}
    assert o["employees"] == {"rows": 1, "usable": 1, "rejected": []}
    assert o["rates"] == {"rows": 0, "usable": 0, "rejected": []}


def test_empty_and_blank_only_expenses(tmp_path):
    for content, total, blank in [("", 0, 0), ("\n\n", 2, 2), (" \t", 1, 1)]:
        exp = write(tmp_path / "x.jsonl", content)
        o = out_json(validate(exp, EMPLOYEES, RATES))
        assert o["expenses"] == {"total_lines": total, "blank_lines": blank, "records": 0,
                                 "effective": 0, "rejected": []}


# ---------- G3 / G11 ----------

def test_stdout_only_json_and_reproducible(tmp_path):
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (EXPENSES, EMPLOYEES, RATES)}
    a = validate(EXPENSES, EMPLOYEES, RATES)
    b = validate(EXPENSES, EMPLOYEES, RATES)
    assert a.stdout == b.stdout and a.returncode == b.returncode == 3
    out_json(a)
    after = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (EXPENSES, EMPLOYEES, RATES)}
    assert before == after, "輸入檔不得被修改"
