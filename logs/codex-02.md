已完成功能 2，未 commit。本次修改：

- [classify.py](/Users/tateru/Desktop/光寶/expense/classify.py)：嚴格驗證、三次重試、規則降級與 prompt。
- [llm.py](/Users/tateru/Desktop/光寶/expense/llm.py)：mock、OpenAI／Anthropic、環境設定。
- [categorize_cmd.py](/Users/tateru/Desktop/光寶/expense/categorize_cmd.py)：輸出檢查、排序、原子寫檔與統計。
- [cli.py](/Users/tateru/Desktop/光寶/expense/cli.py)：指令接線。
- [claims.py](/Users/tateru/Desktop/光寶/expense/claims.py)：修正極端日期時區轉換溢位。

指定三組測試全綠：

```text
.venv/bin/python -m pytest -q tests/test_categorize.py tests/test_common.py tests/test_validate.py
217 passed, 1 deselected in 10.69s
```

完整測試尚未全綠：

```text
.venv/bin/python -m pytest -q
55 failed, 224 passed, 1 deselected, 57 errors in 14.24s
```

剩餘失敗來自未實作的 `audit`、缺少交付檔案，以及沙箱禁止 `serve` 測試綁定本機埠。真實模式連線失敗後降級的測試已通過。完整輸出見[測試日誌](/tmp/expense-task02-pytest-final.log)。