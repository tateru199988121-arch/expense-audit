# Codex 任務單 NN：<需求名稱>

<!-- 複製成 handoff/codex-task-NN.md 再填。派工：
test -f handoff/codex-task-NN.md && codex exec -C "$PWD" -s workspace-write -o logs/codex-NN.md - < handoff/codex-task-NN.md
（Bash 背景執行，不要寫 &） -->

## 目標需求（照抄題目原文）

<貼上題目原文，含輸出格式、錯誤代碼、結束碼>

## 要讓哪些測試變綠

- `tests/test_xxx.py` 全部
- 其他測試維持全綠：`.venv/bin/python -m pytest -q`

## 可以改／不准改

- 可以改：`<套件>/xxx.py`、`<套件>/cli.py`
- 不准改：`tests/`、題目資料檔、`requirements.txt`、`pytest.ini`
- 只用已安裝的套件（不准 pip install）；**相容 Python 3.9**

## 介面與設計決定（照做）

- 函式簽名：`def xxx(...) -> ...`（已在介面樁裡，不准改簽名）
- 資料格式：
- 模糊地帶的決定：
- 錯誤處理：外部錯誤在介面層轉成自訂例外；不可印 Traceback；stdout 只輸出規定的 JSON，日誌寫 stderr

## 注意

- 你的沙箱不能綁 port：server 測試由 Claude 在外面跑，回報時說明哪些因沙箱無法執行。
- 實作不准依特定 id 或特定內文寫死分支。

## 完成條件

```bash
.venv/bin/python -m pytest -q
```

全綠。一律用 `.venv/bin/python`。

不要 commit，完成後回報改了哪些檔案與測試輸出。
