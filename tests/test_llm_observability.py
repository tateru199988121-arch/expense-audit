"""EA-03 與 EA-05 測試：LLM_PROVIDER 啟動驗證、錯誤分類不白重試、指數退避與 token／成本／延遲紀錄。"""
import json
from types import SimpleNamespace

import pytest

from conftest import EMPLOYEES, EXPENSES, RATES, assert_error, claim, jsonl, mock_env, out_json, run_cli, write
from expense.claims import check_claim
from expense.classify import categorize_claim
from expense.employees import HEADER as EMP_HEADER, validate_employees
from expense.errors import ExpenseError
from expense.llm import LLMCallError, RealLLM, estimate_cost_usd, make_llm
from expense.rates import HEADER as RATE_HEADER, validate_rates
from expense.readers import read_csv


def _make_valid_claim(**over):
    emps = validate_employees(read_csv(str(EMPLOYEES), EMP_HEADER))
    rates = validate_rates(read_csv(str(RATES), RATE_HEADER))
    c, errs = check_claim(claim(**over), emps, rates)
    assert not errs and c is not None
    return c


# ---------- EA-03：LLM_PROVIDER 啟動階段驗證 ----------

@pytest.mark.parametrize("bad_provider", ["bogus", "gemini", "OpenAI-invalid", " "])
def test_make_llm_rejects_invalid_provider_immediately(bad_provider):
    """需求推導：LLM_PROVIDER 僅支援 openai 或 anthropic，填錯須於啟動時（make_llm）立即拋出 exit code 4。"""
    with pytest.raises(ExpenseError) as exc_info:
        make_llm({"LLM_API_KEY": "k", "LLM_MODEL": "m", "LLM_PROVIDER": bad_provider})
    assert exc_info.value.code == "LLM_CONFIG_MISSING"
    assert exc_info.value.exit_code == 4


def test_make_llm_empty_provider_defaults_to_openai():
    """需求推導：LLM_PROVIDER 未設或空字串時維持預設 openai，不破壞既有設定方式。"""
    llm_missing = make_llm({"LLM_API_KEY": "k", "LLM_MODEL": "gpt-4o-mini"})
    llm_empty = make_llm({"LLM_API_KEY": "k", "LLM_MODEL": "gpt-4o-mini", "LLM_PROVIDER": ""})
    assert isinstance(llm_missing, RealLLM) and llm_missing._provider == "openai"
    assert isinstance(llm_empty, RealLLM) and llm_empty._provider == "openai"


def test_categorize_and_serve_exit_4_on_invalid_provider(tmp_path):
    """需求推導：CLI categorize/serve 傳入無效 LLM_PROVIDER 應在啟動前報錯（exit 4）且不建立輸出檔。"""
    out = tmp_path / "out.jsonl"
    env = {"LLM_API_KEY": "k", "LLM_MODEL": "m", "LLM_PROVIDER": "bogus"}
    p_cat = run_cli(
        "categorize", "--expenses", EXPENSES, "--employees", EMPLOYEES,
        "--rates", RATES, "--out", out, env=env,
    )
    assert_error(p_cat, "LLM_CONFIG_MISSING", 4)
    assert not out.exists()

    p_srv = run_cli(
        "serve", "--port", "18999", "--employees", EMPLOYEES,
        "--rates", RATES, env=env,
    )
    assert_error(p_srv, "LLM_CONFIG_MISSING", 4)


# ---------- EA-05：錯誤分類、指數退避與 token／成本／延遲紀錄 ----------

class _AuthFailLLM:
    model_name = "gpt-4o-mini"

    def __init__(self):
        self.calls = 0

    def complete(self, claim_id, system, user):
        self.calls += 1
        raise LLMCallError("invalid api key", retryable=False, status_code=401, error_type="auth_error")


def test_permanent_auth_error_does_not_retry_three_times():
    """需求推導：401/403 永久認證錯誤重試無意義且浪費配額，應於第 1 次失敗後立即降級 fallback，attempts=1。"""
    c = _make_valid_claim(description="午餐")
    llm = _AuthFailLLM()
    sleeps = []
    row = categorize_claim(c, llm, sleep_fn=sleeps.append, backoff_base=0.5)
    assert llm.calls == 1
    assert row["source"] == "fallback"
    assert row["attempts"] == 1
    assert row["failures"] == ["LLM_ERROR"]
    assert sleeps == []


class _TransientFailLLM:
    model_name = "gpt-4o-mini"

    def __init__(self):
        self.calls = 0

    def complete(self, claim_id, system, user):
        self.calls += 1
        raise LLMCallError("rate limited", retryable=True, status_code=429, error_type="rate_limit")


def test_transient_error_uses_exponential_backoff_with_jitter():
    """需求推導：429/5xx 等暫時性錯誤須在重試間進行指數退避（第 2 次等待 > 第 1 次等待）。"""
    c = _make_valid_claim(description="高鐵")
    llm = _TransientFailLLM()
    sleeps = []
    row = categorize_claim(c, llm, sleep_fn=sleeps.append, backoff_base=0.1, jitter_fn=lambda: 0.01)
    assert llm.calls == 3
    assert row["source"] == "fallback"
    assert row["attempts"] == 3
    assert len(sleeps) == 2
    assert sleeps[0] >= 0.1 and sleeps[1] > sleeps[0]


def test_real_llm_extracts_usage_tokens_cost_and_latency():
    """需求推導：RealLLM 呼叫成功後須擷取 input_tokens、output_tokens、latency_ms 與估算 cost_usd。"""
    llm = RealLLM({"LLM_API_KEY": "k", "LLM_MODEL": "gpt-4o-mini", "LLM_PROVIDER": "openai"})

    fake_resp = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"category":"meal","merchant":"店","confidence":90}'))],
        usage=SimpleNamespace(prompt_tokens=120, completion_tokens=30),
    )
    fake_client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: fake_resp))
    )
    llm._client = fake_client

    text = llm.complete("C0001", "sys", "usr")
    assert '"category":"meal"' in text
    metrics = llm.last_metrics
    assert metrics is not None
    assert metrics.input_tokens == 120
    assert metrics.output_tokens == 30
    assert metrics.latency_ms >= 0.0
    assert metrics.cost_usd is not None and metrics.cost_usd > 0
    assert estimate_cost_usd("gpt-4o-mini", 120, 30) == metrics.cost_usd


def test_real_llm_classifies_401_as_non_retryable():
    """需求推導：RealLLM 捕捉到 401/403 SDK 例外時，應標記 LLMCallError(retryable=False)。"""
    llm = RealLLM({"LLM_API_KEY": "bad", "LLM_MODEL": "gpt-4o-mini", "LLM_PROVIDER": "openai"})

    class _Fake401(Exception):
        status_code = 401

    def _boom(**kw):
        raise _Fake401("Unauthorized")

    llm._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=_boom)))
    with pytest.raises(LLMCallError) as exc_info:
        llm.complete("C0001", "sys", "usr")
    assert exc_info.value.retryable is False
    assert exc_info.value.status_code == 401


def test_categorize_log_option_writes_metrics_jsonl_without_changing_stdout(tmp_path):
    """需求推導：categorize --log <path> 須輸出包含 token／成本／延遲欄位的 JSONL 紀錄，且不改變 stdout JSON 格式。"""
    exp = write(tmp_path / "e.jsonl", jsonl([claim(claim_id="C0001")]))
    mock = write(tmp_path / "m.json", json.dumps({"C0001": ['{"category":"meal","merchant":"店","confidence":90}']}))
    out = tmp_path / "out.jsonl"
    log_file = tmp_path / "metrics.jsonl"

    p = run_cli(
        "categorize", "--expenses", exp, "--employees", EMPLOYEES,
        "--rates", RATES, "--out", out, "--log", log_file, env=mock_env(mock),
    )
    assert p.returncode == 0, p.stderr.decode()
    assert out_json(p) == {"effective": 1, "rejected": 0, "llm": 1, "fallback": 0, "needs_review": 0, "llm_calls": 1}
    lines = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) >= 1
    entry = lines[0]
    assert entry["claim_id"] == "C0001"
    for field in ("model", "attempt", "latency_ms", "input_tokens", "output_tokens", "cost_usd", "outcome"):
        assert field in entry
