已完成實作，未 commit。變更檔案：

- [audit.py](/Users/tateru/Desktop/光寶/expense/audit.py)：新增分類檔驗證、換匯、違規判定與統計。
- [cli.py](/Users/tateru/Desktop/光寶/expense/cli.py)、[commands.py](/Users/tateru/Desktop/光寶/expense/commands.py)：接線與輸入預檢。
- [claims.py](/Users/tateru/Desktop/光寶/expense/claims.py)：日期溢位處理。
- [llm.py](/Users/tateru/Desktop/光寶/expense/llm.py)：空字串設定修正。
- [categorize_cmd.py](/Users/tateru/Desktop/光寶/expense/categorize_cmd.py)：輸出權限修正。

`audit` 與 `validate` 測試：`146 passed`。

指定完整指令：
```text
.venv/bin/python -m pytest -q --ignore=tests/test_serve.py
5 failed, 271 passed, 1 deselected in 13.25s
```

五個失敗全因缺少 `sample-output/` 的交付檔，內容已產生於[暫存目錄](/private/tmp/expense-task03-sample-6wyt538s)。

是否允許新增這五份交付檔並重跑？任務單僅允許修改 `expense/`，因此尚未寫入 `sample-output/`。