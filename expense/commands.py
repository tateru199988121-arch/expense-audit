"""Load reusable validated data and build the validate command's report."""

from dataclasses import dataclass
from typing import List

from expense.claims import Claim, check_claim, deduplicate, reported_claim_id
from expense.employees import HEADER as EMPLOYEE_HEADER, EmployeesResult, validate_employees
from expense.jsonparse import JSONParseError, parse_strict
from expense.rates import HEADER as RATE_HEADER, RatesResult, validate_rates
from expense.readers import binary_lines, open_input, read_csv
from expense.text import is_blank


@dataclass
class ValidationResult:
    effective: List[Claim]
    rejected: List[dict]
    total_lines: int
    blank_lines: int
    employees: EmployeesResult
    rates: RatesResult

    @property
    def records(self):
        return self.total_lines - self.blank_lines

    @property
    def exit_code(self):
        return 3 if self.rejected or self.employees.rejected or self.rates.rejected else 0

    def summary(self):
        return {
            "expenses": {"total_lines": self.total_lines, "blank_lines": self.blank_lines,
                         "records": self.records, "effective": len(self.effective),
                         "rejected": self.rejected},
            "employees": self.employees.summary(),
            "rates": self.rates.summary(),
        }


def load_all(expenses_path, employees_path, rates_path, *, preflight=None):
    """Preflight input files in spec order, then run all validation stages.

    Keep expenses open while checking both CSVs so no expense content needs to
    be buffered or reparsed. Each expense line is independently decoded.
    An optional preflight checks command-specific inputs after the CSVs and
    before any record validation.
    """
    with open_input(expenses_path) as stream:
        employee_rows = read_csv(employees_path, EMPLOYEE_HEADER)
        rate_rows = read_csv(rates_path, RATE_HEADER)
        if preflight is not None:
            preflight()
        employees = validate_employees(employee_rows)
        rates = validate_rates(rate_rows)
        candidates = []
        rejected = []
        total_lines = 0
        blank_lines = 0
        for number, raw in binary_lines(stream):
            total_lines = number
            try:
                line = raw.decode("utf-8", errors="strict")
                if is_blank(line):
                    blank_lines += 1
                    continue
                obj = parse_strict(line)
                if not isinstance(obj, dict):
                    raise JSONParseError("expected an object")
            except (UnicodeError, JSONParseError):
                rejected.append({"line": number, "claim_id": None, "errors": ["INVALID_JSON"]})
                continue
            claim, errors = check_claim(obj, employees, rates)
            if errors:
                rejected.append({"line": number, "claim_id": reported_claim_id(obj), "errors": errors})
            else:
                claim.line = number
                candidates.append(claim)
    effective, duplicate_rejections = deduplicate(candidates)
    rejected.extend(duplicate_rejections)
    rejected.sort(key=lambda item: item["line"])
    return ValidationResult(effective, rejected, total_lines, blank_lines, employees, rates)
