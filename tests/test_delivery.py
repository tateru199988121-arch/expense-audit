"""交付要求：sample-output 可逐位元組重現、資料檔與題目相同、README 章節、.env.example。"""
import re

import pytest

from conftest import EMPLOYEES, EXPENSES, MOCK, RATES, ROOT, mock_env, run_cli

SAMPLE = ROOT / "sample-output"


@pytest.fixture(scope="module")
def fresh(tmp_path_factory):
    d = tmp_path_factory.mktemp("sample")
    v = run_cli("validate", "--expenses", EXPENSES, "--employees", EMPLOYEES, "--rates", RATES)
    out = d / "categories.jsonl"
    c = run_cli("categorize", "--expenses", EXPENSES, "--employees", EMPLOYEES, "--rates", RATES,
                "--out", out, env=mock_env(MOCK))
    a = run_cli("audit", "--expenses", EXPENSES, "--employees", EMPLOYEES, "--rates", RATES,
                "--categories", out)
    return {"validate.json": v.stdout, "categorize.json": c.stdout, "categories.jsonl": out.read_bytes(),
            "audit.json": a.stdout,
            "exit-codes.txt": "validate {}\ncategorize {}\naudit {}\n".format(
                v.returncode, c.returncode, a.returncode).encode()}


@pytest.mark.parametrize("name", ["validate.json", "categorize.json", "categories.jsonl", "audit.json",
                                  "exit-codes.txt"])
def test_sample_output_reproducible(fresh, name):
    assert (SAMPLE / name).read_bytes() == fresh[name]


def test_exit_codes_values(fresh):
    assert fresh["exit-codes.txt"] == b"validate 3\ncategorize 5\naudit 6\n"


@pytest.mark.parametrize("name", ["expenses.jsonl", "employees.csv", "rates.csv", "mock-llm.json"])
def test_data_files_match_exam(name):
    raw = ROOT / "data" / "raw" / name
    if not raw.exists():
        pytest.skip("data/raw 不在交付包內")
    assert (ROOT / name).read_bytes() == raw.read_bytes()


def test_expenses_line_count():
    raw = EXPENSES.read_bytes()
    assert raw.count(b"\n") == 24 and raw.endswith(b"\n")
    assert raw.split(b"\n")[10] == b""


def test_env_example_names_only():
    lines = [l for l in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
             if l.strip() and not l.startswith("#")]
    names = [l.split("=", 1)[0] for l in lines]
    assert all(l.endswith("=") for l in lines), "值必須留空"
    for n in ("LLM_API_KEY", "LLM_MODEL", "EXPENSE_LLM", "EXPENSE_MOCK_FILE"):
        assert n in names


def test_readme_sections_in_order():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    heads = [h.strip() for h in re.findall(r"^## (.+)$", text, re.M)]
    wanted = ["執行方式", "環境需求", "安裝步驟", "指令範例", "mock 模式", "跑測試", "加分項", "已知限制", "AI 工具"]
    idx = []
    for w in wanted:
        hit = [i for i, h in enumerate(heads) if w in h]
        assert hit, "README 缺少章節：" + w
        idx.append(hit[0])
    assert idx == sorted(idx), heads
    assert heads[0].startswith("1") or "執行方式" in heads[0]
