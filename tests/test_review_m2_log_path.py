"""PR #1 複審必修 M2 的測試：--log 路徑檢查。"""
import json

from conftest import EMPLOYEES, RATES, claim, jsonl, mock_env, run_cli, write


# ---------- M2：--log 路徑須在呼叫 LLM 前檢查 ----------

def _categorize_with_log(tmp_path, log_arg, out_name="out.jsonl", exp_rows=None):
    exp = write(tmp_path / "expenses.jsonl", jsonl(exp_rows or [claim(claim_id="C0001")]))
    mock = write(tmp_path / "m.json", json.dumps({"C0001": ['{"category":"meal","merchant":"店","confidence":90}']}))
    out = tmp_path / out_name
    p = run_cli("categorize", "--expenses", exp, "--employees", EMPLOYEES, "--rates", RATES,
                "--out", out, "--log", log_arg(exp, out), env=mock_env(mock))
    return p, exp, out


def test_log_same_as_input_is_rejected_and_input_untouched(tmp_path):
    """需求推導（複審 M2）：--log 指到輸入檔須以 OUTPUT_UNWRITABLE（結束碼 1）拒絕，輸入檔內容不變。"""
    original = jsonl([claim(claim_id="C0001")])
    p, exp, out = _categorize_with_log(tmp_path, lambda e, o: e)
    assert p.returncode == 1, p.stderr.decode()
    assert "OUTPUT_UNWRITABLE" in p.stderr.decode()
    assert exp.read_text(encoding="utf-8") == original
    assert not out.exists()


def test_log_same_as_out_is_rejected_and_nothing_written(tmp_path):
    """需求推導（複審 M2）：--log 與 --out 同檔須拒絕（結束碼 1），不得讓日誌蓋掉分類結果。"""
    p, exp, out = _categorize_with_log(tmp_path, lambda e, o: o)
    assert p.returncode == 1, p.stderr.decode()
    assert "OUTPUT_UNWRITABLE" in p.stderr.decode()
    assert not out.exists()


def test_log_in_missing_directory_fails_before_output_and_names_log(tmp_path):
    """需求推導（複審 M2）：--log 的資料夾不存在須在寫出分類檔之前失敗，且錯誤訊息指向日誌路徑而非 --out。"""
    bad = tmp_path / "no-such-dir" / "metrics.jsonl"
    p, exp, out = _categorize_with_log(tmp_path, lambda e, o: bad)
    assert p.returncode == 1, p.stderr.decode()
    err = p.stderr.decode()
    assert "OUTPUT_UNWRITABLE" in err
    assert str(bad) in err
    assert str(out) not in err
    assert not out.exists()
