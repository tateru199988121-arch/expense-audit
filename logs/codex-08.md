已完成，僅修改：

- `expense/jsonparse.py`：遞迴檢查字串與物件鍵，拒絕 surrogate。
- `expense/readers.py`：改用單行 CSV 解析器，保留 NUL、CR、空欄位及引號處理。
- `expense/server.py`：綁定前探測既有監聽者，保留 `SO_REUSEADDR`。

指定測試：
```text
.venv/bin/python -m pytest -q --ignore=tests/test_serve.py --ignore=tests/test_web.py
306 passed, 1 deselected in 19.89s
```

補充模擬 socket 檢查通過；實際綁埠測試尚待 Claude 在沙箱外執行。`git diff --check` 通過，未 commit。