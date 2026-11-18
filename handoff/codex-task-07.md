# Codex 任務單 07：第一次驗收抓到的問題

## 要讓哪些測試變綠

- `tests/test_validate.py::test_non_string_claim_id_echoed_as_original_json`
- `tests/test_common.py::test_usage_errors_exit_2`（新增 `--host ""` 那組）
- `tests/test_serve.py` 的 `test_not_found[GET-//health]`、`test_not_found[POST-//v1/categorize]`、`test_restart_same_port_after_requests`、`test_host_all_interfaces_starts_fast`（綁 port，你的沙箱跑不了，Claude 在外面跑；請照下面設計寫）
- 其他測試維持全綠：`.venv/bin/python -m pytest -q --ignore=tests/test_serve.py --ignore=tests/test_web.py`

## 問題與修法（照做）

1. **浮點數 claim_id 讓 validate 崩潰**（`ERROR INTERNAL: Object of type Decimal is not JSON serializable`）。題目：claim_id「原值存在但不是字串時，照填原 JSON 值」。
   - `expense/jsonparse.py`：`parse_float` 改成回傳 `class JSONNumber(Decimal)` 的實例，額外保存原始 token 文字（`parse_float` 收到的就是原始字串，例如 `"1e5"`、`"-0.0"`）。它仍是 Decimal 子類，所以 `type(v) is int` 型別檢查不受影響。
   - `expense/jsonout.py`：`dumps` 遇到 `JSONNumber`（含巢狀在 list／dict 裡）要原樣輸出原始文字。做法：自己寫一個遞迴序列化，或先把物件轉換後用 `json.JSONEncoder` 搭配佔位字串替換——**最簡單可靠：自己寫遞迴 `dumps`**：dict → `{` + `,`.join(json.dumps(k, ensure_ascii=False) + ":" + dumps(v)) + `}`；list 同理；JSONNumber → 原始文字；其餘用 `json.dumps(v, ensure_ascii=False)`。注意 bool 要在 int 之前判斷（json.dumps 本來就對）。輸出必須和現有測試逐位元組相同。
2. **serve 停掉後馬上重啟同一埠失敗**（TIME_WAIT）：`expense/server.py` 的 `allow_reuse_address = True`。SO_REUSEADDR 在 macOS／Linux 都**不會**讓第二個程序綁到正在 listen 的埠（那是 SO_REUSEPORT），所以 `test_serve_port_unavailable` 仍會正確失敗。不要設 SO_REUSEPORT。
3. **`--host 0.0.0.0` 啟動慢約 5 秒**：`HTTPServer.server_bind` 會呼叫 `socket.getfqdn(host)` 反查。在 `ExpenseHTTPServer` 覆寫 `server_bind`：呼叫 `socketserver.TCPServer.server_bind(self)`，再設 `self.server_name = host`、`self.server_port = port`（不做 getfqdn）。
4. **`GET //health` 回 200**：Python 3.9 的 `BaseHTTPRequestHandler.parse_request` 會把開頭的多個 `/` 收成一個。路由要用**原始請求列**的路徑：`self.requestline.split(" ")[1]`（若取不到就退回 `self.path`），再去掉 `?` 之後的 query 做完全比對。
5. **`--host ""`**：`expense/args.py` 對 `--host` 的值做 T-正規化前的檢查：空字串或只有空白 → USAGE。
6. **非法請求列（例如 `GARBAGE`）回 Python 預設 HTML 400**：在 handler 覆寫 `send_error(code, message=None, explain=None)`，改回 JSON：`Content-Type: application/json; charset=utf-8`、body `dumps({"error": "BAD_REQUEST", "details": []})`，狀態碼沿用 code（若 code ≥ 500 改 400，任何情況都不得回 5xx）。`Connection: close`。

## 可以改／不准改

- 可以改：`expense/` 底下任何檔案
- 不准改：`tests/`、`data/`、`mock/`、`sample-output/`、根目錄資料檔、`requirements.txt`、`pytest.ini`、`README.md`、`scripts/`
- 只用標準庫；相容 Python 3.9

## 完成條件

```bash
.venv/bin/python -m pytest -q --ignore=tests/test_serve.py --ignore=tests/test_web.py
```

全綠（`tests/test_web.py`、`tests/test_bonus.py` 的 B1／B2 紅燈是之後任務的，**不用管 test_bonus.py 的失敗**，只要你沒讓原本綠的變紅）。一律用 `.venv/bin/python`。

不要 commit，完成後回報改了哪些檔案與測試輸出。
