已完成六項修正，僅修改：

- [expense/jsonparse.py](/Users/tateru/Desktop/光寶/expense/jsonparse.py)：新增 `JSONNumber`，保留數字原始 token。
- [expense/jsonout.py](/Users/tateru/Desktop/光寶/expense/jsonout.py)：遞迴序列化，支援巢狀原始數字。
- [expense/args.py](/Users/tateru/Desktop/光寶/expense/args.py)：空字串或純空白 host 回 USAGE。
- [expense/server.py](/Users/tateru/Desktop/光寶/expense/server.py)：啟用地址重用、略過反向 DNS、使用原始路徑、統一 JSON 錯誤回應。

指定測試命令輸出：

```text
5 failed, 298 passed, 1 deselected in 20.82s
```

剩餘 5 項全部是修改前已失敗的 `test_bonus.py` 快取測試；本次指定的非綁埠測試全數轉綠，沒有新增失敗。

另已通過無綁埠驗證與 Python 3.9 語法檢查。實際綁埠測試依指示留給 Claude 在外部執行。未 commit。