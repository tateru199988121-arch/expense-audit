已完成 B1、B2、B3，只修改 `expense/`，未 commit。

- 新增 `expense/web.py`：靜態網頁、純文字顯示、成功與錯誤處理。
- 新增 `expense/cache.py`：快取鍵、內容驗證、原子寫入。
- 修改 `expense/server.py`：加入 `GET /` 路由。
- 修改 `expense/categorize_cmd.py`：整合快取、並行與實際呼叫次數。
- 修改 `expense/llm.py`：為 client 延遲建立加鎖。

指定測試指令結果：

```text
303 passed, 1 deselected in 21.96s
```

另通過不綁 port 的路由與前端互動檢查、快取異常與並行寫入檢查。`tests/test_web.py`、`tests/test_serve.py` 未執行，留給 Claude 在沙箱外驗證。