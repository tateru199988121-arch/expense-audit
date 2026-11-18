"""Single-record and cross-file validation, followed by batch deduplication."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Optional
from zoneinfo import ZoneInfo

from expense.employees import Employee, EmployeesResult
from expense.formats import AMOUNT, CLAIM_ID, CURRENCY, EMPLOYEE_ID, parse_date, parse_timestamp
from expense.text import id_norm, t_norm


FIELDS = ("claim_id", "rev", "employee_id", "spent_on", "submitted_at", "amount",
          "currency", "description", "receipt_no")
_ERROR_ORDER = ("INVALID_JSON", "MISSING_FIELD", "TYPE_ERROR", "INVALID_FORMAT",
                "LENGTH_OUT_OF_RANGE", "OUT_OF_RANGE", "UNKNOWN_EMPLOYEE",
                "INACTIVE_EMPLOYEE", "NO_RATE", "SUBMITTED_BEFORE_SPENT", "SUPERSEDED",
                "DUPLICATE_REVISION", "REVISION_CONFLICT", "DUPLICATE_RECEIPT")
_ID_FIELDS = {"claim_id", "employee_id", "currency", "receipt_no"}
_PATTERNS = {"claim_id": CLAIM_ID, "employee_id": EMPLOYEE_ID,
             "amount": AMOUNT, "currency": CURRENCY}


@dataclass
class Claim:
    claim_id: str
    rev: int
    employee_id: str
    spent_on: date
    submitted_at: datetime
    amount: Decimal
    currency: str
    description: str
    receipt_no: Optional[str]
    employee: Employee
    rate: Decimal
    amount_text: str
    submitted_at_text: str
    line: int = 0

    def content_key(self):
        return tuple(getattr(self, field) for field in FIELDS)


def _error_key(error):
    code, _, field = error.partition(":")
    return _ERROR_ORDER.index(code), FIELDS.index(field) if field else -1


def reported_claim_id(obj):
    value = obj.get("claim_id")
    return id_norm(value) if isinstance(value, str) else value


def check_claim(obj, employees, rates):
    """Return (Claim or None, ordered errors); do not perform batch deduplication.

    employees accepts either EmployeesResult or its usable employee dictionary.
    rates is a RatesResult providing lookup(currency, date).
    """
    if not isinstance(obj, dict):
        return None, ["INVALID_JSON"]
    values = {}
    errors = []
    for field in FIELDS:
        if field == "receipt_no" and obj.get(field) is None:
            values[field] = None
            continue
        if field not in obj:
            errors.append("MISSING_FIELD:" + field)
            continue
        value = obj[field]
        if (field == "rev" and type(value) is not int) or (field != "rev" and not isinstance(value, str)):
            errors.append("TYPE_ERROR:" + field)
            continue
        if field == "rev":
            values[field] = value
            if not 1 <= value <= 999:
                errors.append("OUT_OF_RANGE:" + field)
            continue
        value = id_norm(value) if field in _ID_FIELDS else t_norm(value)
        values[field] = value
        if field in _PATTERNS and not _PATTERNS[field].fullmatch(value):
            errors.append("INVALID_FORMAT:" + field)
        elif field == "spent_on":
            values[field] = parse_date(value)
            if values[field] is None:
                errors.append("INVALID_FORMAT:" + field)
        elif field == "submitted_at":
            values["submitted_at_text"] = value
            values[field] = parse_timestamp(value)
            if values[field] is None:
                errors.append("INVALID_FORMAT:" + field)
        elif field in ("description", "receipt_no"):
            maximum = 200 if field == "description" else 40
            if not 1 <= len(value) <= maximum:
                errors.append("LENGTH_OUT_OF_RANGE:" + field)
        elif field == "amount":
            values["amount_text"] = value
            values[field] = Decimal(value)
            if not 0 < values[field] <= 1000000:
                errors.append("OUT_OF_RANGE:" + field)
    if errors:
        return None, sorted(errors, key=_error_key)

    employee_map = employees.employees if isinstance(employees, EmployeesResult) else employees
    employee = employee_map.get(values["employee_id"])
    if employee is None:
        errors.append("UNKNOWN_EMPLOYEE")
    elif not employee.active:
        errors.append("INACTIVE_EMPLOYEE")
    rate = rates.lookup(values["currency"], values["spent_on"])
    if rate is None:
        errors.append("NO_RATE")
    if employee is not None:
        try:
            local_date = values["submitted_at"].astimezone(ZoneInfo(employee.tz)).date()
        except OverflowError:
            # A zone offset can cross Python's year 1/9999 boundary. Clamping
            # preserves the comparison against every representable spent_on.
            local_date = date.min if values["submitted_at"].year == 1 else date.max
        if local_date < values["spent_on"]:
            errors.append("SUBMITTED_BEFORE_SPENT")
    if errors:
        return None, errors
    return Claim(employee=employee, rate=rate, **values), []


def deduplicate(claims):
    """Return effective claims in line order and rejected batch records."""
    groups = defaultdict(list)
    for claim in claims:
        groups[claim.claim_id].append(claim)
    rejected = []

    def reject(claim, code):
        rejected.append({"line": claim.line, "claim_id": claim.claim_id, "errors": [code]})

    version_winners = []
    for group in groups.values():
        highest = max(claim.rev for claim in group)
        latest = []
        for claim in group:
            if claim.rev < highest:
                reject(claim, "SUPERSEDED")
            else:
                latest.append(claim)
        latest.sort(key=lambda claim: claim.line)
        if any(claim.content_key() != latest[0].content_key() for claim in latest[1:]):
            for claim in latest:
                reject(claim, "REVISION_CONFLICT")
        else:
            version_winners.append(latest[0])
            for claim in latest[1:]:
                reject(claim, "DUPLICATE_REVISION")
    effective = []
    receipts = set()
    for claim in sorted(version_winners, key=lambda claim: claim.line):
        key = (claim.employee_id, claim.receipt_no)
        if claim.receipt_no is not None and key in receipts:
            reject(claim, "DUPLICATE_RECEIPT")
        else:
            effective.append(claim)
            if claim.receipt_no is not None:
                receipts.add(key)
    return effective, sorted(rejected, key=lambda item: item["line"])
