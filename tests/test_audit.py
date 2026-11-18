"""功能 3：audit。categories 檔驗證、換匯捨入、三種違規、統計與排序。"""
import json

import pytest

from conftest import (EMPLOYEES, EXPENSES, RATES, ROOT, assert_error, claim, jsonl, out_json, run_cli,
                      write)


def audit(exp, emp, rate, cats):
    return run_cli("audit", "--expenses", exp, "--employees", emp, "--rates", rate, "--categories", cats)


def cats_file(tmp_path, mapping, name="cats.jsonl"):
    return write(tmp_path / name, jsonl([{"claim_id": k, "category": v} for k, v in mapping.items()]))


OFFICIAL_CATS = {"C0001": "meal", "C0002": "meal", "C0003": "transport", "C0004": "transport",
                 "C0006": "lodging", "C0008": "transport", "C0009": "transport", "C0010": "meal",
                 "C0011": "office", "C0015": "transport"}

OFFICIAL_AUDIT = {
    "claims": 10, "total_twd": 16857,
    "by_department": [
        {"department": "業務部", "claims": 4, "total_twd": 9570},
        {"department": "行政部", "claims": 2, "total_twd": 4527},
        {"department": "研發部", "claims": 4, "total_twd": 2760},
    ],
    "by_employee": [
        {"employee_id": "E001", "name": "陳怡安", "department": "業務部", "claims": 3, "total_twd": 3551,
         "violations": 1},
        {"employee_id": "E002", "name": "林柏翰", "department": "研發部", "claims": 4, "total_twd": 2760,
         "violations": 2},
        {"employee_id": "E003", "name": "Sarah Kim", "department": "業務部", "claims": 1, "total_twd": 6019,
         "violations": 1},
        {"employee_id": "E004", "name": "黃詩涵", "department": "行政部", "claims": 2, "total_twd": 4527,
         "violations": 0},
    ],
    "violations": [
        # 10/31 16:30Z = 台北 11/01，期限 10/31 → 晚 1 天（時區換日）
        {"rule": "LATE_SUBMISSION", "employee_id": "E002", "date": "2026-10-01", "claim_ids": ["C0004"],
         "amount_twd": 350, "limit_twd": None, "days_late": 1},
        {"rule": "DAILY_MEAL_LIMIT", "employee_id": "E001", "date": "2026-11-02", "claim_ids": ["C0001", "C0002"],
         "amount_twd": 1680, "limit_twd": 1500, "days_late": None},
        {"rule": "DAILY_MEAL_LIMIT", "employee_id": "E002", "date": "2026-11-06", "claim_ids": ["C0010"],
         "amount_twd": 1800, "limit_twd": 1500, "days_late": None},
        # 187.50 × 32.10 = 6018.75 → 6019 > 6000
        {"rule": "SINGLE_LIMIT", "employee_id": "E003", "date": "2026-11-03", "claim_ids": ["C0006"],
         "amount_twd": 6019, "limit_twd": 6000, "days_late": None},
    ],
    "missing_categories": [], "orphan_categories": [],
}


def test_official_exact(tmp_path):
    cats = cats_file(tmp_path, OFFICIAL_CATS)
    p = audit(EXPENSES, EMPLOYEES, RATES, cats)
    assert p.returncode == 6, p.stderr.decode()
    assert out_json(p) == OFFICIAL_AUDIT
    assert p.stdout.startswith(b'{"claims":10,"total_twd":16857,"by_department":[{"department":"\xe6')


def test_official_with_categorize_output(tmp_path):
    """sample-output 的流程：categorize 輸出檔直接餵給 audit。"""
    from conftest import mock_env
    out = tmp_path / "c.jsonl"
    run_cli("categorize", "--expenses", EXPENSES, "--employees", EMPLOYEES, "--rates", RATES, "--out", out,
            env=mock_env())
    p = audit(EXPENSES, EMPLOYEES, RATES, out)
    assert p.returncode == 6 and out_json(p) == OFFICIAL_AUDIT


def run_case(files, tmp_path, rows, cats, rate_rows=None):
    exp, emp, rate = files(rows, rate_rows=rate_rows)
    p = audit(exp, emp, rate, cats_file(tmp_path, cats))
    return p, out_json(p)


def test_no_violation_exit_0(files, tmp_path):
    p, o = run_case(files, tmp_path, [claim(amount="100")], {"C0001": "meal"})
    assert p.returncode == 0
    assert o == {"claims": 1, "total_twd": 100,
                 "by_department": [{"department": "業務部", "claims": 1, "total_twd": 100}],
                 "by_employee": [{"employee_id": "E001", "name": "陳怡安", "department": "業務部", "claims": 1,
                                  "total_twd": 100, "violations": 0}],
                 "violations": [], "missing_categories": [], "orphan_categories": []}


def test_zero_effective(files, tmp_path):
    p, o = run_case(files, tmp_path, [], {})
    assert p.returncode == 0
    assert o == {"claims": 0, "total_twd": 0, "by_department": [], "by_employee": [], "violations": [],
                 "missing_categories": [], "orphan_categories": []}


@pytest.mark.parametrize("amount,rate,twd", [
    ("1", "2.5", 3), ("1.4", "2.5", 4), ("1.39", "2.5", 3), ("0.01", "0.5", 0), ("0.01", "50", 1),
    ("8700", "0.2150", 1871), ("61.30", "34.70", 2127), ("3", "0.166667", 1), ("1", "0.5", 1),
])
def test_rounding_half_up(files, tmp_path, amount, rate, twd):
    p, o = run_case(files, tmp_path, [claim(amount=amount, currency="USD")], {"C0001": "meal"},
                    rate_rows=["USD,2026-01-01," + rate])
    assert o["total_twd"] == twd


def test_rate_picks_latest_effective_not_after_spent(files, tmp_path):
    rates = ["USD,2026-10-01,30", "USD,2026-11-02,40", "USD,2026-11-03,50"]
    p, o = run_case(files, tmp_path, [claim(amount="1", currency="USD", spent_on="2026-11-02")],
                    {"C0001": "meal"}, rate_rows=rates)
    assert o["total_twd"] == 40


@pytest.mark.parametrize("submitted,days_late", [
    ("2026-12-01T23:59:59+08:00", None),   # 剛好等於期限
    ("2026-12-01T15:59:59Z", None),        # 台北 12/01 23:59:59
    ("2026-12-01T16:00:00Z", 1),           # 台北 12/02 → 晚 1 天
    ("2026-12-02T00:00:00+08:00", 1),
    ("2026-12-11T10:00:00+08:00", 10),
])
def test_late_submission_boundaries(files, tmp_path, submitted, days_late):
    p, o = run_case(files, tmp_path, [claim(spent_on="2026-11-01", submitted_at=submitted)], {"C0001": "meal"})
    late = [v for v in o["violations"] if v["rule"] == "LATE_SUBMISSION"]
    if days_late is None:
        assert late == [] and p.returncode == 0
    else:
        assert p.returncode == 6
        assert late == [{"rule": "LATE_SUBMISSION", "employee_id": "E001", "date": "2026-11-01",
                         "claim_ids": ["C0001"], "amount_twd": 100, "limit_twd": None, "days_late": days_late}]


def test_late_submission_leap_year_month_end(files, tmp_path):
    # 2028 閏年：01-30 + 30 天 = 02-29
    rows = [claim(spent_on="2028-01-30", submitted_at="2028-02-29T12:00:00+08:00"),
            claim(claim_id="C0002", spent_on="2028-01-30", submitted_at="2028-03-01T12:00:00+08:00")]
    p, o = run_case(files, tmp_path, rows, {"C0001": "meal", "C0002": "meal"})
    late = [v for v in o["violations"] if v["rule"] == "LATE_SUBMISSION"]
    assert [(v["claim_ids"], v["days_late"]) for v in late] == [(["C0002"], 1)]


def test_late_uses_employee_timezone(files, tmp_path):
    # E003 洛杉磯：12/02 07:30Z = 12/01 23:30 PST → 不算晚
    p, o = run_case(files, tmp_path, [claim(employee_id="E003", spent_on="2026-11-01",
                                            submitted_at="2026-12-02T07:30:00Z")], {"C0001": "meal"})
    assert o["violations"] == []


def test_daily_meal_limit_exact(files, tmp_path):
    rows = [
        claim(claim_id="C0003", amount="1000", receipt_no="a"),
        claim(claim_id="C0001", amount="501", receipt_no="b"),
        claim(claim_id="C0002", amount="9999", receipt_no="c"),
        claim(claim_id="C0004", amount="1500", spent_on="2026-11-01", receipt_no="d"),
        claim(claim_id="C0005", amount="1501", employee_id="E002", receipt_no="e"),
    ]
    cats = {"C0001": "meal", "C0002": "transport", "C0003": "meal", "C0004": "meal", "C0005": "meal"}
    p, o = run_case(files, tmp_path, rows, cats)
    assert [v for v in o["violations"] if v["rule"] == "DAILY_MEAL_LIMIT"] == [
        {"rule": "DAILY_MEAL_LIMIT", "employee_id": "E001", "date": "2026-11-02", "claim_ids": ["C0001", "C0003"],
         "amount_twd": 1501, "limit_twd": 1500, "days_late": None},
        {"rule": "DAILY_MEAL_LIMIT", "employee_id": "E002", "date": "2026-11-02", "claim_ids": ["C0005"],
         "amount_twd": 1501, "limit_twd": 1500, "days_late": None},
    ]


@pytest.mark.parametrize("cat,limit", [("lodging", 6000), ("transport", 5000), ("software", 10000),
                                       ("office", 3000), ("other", 2000)])
def test_single_limit_boundaries(files, tmp_path, cat, limit):
    rows = [claim(claim_id="C0001", amount=str(limit), receipt_no="a"),
            claim(claim_id="C0002", amount=str(limit + 1), receipt_no="b")]
    p, o = run_case(files, tmp_path, rows, {"C0001": cat, "C0002": cat})
    assert p.returncode == 6
    assert o["violations"] == [
        {"rule": "SINGLE_LIMIT", "employee_id": "E001", "date": "2026-11-02", "claim_ids": ["C0002"],
         "amount_twd": limit + 1, "limit_twd": limit, "days_late": None}]


def test_meal_has_no_single_limit_but_daily(files, tmp_path):
    p, o = run_case(files, tmp_path, [claim(amount="99999")], {"C0001": "meal"})
    assert [v["rule"] for v in o["violations"]] == ["DAILY_MEAL_LIMIT"]


def test_missing_category_is_other_and_orphans(files, tmp_path):
    rows = [claim(claim_id="C0002", amount="2001", receipt_no="a"), claim(claim_id="C0001", receipt_no="b"),
            claim(claim_id="C0009", employee_id="E999", receipt_no="c")]
    cats = {"C0001": "meal", "C0009": "meal", "C0005": "office"}
    p, o = run_case(files, tmp_path, rows, cats)
    assert o["missing_categories"] == ["C0002"]
    assert o["orphan_categories"] == ["C0005", "C0009"]
    assert o["violations"] == [
        {"rule": "SINGLE_LIMIT", "employee_id": "E001", "date": "2026-11-02", "claim_ids": ["C0002"],
         "amount_twd": 2001, "limit_twd": 2000, "days_late": None}]


def test_categories_claim_id_normalized(files, tmp_path):
    exp, emp, rate = files([claim(amount="2001")])
    cats = write(tmp_path / "c.jsonl", jsonl([{"claim_id": " ｃ０００１ ", "category": "software", "x": 1}]))
    o = out_json(audit(exp, emp, rate, cats))
    assert o["violations"] == [] and o["missing_categories"] == []


def test_sorting_departments_employees_violations(files, tmp_path):
    emps = ["E001,甲,B部,Asia/Taipei,true", "E002,乙,A部,Asia/Taipei,true", "E003,丙,C部,Asia/Taipei,true"]
    rows = [
        claim(claim_id="C0001", employee_id="E003", amount="100", receipt_no="1"),
        claim(claim_id="C0002", employee_id="E001", amount="3001", spent_on="2026-11-05",
              submitted_at="2026-12-20T00:00:00+08:00", receipt_no="2"),
        claim(claim_id="C0003", employee_id="E002", amount="3001", receipt_no="3"),
        claim(claim_id="C0004", employee_id="E001", amount="3001", spent_on="2026-11-01", receipt_no="4"),
        claim(claim_id="C0005", employee_id="E002", amount="2000", spent_on="2026-10-01",
              submitted_at="2026-12-01T00:00:00+08:00", receipt_no="5"),
    ]
    exp, emp, rate = files(rows, emp_rows=emps)
    cats = cats_file(tmp_path, {"C0001": "office", "C0002": "office", "C0003": "office", "C0004": "office",
                                "C0005": "meal"})
    o = out_json(audit(exp, emp, rate, cats))
    assert o["by_department"] == [
        {"department": "B部", "claims": 2, "total_twd": 6002},
        {"department": "A部", "claims": 2, "total_twd": 5001},
        {"department": "C部", "claims": 1, "total_twd": 100},
    ]
    assert [e["employee_id"] for e in o["by_employee"]] == ["E001", "E002", "E003"]
    assert [(v["rule"], v["employee_id"], v["date"], v["claim_ids"][0]) for v in o["violations"]] == [
        ("LATE_SUBMISSION", "E001", "2026-11-05", "C0002"),
        ("LATE_SUBMISSION", "E002", "2026-10-01", "C0005"),
        ("DAILY_MEAL_LIMIT", "E002", "2026-10-01", "C0005"),
        ("SINGLE_LIMIT", "E001", "2026-11-01", "C0004"),
        ("SINGLE_LIMIT", "E001", "2026-11-05", "C0002"),
        ("SINGLE_LIMIT", "E002", "2026-11-02", "C0003"),
    ]
    assert [e["violations"] for e in o["by_employee"]] == [3, 3, 0]


def test_department_tie_by_code_point(files, tmp_path):
    emps = ["E001,甲,B部,Asia/Taipei,true", "E002,乙,A部,Asia/Taipei,true"]
    rows = [claim(claim_id="C0001", employee_id="E001", receipt_no="1"),
            claim(claim_id="C0002", employee_id="E002", receipt_no="2")]
    exp, emp, rate = files(rows, emp_rows=emps)
    o = out_json(audit(exp, emp, rate, cats_file(tmp_path, {"C0001": "meal", "C0002": "meal"})))
    assert [d["department"] for d in o["by_department"]] == ["A部", "B部"]


# ---------- categories 檔錯誤 ----------

@pytest.mark.parametrize("lines,bad_line", [
    (['{"claim_id":"C0001","category":"meal"}', "not json"], 2),
    (['{"claim_id":"C0001","category":"meal"}', "", '[1]'], 3),
    (['{"category":"meal"}'], 1),
    (['{"claim_id":1,"category":"meal"}'], 1),
    (['{"claim_id":"C01","category":"meal"}'], 1),
    (['{"claim_id":"C0001"}'], 1),
    (['{"claim_id":"C0001","category":"Meal"}'], 1),
    (['{"claim_id":"C0001","category":"approved"}'], 1),
    (['{"claim_id":"C0001","category":"meal","category":"meal"}'], 1),
    (['{"claim_id":"C0001","category":"meal"}', '{"claim_id":"C0002","category":"meal"}',
      '{"claim_id":"c0001 ","category":"office"}', "bad"], 3),
])
def test_categories_invalid(tmp_path, lines, bad_line):
    cats = write(tmp_path / "c.jsonl", "".join(l + "\n" for l in lines))
    last = assert_error(audit(EXPENSES, EMPLOYEES, RATES, cats), "CATEGORIES_INVALID", 1)
    assert "line {}".format(bad_line) in last
    assert "line {}".format(bad_line + 1) not in last


def test_categories_file_errors(tmp_path):
    assert_error(audit(EXPENSES, EMPLOYEES, RATES, tmp_path / "nope.jsonl"), "FILE_NOT_FOUND", 1)
    bad = write(tmp_path / "c.jsonl", b'{"claim_id":"C0001","category":"meal"}\n\xff\n')
    assert_error(audit(EXPENSES, EMPLOYEES, RATES, bad), "FILE_UNREADABLE", 1)
    # 輸入檔依選項順序：rates 錯誤先於 categories
    assert_error(audit(EXPENSES, EMPLOYEES, tmp_path / "no-rates.csv", tmp_path / "nope.jsonl"),
                 "FILE_NOT_FOUND", 1)
    badrates = write(tmp_path / "r.csv", "x\n")
    assert_error(audit(EXPENSES, EMPLOYEES, badrates, tmp_path / "nope.jsonl"), "BAD_HEADER", 1)


def test_categories_bom_crlf_blank(tmp_path):
    cats = write(tmp_path / "c.jsonl", ("﻿" + "\r\n".join(
        json.dumps({"claim_id": k, "category": v}) for k, v in OFFICIAL_CATS.items()) + "\r\n\r\n  \r\n").encode())
    p = audit(EXPENSES, EMPLOYEES, RATES, cats)
    assert p.returncode == 6 and out_json(p) == OFFICIAL_AUDIT


def test_empty_categories_file(tmp_path):
    cats = write(tmp_path / "c.jsonl", "")
    o = out_json(audit(EXPENSES, EMPLOYEES, RATES, cats))
    assert o["missing_categories"] == sorted(OFFICIAL_CATS)


def test_extreme_dates_do_not_crash(files, tmp_path):
    # spent_on + 30 天超出 datetime 範圍：期限視為無限遠，不違規
    p, o = run_case(files, tmp_path, [claim(spent_on="9999-12-31", submitted_at="9999-12-31T23:00:00Z")],
                    {"C0001": "meal"})
    assert p.returncode == 0 and o["violations"] == []
