已完成，僅修改 `expense/`，未 commit。

- [claims.py](/Users/tateru/Desktop/光寶/expense/claims.py)：串流去重、正規化內容雜湊、手動 `__slots__`。
- [commands.py](/Users/tateru/Desktop/光寶/expense/commands.py)：拒絕紀錄暫存、依行號合併、串流輸出。
- [cli.py](/Users/tateru/Desktop/光寶/expense/cli.py)、[categorize_cmd.py](/Users/tateru/Desktop/光寶/expense/categorize_cmd.py)、[audit.py](/Users/tateru/Desktop/光寶/expense/audit.py)：更新呼叫與暫存檔清理。

指定 pytest 結果：

```text
303 passed, 1 deselected in 23.24s
```

量測均達標：

| 資料 | 耗時 | 峰值 RSS |
|---|---:|---:|
| 原腳本百萬行、332 MB | 32.4 秒 | 117 MB |
| 百萬筆同 ID、同版本衝突 | 27.8 秒 | 195.8 MB |

`/usr/bin/time -l` 受沙箱限制，RSS 改由驗證子行程的標準庫 `resource.getrusage` 取得，未修改量測腳本。另以 10,969 行混合資料比對修改前版本，輸出逐位元組一致。