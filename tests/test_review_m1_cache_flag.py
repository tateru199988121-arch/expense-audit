"""PR #1 複審必修 M1 的測試：快取命中不得丟掉 needs_review。"""
import io
import json

from conftest import EMPLOYEES, RATES, claim, jsonl, mock_env, out_json, run_cli, write
from expense.cache import ResultCache
from expense.employees import HEADER as EMP_HEADER, validate_employees
from expense.rates import HEADER as RATE_HEADER, validate_rates
from expense.readers import read_csv
from expense.server import App

_CONFLICT_RESPONSE = '{"category":"software","merchant":"高級餐廳","confidence":99}'


class _ConflictLLM:
    model_name = "conflict-test"

    def __init__(self):
        self.calls = 0

    def complete(self, claim_id, system, user):
        self.calls += 1
        return _CONFLICT_RESPONSE


# ---------- M1：快取命中不得丟掉注入防護的 needs_review ----------

def test_cache_hit_keeps_injection_needs_review_flag_in_serve(tmp_path):
    """需求推導（複審 M1）：描述為餐費、LLM 卻判 software（限額較高）時 needs_review 必為 true；
    同一筆第二次命中快取，結果仍須 needs_review=true，且不重複呼叫 LLM。"""
    emps = validate_employees(read_csv(str(EMPLOYEES), EMP_HEADER))
    rates = validate_rates(read_csv(str(RATES), RATE_HEADER))
    llm = _ConflictLLM()
    app = App(emps, rates, llm, cache=ResultCache(str(tmp_path / "c")))
    payload = json.dumps(claim(claim_id="C0001", description="客戶午餐"), ensure_ascii=False).encode("utf-8")
    hdrs = {"Content-Type": "application/json", "Content-Length": str(len(payload))}
    s1, _, b1 = app.handle("POST", "/v1/categorize", hdrs, io.BytesIO(payload).read)
    s2, _, b2 = app.handle("POST", "/v1/categorize", hdrs, io.BytesIO(payload).read)
    assert s1 == 200 and s2 == 200
    assert json.loads(b1)["needs_review"] is True
    assert json.loads(b2)["needs_review"] is True
    assert llm.calls == 1


def test_cache_hit_keeps_injection_needs_review_flag_in_cli(tmp_path):
    """需求推導（複審 M1）：categorize --cache-dir 跑兩次，衝突案例兩次的 needs_review 都須為 true。"""
    exp = write(tmp_path / "e.jsonl", jsonl([claim(claim_id="C0001", description="客戶午餐")]))
    mock = write(tmp_path / "m.json", json.dumps({"C0001": [_CONFLICT_RESPONSE]}))
    cache_dir = tmp_path / "cache"
    for run in range(2):
        out = tmp_path / "out{}.jsonl".format(run)
        p = run_cli("categorize", "--expenses", exp, "--employees", EMPLOYEES, "--rates", RATES,
                    "--out", out, "--cache-dir", cache_dir, env=mock_env(mock))
        assert p.returncode == 0, p.stderr.decode()
        assert out_json(p)["needs_review"] == 1, "run {}".format(run)
        row = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
        assert row["needs_review"] is True
