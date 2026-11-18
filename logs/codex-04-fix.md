已在 [expense/server.py](/Users/tateru/Desktop/光寶/expense/server.py:201) 的 `ExpenseHTTPServer` 加入 `request_queue_size = 128`，其他行為未改動。

執行：

```bash
.venv/bin/python -m pytest -q --ignore=tests/test_serve.py
```

結果：`276 passed, 1 deselected in 16.19s`。

本次未修改 `tests/`、未 commit。serve 測試留由 Claude 在沙箱外執行。