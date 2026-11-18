"""Employee normalization, validation, and duplicate rejection."""

from collections import Counter
from dataclasses import dataclass
from typing import Dict, List
import zoneinfo

from expense.formats import EMPLOYEE_ID
from expense.text import id_norm, t_norm


# Force case-sensitive names from the installed tzdata package on every OS.
zoneinfo.reset_tzpath(to=[])
_TIMEZONES = zoneinfo.available_timezones()
HEADER = "employee_id,name,department,tz,active"


@dataclass(frozen=True)
class Employee:
    employee_id: str
    name: str
    department: str
    tz: str
    active: bool


@dataclass
class EmployeesResult:
    employees: Dict[str, Employee]
    rows: int
    rejected: List[dict]

    def summary(self):
        return {"rows": self.rows, "usable": len(self.employees), "rejected": self.rejected}


def validate_employees(rows):
    candidates = []
    counts = Counter()
    for number, fields in rows:
        if len(fields) != 5:
            candidates.append((number, None, ["EMP_BAD_ROW"]))
            continue
        employee_id = id_norm(fields[0])
        name, department, tz, active = [t_norm(value) for value in fields[1:]]
        errors = []
        if not EMPLOYEE_ID.fullmatch(employee_id):
            errors.append("EMP_INVALID_ID")
        else:
            counts[employee_id] += 1
        if not 1 <= len(name) <= 50:
            errors.append("EMP_INVALID_NAME")
        if not 1 <= len(department) <= 30:
            errors.append("EMP_INVALID_DEPARTMENT")
        if tz not in _TIMEZONES:
            errors.append("EMP_INVALID_TZ")
        if active not in ("true", "false"):
            errors.append("EMP_INVALID_ACTIVE")
        candidates.append((number, Employee(employee_id, name, department, tz, active == "true"), errors))
    employees = {}
    rejected = []
    for number, employee, errors in candidates:
        employee_id = employee.employee_id if employee is not None else None
        if employee is not None and counts[employee_id] > 1:
            errors.append("EMP_DUPLICATE_ID")
        if errors:
            rejected.append({"row": number, "employee_id": employee_id, "errors": errors})
        else:
            employees[employee_id] = employee
    return EmployeesResult(employees, len(candidates), rejected)
