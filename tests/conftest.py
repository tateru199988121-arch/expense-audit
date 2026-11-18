"""共用工具：用子行程跑 CLI（等同評審的 CMD），不需網路與金鑰。"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
EXPENSES = ROOT / "expenses.jsonl"
EMPLOYEES = ROOT / "employees.csv"
RATES = ROOT / "rates.csv"
MOCK = ROOT / "mock-llm.json"

ERR_LINE = re.compile(r"^ERROR [A-Z_]+: .+$")

EMP_HEADER = "employee_id,name,department,tz,active"
RATE_HEADER = "currency,effective_date,twd_per_unit"


def base_env(extra=None):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("LLM_") and not k.startswith("EXPENSE_")}
    env["PYTHONPATH"] = str(ROOT)
    if extra:
        env.update(extra)
    return env


def run_cli(*args, env=None, cwd=None, timeout=60):
    return subprocess.run(
        [sys.executable, "-m", "expense", *[str(a) for a in args]],
        capture_output=True, env=base_env(env), cwd=cwd or ROOT, timeout=timeout,
    )


def mock_env(mock_path=MOCK):
    return {"EXPENSE_LLM": "mock", "EXPENSE_MOCK_FILE": str(mock_path)}


def out_json(proc):
    """stdout 必須剛好是一個 G4 JSON 物件加一個 LF。"""
    raw = proc.stdout
    assert raw.endswith(b"\n") and raw.count(b"\n") == 1, raw
    text = raw.decode("utf-8")
    assert "\\u" not in text or re.search(r"\\u00[01][0-9a-f]", text), "非 ASCII 不得跳脫"
    obj = json.loads(text)
    assert dumps_g4(obj) + "\n" == text, "必須符合 G4（無空白、鍵序）"
    return obj


def dumps_g4(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def assert_error(proc, code, exit_code):
    """結束碼 1/2/4：stdout 空、stderr 最後一個非空行符合 ERROR <CODE>: ..."""
    assert proc.returncode == exit_code, (proc.returncode, proc.stderr.decode())
    assert proc.stdout == b""
    lines = [l for l in proc.stderr.decode("utf-8", "replace").splitlines() if l.strip()]
    assert lines, "stderr 不得是空的"
    last = lines[-1]
    assert ERR_LINE.match(last), last
    assert last.startswith("ERROR {}: ".format(code)), last
    assert "Traceback" not in proc.stderr.decode("utf-8", "replace")
    return last


def write(path, text, mode="w"):
    path = Path(path)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
    return path


def claim(**over):
    rec = {"claim_id": "C0001", "rev": 1, "employee_id": "E001", "spent_on": "2026-11-02",
           "submitted_at": "2026-11-03T09:00:00+08:00", "amount": "100", "currency": "TWD",
           "description": "午餐", "receipt_no": None}
    for k, v in over.items():
        if v is DROP:
            rec.pop(k, None)
        else:
            rec[k] = v
    return rec


DROP = object()


def jsonl(rows):
    return "".join((r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)) + "\n"
                   for r in rows)


DEFAULT_EMPS = [
    "E001,陳怡安,業務部,Asia/Taipei,true",
    "E002,林柏翰,研發部,Asia/Taipei,true",
    "E003,Sarah Kim,業務部,America/Los_Angeles,true",
    "E006,張雅婷,行政部,Asia/Taipei,false",
]
DEFAULT_RATES = [
    "USD,2026-10-01,32.10",
    "JPY,2026-10-01,0.2150",
    "EUR,2026-11-10,34.70",
]


@pytest.fixture
def files(tmp_path):
    """回傳 make(expenses_rows, emp_rows=None, rate_rows=None) -> (exp, emp, rate) 路徑。"""
    def make(rows, emp_rows=None, rate_rows=None):
        exp = write(tmp_path / "expenses.jsonl", jsonl(rows))
        emp = write(tmp_path / "employees.csv",
                    EMP_HEADER + "\n" + "".join(r + "\n" for r in (DEFAULT_EMPS if emp_rows is None else emp_rows)))
        rate = write(tmp_path / "rates.csv",
                     RATE_HEADER + "\n" + "".join(r + "\n" for r in (DEFAULT_RATES if rate_rows is None else rate_rows)))
        return exp, emp, rate
    return make


def validate(exp, emp, rate, **kw):
    return run_cli("validate", "--expenses", exp, "--employees", emp, "--rates", rate, **kw)
