已完成，未 commit。

修改檔案：

- [expense/server.py](/Users/tateru/Desktop/光寶/expense/server.py)：新增 HTTP API、判定順序、冪等與並行處理、啟動錯誤及乾淨結束。
- [expense/cli.py](/Users/tateru/Desktop/光寶/expense/cli.py)：新增 `serve` 接線。

測試指令：

```bash
.venv/bin/python -m pytest -q --ignore=tests/test_serve.py
```

結果：`276 passed, 1 deselected in 15.41s`。

`tests/test_serve.py` 因沙箱不能綁 port，未執行。另以暫時腳本直接呼叫 `App.handle`，搭配記憶體 HTTP 串流，完成 **798 項斷言**，涵蓋判定順序、短讀／逾時、並行冪等、mock 跨請求累計及啟動清理；腳本已刪除。

Python 3.9 語法檢查與 `git diff --check` 均通過。