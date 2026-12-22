"""EA-04、EA-07、EA-09 測試：開發檔清理、生產級 CI／Docker／相依分離、serve ResultCache 與 ADR 文件。"""
import io
import json
import re

from conftest import EMPLOYEES, RATES, ROOT, claim
from expense.args import parse_args
from expense.cache import ResultCache
from expense.employees import HEADER as EMP_HEADER, validate_employees
from expense.rates import HEADER as RATE_HEADER, validate_rates
from expense.readers import read_csv
from expense.server import App


# ---------- EA-04：清理非公開開發檔與重複副本 ----------

def test_repo_excludes_internal_exam_and_dev_artifacts():
    """需求推導：公開版控不得包含開發期紀錄與重複資料副本，且 .gitignore 須防止再次入庫。"""
    forbidden = [
        ROOT / "CLAUDE.md",
        ROOT / "todo.md",
        ROOT / "handoff",
        ROOT / "logs",
        ROOT / "templates",
        ROOT / "data" / "raw",
    ]
    for path in forbidden:
        assert not path.exists(), f"非公開開發檔仍存在：{path}"
    assert not list(ROOT.glob("檢討-*.md")), "檢討檔仍存在"

    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    for pattern in ("logs/", "handoff/", "CLAUDE.md", "todo.md", "檢討-*.md"):
        assert pattern in gitignore, f".gitignore 缺少 {pattern}"


# ---------- EA-07：Python 3.12+、相依分離、Dockerfile、CI ----------

def test_requirements_splits_runtime_and_dev_dependencies():
    """需求推導：requirements.txt 只含執行期相依；測試與 lint 工具拆至 requirements-dev.txt。"""
    runtime = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    for dev_pkg in ("pytest", "python-dotenv", "ruff", "mypy"):
        assert not re.search(rf"^{dev_pkg}\b", runtime, re.M | re.I), f"runtime 混入 {dev_pkg}"

    dev_file = ROOT / "requirements-dev.txt"
    assert dev_file.is_file(), "缺少 requirements-dev.txt"
    dev = dev_file.read_text(encoding="utf-8")
    for pkg in ("pytest", "pytest-cov", "ruff", "mypy", "python-dotenv"):
        assert pkg in dev, f"requirements-dev.txt 缺少 {pkg}"


def test_dockerfile_uses_python_312_non_root_and_healthcheck():
    """安全與維護原則：Dockerfile 須使用未 EOL 的 Python 3.12+、非 root USER 與 HEALTHCHECK。"""
    df = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^FROM\s+python:3\.1[2-9]", df, re.M), "Dockerfile 未升級至 Python 3.12+"
    assert re.search(r"^USER\s+(?!root\b)\S+", df, re.M), "Dockerfile 缺少非 root USER"
    assert re.search(r"^HEALTHCHECK\b", df, re.M), "Dockerfile 缺少 HEALTHCHECK"


def test_ci_workflow_checks_python_312_lint_types_coverage_and_docker():
    """工程標準：CI 須以 Python 3.12+ 執行 ruff、mypy、pytest-cov 與 docker build。"""
    ci = (ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
    assert '"3.12"' in ci or "'3.12'" in ci or "3.12" in ci
    assert "3.9" not in ci
    assert "ruff" in ci
    assert "mypy" in ci
    assert "--cov" in ci
    assert "docker build" in ci


# ---------- EA-09：serve 整合 ResultCache、ADR 與 README 整理 ----------

class _CountingLLM:
    model_name = "counting-test"

    def __init__(self):
        self.calls = 0

    def complete(self, claim_id, system, user):
        self.calls += 1
        return '{"category":"meal","merchant":"測試店","confidence":91}'


def test_serve_app_uses_optional_result_cache(tmp_path):
    """需求推導：serve 掛載 ResultCache 後，相同有效申請第二次請求（即使無冪等鍵）須命中快取且不重複呼叫 LLM。"""
    emps = validate_employees(read_csv(str(EMPLOYEES), EMP_HEADER))
    rates = validate_rates(read_csv(str(RATES), RATE_HEADER))
    llm = _CountingLLM()
    cache = ResultCache(str(tmp_path / "srv-cache"))
    app = App(emps, rates, llm, cache=cache)

    payload = json.dumps(claim(claim_id="C0001", description="客戶午餐"), ensure_ascii=False).encode("utf-8")
    hdrs = {"Content-Type": "application/json", "Content-Length": str(len(payload))}
    s1, _, b1 = app.handle("POST", "/v1/categorize", hdrs, io.BytesIO(payload).read)
    s2, _, b2 = app.handle("POST", "/v1/categorize", hdrs, io.BytesIO(payload).read)

    assert s1 == 200 and s2 == 200
    assert b1 == b2
    assert llm.calls == 1


def test_serve_args_accepts_optional_cache_dir(tmp_path):
    """需求推導：CLI serve 子指令須支援 --cache-dir 選用參數。"""
    cmd, opts = parse_args([
        "serve", "--port", "18080", "--employees", str(EMPLOYEES),
        "--rates", str(RATES), "--cache-dir", str(tmp_path),
    ])
    assert cmd == "serve"
    assert opts["cache-dir"] == str(tmp_path)


def test_adr_docs_exist_and_readme_cleaned():
    """需求推導：專案須提供 docs/adr/ 關鍵架構決策紀錄，且 README 移除交件原文割裂標記並揭露生產限制。"""
    adr_dir = ROOT / "docs" / "adr"
    assert adr_dir.is_dir(), "缺少 docs/adr/"
    adrs = sorted(adr_dir.glob("*.md"))
    assert len(adrs) >= 3, f"ADR 數量不足：{adrs}"

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "以下是交件時的原始 README" not in readme
    assert "EXPENSE_API_TOKEN" in readme
    assert "docs/adr/" in readme
