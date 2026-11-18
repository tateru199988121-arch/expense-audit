"""功能 1：validate。共用規則 A（員工）、B（匯率）、C（申請、跨檔、去重）。"""
import json

import pytest

from conftest import (DROP, EMPLOYEES, EXPENSES, RATES, claim, jsonl, out_json, validate, write,
                      EMP_HEADER)

OFFICIAL_EXPECTED = {
    "expenses": {
        "total_lines": 24, "blank_lines": 1, "records": 23, "effective": 10,
        "rejected": [
            # 時區換日：+08:00 08:00 在洛杉磯是前一天（11/05）→ 早於 spent_on
            {"line": 5, "claim_id": "C0005", "errors": ["SUBMITTED_BEFORE_SPENT"]},
            {"line": 7, "claim_id": "C0007", "errors": ["NO_RATE"]},
            {"line": 13, "claim_id": "C0010", "errors": ["SUPERSEDED"]},
            {"line": 14, "claim_id": "C0011", "errors": ["DUPLICATE_REVISION"]},
            {"line": 15, "claim_id": "C0012", "errors": ["REVISION_CONFLICT"]},
            {"line": 16, "claim_id": "C0013", "errors": ["DUPLICATE_RECEIPT"]},
            {"line": 17, "claim_id": "C0012", "errors": ["REVISION_CONFLICT"]},
            {"line": 18, "claim_id": "C0014", "errors": ["MISSING_FIELD:submitted_at", "TYPE_ERROR:amount"]},
            {"line": 20, "claim_id": "C0016", "errors": ["INACTIVE_EMPLOYEE"]},
            {"line": 21, "claim_id": "C0017", "errors": ["UNKNOWN_EMPLOYEE"]},
            {"line": 22, "claim_id": "C0018", "errors": ["INVALID_FORMAT:submitted_at", "INVALID_FORMAT:currency",
                                                         "OUT_OF_RANGE:amount"]},
            {"line": 23, "claim_id": None, "errors": ["INVALID_JSON"]},
            {"line": 24, "claim_id": "C0003", "errors": ["INVALID_FORMAT:spent_on"]},
        ],
    },
    "employees": {
        "rows": 9, "usable": 5,
        "rejected": [
            {"row": 6, "employee_id": "E005", "errors": ["EMP_INVALID_TZ"]},
            {"row": 8, "employee_id": "E007", "errors": ["EMP_DUPLICATE_ID"]},
            {"row": 9, "employee_id": "E007", "errors": ["EMP_DUPLICATE_ID"]},
            {"row": 10, "employee_id": "E008", "errors": ["EMP_INVALID_ACTIVE"]},
        ],
    },
    "rates": {
        "rows": 6, "usable": 3,
        "rejected": [
            {"row": 3, "errors": ["RATE_DUPLICATE"]},
            {"row": 4, "errors": ["RATE_DUPLICATE"]},
            {"row": 7, "errors": ["RATE_INVALID_VALUE"]},
        ],
    },
}


def test_official_data_exact_output():
    p = validate(EXPENSES, EMPLOYEES, RATES)
    assert p.returncode == 3, p.stderr.decode()
    assert out_json(p) == OFFICIAL_EXPECTED
    # 鍵序逐位元組
    assert p.stdout.startswith(b'{"expenses":{"total_lines":24,"blank_lines":1,"records":23,"effective":10,'
                               b'"rejected":[{"line":5,"claim_id":"C0005","errors":')


def test_all_valid_exit_0(files):
    p = validate(*files([claim()]))
    assert p.returncode == 0
    assert out_json(p)["expenses"]["effective"] == 1


def errs(files, rec, **kw):
    p = validate(*files([rec], **kw))
    o = out_json(p)
    rej = o["expenses"]["rejected"]
    if not rej:
        assert p.returncode == 0
        return []
    assert p.returncode == 3
    return rej[0]["errors"]


# ---------- 單筆階段 ----------

@pytest.mark.parametrize("line", ['{"claim_id":"C0001"', "[1,2]", '"str"', "null", '{"rev":NaN}',
                                  '{"claim_id":"C0001","claim_id":"C0002"}', "1"])
def test_invalid_json_lines(files, line):
    p = validate(*files([line]))
    o = out_json(p)
    assert o["expenses"]["rejected"] == [{"line": 1, "claim_id": None, "errors": ["INVALID_JSON"]}]


def test_non_utf8_line_is_invalid_json(tmp_path, files):
    exp, emp, rate = files([claim()])
    write(exp, b'{"claim_id":"C0002","x":"\xff"}\n' + exp.read_bytes())
    o = out_json(validate(exp, emp, rate))
    assert o["expenses"]["rejected"] == [{"line": 1, "claim_id": None, "errors": ["INVALID_JSON"]}]
    assert o["expenses"]["effective"] == 1


def test_missing_fields_in_field_order(files):
    assert errs(files, {"rev": 1}) == [
        "MISSING_FIELD:claim_id", "MISSING_FIELD:employee_id", "MISSING_FIELD:spent_on",
        "MISSING_FIELD:submitted_at", "MISSING_FIELD:amount", "MISSING_FIELD:currency",
        "MISSING_FIELD:description"]


@pytest.mark.parametrize("field,value", [
    ("claim_id", 1), ("rev", True), ("rev", "1"), ("rev", 1.0), ("rev", None), ("employee_id", None),
    ("amount", 300), ("currency", ["TWD"]), ("description", {"a": 1}), ("receipt_no", 5),
    ("spent_on", None), ("submitted_at", False),
])
def test_type_errors(files, field, value):
    assert errs(files, claim(**{field: value})) == ["TYPE_ERROR:" + field]


def test_rev_exponent_is_type_error(files):
    line = json.dumps(claim(), ensure_ascii=False).replace('"rev": 1', '"rev": 1e0')
    assert errs(files, line) == ["TYPE_ERROR:rev"]


def test_claim_id_reported_value(files):
    p = validate(*files([claim(claim_id=" ｃ１２ "), claim(claim_id=123), claim(claim_id=DROP),
                         claim(claim_id=None)]))
    rej = out_json(p)["expenses"]["rejected"]
    assert [r["claim_id"] for r in rej] == ["C12", 123, None, None]
    assert rej[0]["errors"] == ["INVALID_FORMAT:claim_id"]
    assert rej[1]["errors"] == ["TYPE_ERROR:claim_id"]
    assert rej[2]["errors"] == ["MISSING_FIELD:claim_id"]


@pytest.mark.parametrize("field,value,code", [
    ("claim_id", "C00012", "INVALID_FORMAT"),
    ("claim_id", "C００１", "INVALID_FORMAT"),
    ("claim_id", "C٠٠٠١", "INVALID_FORMAT"),  # 非 ASCII 數字
    ("employee_id", "E01", "INVALID_FORMAT"),
    ("spent_on", "2026-02-29", "INVALID_FORMAT"),
    ("spent_on", "2026/11/02", "INVALID_FORMAT"),
    ("spent_on", "2026-11-2", "INVALID_FORMAT"),
    ("submitted_at", "2026-11-03T09:00:00.5+08:00", "INVALID_FORMAT"),
    ("submitted_at", "2026-11-03t09:00:00Z", "INVALID_FORMAT"),
    ("submitted_at", "2026-11-03T09:00:00z", "INVALID_FORMAT"),
    ("submitted_at", "2026-11-03T24:00:00Z", "INVALID_FORMAT"),
    ("submitted_at", "2026-11-03T09:00:60Z", "INVALID_FORMAT"),
    ("submitted_at", "2026-11-03T09:00:00+14:01", "INVALID_FORMAT"),
    ("submitted_at", "2026-11-03T09:00:00+08:60", "INVALID_FORMAT"),
    ("submitted_at", "2026-11-03T09:00:00+0800", "INVALID_FORMAT"),
    ("amount", "1.234", "INVALID_FORMAT"),
    ("amount", "-5", "INVALID_FORMAT"),
    ("amount", "1e3", "INVALID_FORMAT"),
    ("amount", ".5", "INVALID_FORMAT"),
    ("amount", "", "INVALID_FORMAT"),
    ("currency", "US", "INVALID_FORMAT"),
    ("currency", "US$", "INVALID_FORMAT"),
    ("amount", "0", "OUT_OF_RANGE"),
    ("amount", "0.00", "OUT_OF_RANGE"),
    ("amount", "1000000.01", "OUT_OF_RANGE"),
    ("rev", 0, "OUT_OF_RANGE"),
    ("rev", 1000, "OUT_OF_RANGE"),
    ("rev", -1, "OUT_OF_RANGE"),
    ("description", "", "LENGTH_OUT_OF_RANGE"),
    ("description", "　 ", "LENGTH_OUT_OF_RANGE"),
    ("description", "字" * 201, "LENGTH_OUT_OF_RANGE"),
    ("receipt_no", " ", "LENGTH_OUT_OF_RANGE"),
    ("receipt_no", "R" * 41, "LENGTH_OUT_OF_RANGE"),
])
def test_single_stage_codes(files, field, value, code):
    assert errs(files, claim(**{field: value})) == [code + ":" + field]


@pytest.mark.parametrize("field,value", [
    ("amount", "1000000"), ("amount", "0.01"), ("amount", "１２．５"), ("rev", 999),
    ("description", "字" * 200), ("description", "👨‍👩‍👧" * 40),  # 每個 5 code points → 200
    ("receipt_no", "R" * 40), ("receipt_no", None), ("receipt_no", DROP),
    ("submitted_at", "2026-11-03T09:00:00+14:00"), ("submitted_at", "2026-11-03T09:00:00-14:00"),
    ("spent_on", " 2026-11-02 "), ("currency", " twd "), ("employee_id", "ｅ００１"),
    ("spent_on", "2026-11-02"),
])
def test_single_stage_valid_boundaries(files, field, value):
    assert errs(files, claim(**{field: value})) == []


def test_emoji_length_over_boundary(files):
    assert errs(files, claim(description="👨‍👩‍👧" * 40 + "a")) == ["LENGTH_OUT_OF_RANGE:description"]


def test_error_order_code_then_field(files):
    rec = claim(claim_id=5, rev="x", spent_on="bad", amount="0", description="", currency=DROP)
    assert errs(files, rec) == ["MISSING_FIELD:currency", "TYPE_ERROR:claim_id", "TYPE_ERROR:rev",
                                "INVALID_FORMAT:spent_on", "LENGTH_OUT_OF_RANGE:description",
                                "OUT_OF_RANGE:amount"]


def test_extra_fields_ignored(files):
    assert errs(files, claim(note={"x": [1, 2]}, approved_by="system")) == []


# ---------- 跨檔階段 ----------

def test_cross_file_codes(files):
    assert errs(files, claim(employee_id="E999")) == ["UNKNOWN_EMPLOYEE"]
    assert errs(files, claim(employee_id="E006")) == ["INACTIVE_EMPLOYEE"]
    assert errs(files, claim(currency="GBP")) == ["NO_RATE"]
    # 跨檔代碼全部列出
    assert errs(files, claim(employee_id="E006", currency="GBP",
                             submitted_at="2026-11-01T09:00:00+08:00")) == [
        "INACTIVE_EMPLOYEE", "NO_RATE", "SUBMITTED_BEFORE_SPENT"]
    # UNKNOWN_EMPLOYEE 時不檢查 SUBMITTED_BEFORE_SPENT
    assert errs(files, claim(employee_id="E999", submitted_at="2026-11-01T09:00:00+08:00")) == [
        "UNKNOWN_EMPLOYEE"]


def test_cross_stage_skipped_when_single_stage_fails(files):
    assert errs(files, claim(employee_id="E999", amount="0")) == ["OUT_OF_RANGE:amount"]


def test_rate_lookup_effective_date_boundaries(files):
    rates = ["EUR,2026-11-10,34.70"]
    assert errs(files, claim(currency="EUR", spent_on="2026-11-09", submitted_at="2026-11-12T00:00:00Z"),
                rate_rows=rates) == ["NO_RATE"]
    assert errs(files, claim(currency="EUR", spent_on="2026-11-10", submitted_at="2026-11-12T00:00:00Z"),
                rate_rows=rates) == []
    assert errs(files, claim(currency="EUR", spent_on="2026-11-11", submitted_at="2026-11-12T00:00:00Z"),
                rate_rows=rates) == []
    # TWD 不查表
    assert errs(files, claim(), rate_rows=[]) == []


def test_unusable_rate_rows_not_used(files):
    rates = ["USD,2026-10-01,32.1", "USD,2026-10-01,32.2", "USD,2026-09-01,0"]
    assert errs(files, claim(currency="USD"), rate_rows=rates) == ["NO_RATE"]


@pytest.mark.parametrize("submitted,expected", [
    ("2026-11-01T16:00:00Z", []),                          # 台北 11/02 00:00
    ("2026-11-01T15:59:59Z", ["SUBMITTED_BEFORE_SPENT"]),  # 台北 11/01 23:59
    ("2026-11-02T00:00:00+08:00", []),
    ("2026-11-02T00:30:00+09:00", ["SUBMITTED_BEFORE_SPENT"]),
])
def test_submitted_before_spent_timezone(files, submitted, expected):
    assert errs(files, claim(spent_on="2026-11-02", submitted_at=submitted)) == expected


def test_dst_boundary_los_angeles(files):
    # 2026-11-01 洛杉磯 DST 結束；11/01 07:30Z = 00:30 PDT（11/01）
    assert errs(files, claim(employee_id="E003", spent_on="2026-11-01",
                             submitted_at="2026-11-01T07:30:00Z")) == []
    # 11/02 07:30Z = 11/01 23:30 PST → 早於 11/02
    assert errs(files, claim(employee_id="E003", spent_on="2026-11-02",
                             submitted_at="2026-11-02T07:30:00Z")) == ["SUBMITTED_BEFORE_SPENT"]


# ---------- 去重階段 ----------

def lines_errors(files, rows, **kw):
    o = out_json(validate(*files(rows, **kw)))
    return o["expenses"]["effective"], {r["line"]: r["errors"] for r in o["expenses"]["rejected"]}


def test_superseded_regardless_of_order(files):
    eff, rej = lines_errors(files, [claim(rev=3), claim(rev=1), claim(rev=2)])
    assert eff == 1 and rej == {2: ["SUPERSEDED"], 3: ["SUPERSEDED"]}


def test_invalid_higher_rev_keeps_lower(files):
    eff, rej = lines_errors(files, [claim(rev=1), claim(rev=2, spent_on="2026-11-31")])
    assert eff == 1 and rej == {2: ["INVALID_FORMAT:spent_on"]}


def test_duplicate_revision_normalized_equal(files):
    a = claim(rev=2, amount="2400", submitted_at="2026-11-10T09:00:00Z", description="碳粉匣 x2",
              receipt_no="UK-OF-9")
    b = claim(rev=2, amount="２４００.00", submitted_at="2026-11-10T17:00:00+08:00", description="碳粉匣　x2 ",
              receipt_no=" uk-of-9")
    c = dict(a)
    eff, rej = lines_errors(files, [a, b, c])
    assert eff == 1 and rej == {2: ["DUPLICATE_REVISION"], 3: ["DUPLICATE_REVISION"]}


def test_receipt_missing_equals_null(files):
    eff, rej = lines_errors(files, [claim(receipt_no=None), claim(receipt_no=DROP)])
    assert eff == 1 and rej == {2: ["DUPLICATE_REVISION"]}


def test_revision_conflict_all_rejected(files):
    eff, rej = lines_errors(files, [claim(rev=1), claim(rev=2, amount="1"), claim(rev=2, amount="2"),
                                    claim(rev=2, amount="1")])
    assert eff == 0
    assert rej == {1: ["SUPERSEDED"], 2: ["REVISION_CONFLICT"], 3: ["REVISION_CONFLICT"],
                   4: ["REVISION_CONFLICT"]}


def test_duplicate_receipt_same_employee_only(files):
    rows = [
        claim(claim_id="C0001", receipt_no="R-1"),
        claim(claim_id="C0002", receipt_no="r-1 "),
        claim(claim_id="C0003", employee_id="E002", receipt_no="R-1"),
        claim(claim_id="C0004", receipt_no=None),
        claim(claim_id="C0005", receipt_no=None),
    ]
    eff, rej = lines_errors(files, rows)
    assert eff == 4 and rej == {2: ["DUPLICATE_RECEIPT"]}


def test_duplicate_receipt_uses_line_order_of_effective(files):
    # C0002 rev2 在第 3 行有效；C0001 在第 2 行有效 → 第 3 行重複收據
    rows = [
        claim(claim_id="C0002", rev=1, receipt_no="R-9"),
        claim(claim_id="C0001", receipt_no="R-9"),
        claim(claim_id="C0002", rev=2, receipt_no="R-9"),
    ]
    eff, rej = lines_errors(files, rows)
    assert eff == 1 and rej == {1: ["SUPERSEDED"], 3: ["DUPLICATE_RECEIPT"]}


def test_dedup_only_on_self_valid(files):
    # 無效的高版本不參與版本比較
    rows = [claim(rev=1), claim(rev=5, employee_id="E999")]
    eff, rej = lines_errors(files, rows)
    assert eff == 1 and rej == {2: ["UNKNOWN_EMPLOYEE"]}


# ---------- 員工檔 ----------

def emp_result(files, emp_rows):
    return out_json(validate(*files([], emp_rows=emp_rows)))["employees"]


def test_employee_row_checks(files):
    r = emp_result(files, [
        "E001,陳怡安,業務部,Asia/Taipei,true",
        "E002,a,b,asia/taipei,true",          # 時區區分大小寫
        "E003,a,b,US/Pacific,True",           # Link 名稱 OK；active 區分大小寫
        "x,,  ,UTC+8,yes",
        "E004,too,many,cols,true,extra",
        "E005,\"Lee, Daniel\",研發部,Asia/Singapore,false",
        "Ｅ００６,n,d,UTC,　true　",
        "E006,n,d,UTC,true",
        "bad,n,d,UTC,true",
        "BAD,n,d,UTC,true",
        "E007," + "名" * 51 + ",d,UTC,true",
        "E008," + "名" * 50 + "," + "部" * 31 + ",UTC,true",
    ])
    assert r["rows"] == 12
    assert r["usable"] == 2  # E001、E005
    assert r["rejected"] == [
        {"row": 3, "employee_id": "E002", "errors": ["EMP_INVALID_TZ"]},
        {"row": 4, "employee_id": "E003", "errors": ["EMP_INVALID_ACTIVE"]},
        {"row": 5, "employee_id": "X", "errors": ["EMP_INVALID_ID", "EMP_INVALID_NAME", "EMP_INVALID_DEPARTMENT",
                                                   "EMP_INVALID_TZ", "EMP_INVALID_ACTIVE"]},
        {"row": 6, "employee_id": None, "errors": ["EMP_BAD_ROW"]},
        {"row": 8, "employee_id": "E006", "errors": ["EMP_DUPLICATE_ID"]},
        {"row": 9, "employee_id": "E006", "errors": ["EMP_DUPLICATE_ID"]},
        {"row": 10, "employee_id": "BAD", "errors": ["EMP_INVALID_ID"]},
        {"row": 11, "employee_id": "BAD", "errors": ["EMP_INVALID_ID"]},
        {"row": 12, "employee_id": "E007", "errors": ["EMP_INVALID_NAME"]},
        {"row": 13, "employee_id": "E008", "errors": ["EMP_INVALID_DEPARTMENT"]},
    ]


def test_employee_blank_rows_skipped_but_counted(files, tmp_path):
    exp, emp, rate = files([])
    write(emp, EMP_HEADER + "\n\n \nE001,a,b,UTC,true\nE001\n")
    r = out_json(validate(exp, emp, rate))["employees"]
    assert r == {"rows": 2, "usable": 1, "rejected": [{"row": 5, "employee_id": None, "errors": ["EMP_BAD_ROW"]}]}


def test_duplicate_with_other_errors_still_reported(files):
    r = emp_result(files, ["E001,a,b,Bad/Zone,true", "e001,a,b,UTC,true"])
    assert r["usable"] == 0
    assert r["rejected"] == [
        {"row": 2, "employee_id": "E001", "errors": ["EMP_INVALID_TZ", "EMP_DUPLICATE_ID"]},
        {"row": 3, "employee_id": "E001", "errors": ["EMP_DUPLICATE_ID"]},
    ]


def test_inactive_employee_is_usable(files):
    assert emp_result(files, ["E006,a,b,UTC,false"]) == {"rows": 1, "usable": 1, "rejected": []}


# ---------- 匯率檔 ----------

def test_rate_row_checks(files):
    r = out_json(validate(*files([], rate_rows=[
        "USD,2026-10-01,32.10",
        "twd,2026-10-01,1",
        "US,2026-02-30,abc",
        "JPY,2026-10-01,0.000000",
        "JPY,2026-10-02,1.1234567",
        "ｊｐｙ,2026-10-03,０.５",
        "EUR,2026-11-01",
        "usd ,2026-10-01,9",
        "EUR,2026-11-02,1.",
    ])))["rates"]
    assert r["rows"] == 9 and r["usable"] == 1  # ｊｐｙ 2026-10-03
    assert r["rejected"] == [
        {"row": 2, "errors": ["RATE_DUPLICATE"]},
        {"row": 3, "errors": ["RATE_INVALID_CURRENCY"]},
        {"row": 4, "errors": ["RATE_INVALID_CURRENCY", "RATE_INVALID_DATE", "RATE_INVALID_VALUE"]},
        {"row": 5, "errors": ["RATE_INVALID_VALUE"]},
        {"row": 6, "errors": ["RATE_INVALID_VALUE"]},
        {"row": 8, "errors": ["RATE_BAD_ROW"]},
        {"row": 9, "errors": ["RATE_DUPLICATE"]},
        {"row": 10, "errors": ["RATE_INVALID_VALUE"]},
    ]


def test_rejected_sorted_by_line(files):
    rows = [claim(claim_id="C0002", rev=2), "{", claim(claim_id="C0002", rev=1), claim(employee_id="E999")]
    o = out_json(validate(*files(rows)))
    assert [r["line"] for r in o["expenses"]["rejected"]] == [2, 3, 4]


def test_extreme_dates_do_not_crash(files):
    # 9999-12-31 23:00Z 在台北是 10000 年，超出 datetime 範圍：不得崩潰，當地日期必然不早於 spent_on
    assert errs(files, claim(spent_on="9999-12-31", submitted_at="9999-12-31T23:00:00Z")) == []
    assert errs(files, claim(spent_on="0001-01-01", submitted_at="0001-01-01T00:00:00Z")) == []


@pytest.mark.parametrize("raw,shown", [("1.5", "1.5"), ("1e5", "1e5"), ("-0.0", "-0.0"), ("[2.0]", "[2.0]"),
                                       ('{"a":1.5}', '{"a":1.5}'), ("12", "12")])
def test_non_string_claim_id_echoed_as_original_json(files, raw, shown):
    """驗收問題 1：claim_id 原值存在但不是字串時照填原 JSON 值（浮點數不得讓程式失敗）。"""
    line = json.dumps(claim(), ensure_ascii=False).replace('"claim_id": "C0001"', '"claim_id": ' + raw)
    p = validate(*files([line]))
    assert p.returncode == 3, p.stderr.decode()
    assert ('"rejected":[{"line":1,"claim_id":' + shown + ',"errors":["TYPE_ERROR:claim_id"]}]').encode() in p.stdout


def test_lone_surrogate_is_invalid_json(files):
    """單獨的 surrogate 轉義無法輸出成 UTF-8：整行判為 INVALID_JSON（不得崩潰）。"""
    p = validate(*files(['{"claim_id":"\\ud800","rev":1}', json.dumps(claim(description="a😀"))]))
    o = out_json(p)
    assert o["expenses"]["rejected"] == [{"line": 1, "claim_id": None, "errors": ["INVALID_JSON"]}]
    assert o["expenses"]["effective"] == 1  # 成對的 surrogate（emoji）是合法字元


def test_csv_nul_and_lone_cr_are_data(files):
    r = emp_result(files, ["E001,A\x00,D,Asia/Taipei,true", "E002,A\rB,D,UTC,true"])
    assert r == {"rows": 2, "usable": 2, "rejected": []}
