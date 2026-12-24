"""PR #1 複審必修 M3 的測試：README 不得無說明地宣稱 100%。"""
import re

from conftest import ROOT


# ---------- M3：README 不得無說明地宣稱 100% ----------

def test_readme_does_not_claim_unqualified_100_percent_interception():
    """需求推導（複審 M3）：評測為離線模擬（未呼叫真實模型），README 含「100%」的每一行都須同行或相鄰行標明模擬，
    且須明講真實模型尚未量測。"""
    lines = (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        if "100%" in line:
            window = " ".join(lines[max(0, index - 1):index + 2])
            assert re.search(r"模擬|simulated", window), "未說明模擬：{!r}".format(line)
    text = "\n".join(lines)
    assert "未呼叫真實模型" in text
    assert "尚未量測" in text
