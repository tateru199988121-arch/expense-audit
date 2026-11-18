"""Audit effective claims using rounded TWD amounts and category limits."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from expense.classify import CATEGORIES
from expense.commands import load_all
from expense.errors import ExpenseError
from expense.formats import CLAIM_ID
from expense.jsonparse import JSONParseError, parse_strict
from expense.readers import open_input
from expense.text import id_norm, is_blank


_SINGLE_LIMITS = {"lodging": 6000, "transport": 5000, "software": 10000,
                  "office": 3000, "other": 2000}
_RULE_ORDER = {"LATE_SUBMISSION": 0, "DAILY_MEAL_LIMIT": 1, "SINGLE_LIMIT": 2}


def load_categories(path):
    """Check whole-file UTF-8 first, then report the first invalid physical line."""
    with open_input(path) as stream:
        try:
            content = stream.read().decode("utf-8", errors="strict")
        except UnicodeError as exc:
            raise ExpenseError("FILE_UNREADABLE", 1,
                               "input is not UTF-8: {}".format(path)) from exc
    if content.startswith("\ufeff"):
        content = content[1:]
    categories = {}
    for number, line in enumerate(content.split("\n"), 1):
        if line.endswith("\r"):
            line = line[:-1]
        if is_blank(line):
            continue
        try:
            obj = parse_strict(line)
            if not isinstance(obj, dict):
                raise ValueError("expected an object")
            claim_id = obj.get("claim_id")
            if not isinstance(claim_id, str):
                raise ValueError("claim_id must be a string")
            claim_id = id_norm(claim_id)
            if not CLAIM_ID.fullmatch(claim_id):
                raise ValueError("invalid claim_id format")
            category = obj.get("category")
            if not isinstance(category, str) or category not in CATEGORIES:
                raise ValueError("invalid category")
            if claim_id in categories:
                raise ValueError("duplicate claim_id")
        except (JSONParseError, ValueError) as exc:
            raise ExpenseError("CATEGORIES_INVALID", 1,
                               "line {}: {}".format(number, exc)) from exc
        categories[claim_id] = category
    return categories


def _days_late(claim):
    try:
        deadline = claim.spent_on + timedelta(days=30)
    except OverflowError:
        return 0
    try:
        local_date = claim.submitted_at.astimezone(ZoneInfo(claim.employee.tz)).date()
    except OverflowError:
        local_date = claim.spent_on
    return max(0, (local_date - deadline).days)


def _violation(rule, employee_id, spent_on, claim_ids, amount_twd,
               limit_twd=None, days_late=None):
    return {"rule": rule, "employee_id": employee_id, "date": spent_on.isoformat(),
            "claim_ids": sorted(claim_ids), "amount_twd": amount_twd,
            "limit_twd": limit_twd, "days_late": days_late}


def build_report(claims, categories):
    departments = {}
    employees = {}
    meals = defaultdict(list)
    violations = []
    total_twd = 0
    effective_ids = set()
    for claim in claims:
        amount_twd = int((claim.amount * claim.rate).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        total_twd += amount_twd
        effective_ids.add(claim.claim_id)
        employee = claim.employee
        department_row = departments.setdefault(employee.department, {
            "department": employee.department, "claims": 0, "total_twd": 0,
        })
        employee_row = employees.setdefault(employee.employee_id, {
            "employee_id": employee.employee_id, "name": employee.name,
            "department": employee.department, "claims": 0, "total_twd": 0, "violations": 0,
        })
        for row in (department_row, employee_row):
            row["claims"] += 1
            row["total_twd"] += amount_twd

        days_late = _days_late(claim)
        if days_late:
            violations.append(_violation("LATE_SUBMISSION", employee.employee_id, claim.spent_on,
                                         [claim.claim_id], amount_twd, days_late=days_late))
        category = categories.get(claim.claim_id, "other")
        if category == "meal":
            meals[(employee.employee_id, claim.spent_on)].append((claim.claim_id, amount_twd))
        elif amount_twd > _SINGLE_LIMITS[category]:
            violations.append(_violation("SINGLE_LIMIT", employee.employee_id, claim.spent_on,
                                         [claim.claim_id], amount_twd, _SINGLE_LIMITS[category]))

    for (employee_id, spent_on), entries in meals.items():
        amount_twd = sum(amount for _, amount in entries)
        if amount_twd > 1500:
            violations.append(_violation("DAILY_MEAL_LIMIT", employee_id, spent_on,
                                         [claim_id for claim_id, _ in entries], amount_twd, 1500))
    violations.sort(key=lambda row: (_RULE_ORDER[row["rule"]], row["employee_id"],
                                     row["date"], row["claim_ids"][0]))
    for violation in violations:
        employees[violation["employee_id"]]["violations"] += 1
    return {
        "claims": len(claims),
        "total_twd": total_twd,
        "by_department": sorted(departments.values(),
                                key=lambda row: (-row["total_twd"], row["department"])),
        "by_employee": [employees[key] for key in sorted(employees)],
        "violations": violations,
        "missing_categories": sorted(effective_ids - categories.keys()),
        "orphan_categories": sorted(categories.keys() - effective_ids),
    }


def run_audit(options):
    categories = {}

    def preflight():
        categories.update(load_categories(options["categories"]))

    validation = load_all(options["expenses"], options["employees"], options["rates"],
                          preflight=preflight)
    validation.close()
    report = build_report(validation.effective, categories)
    return report, 6 if report["violations"] else 0
