# Codex 任務單 04：功能 4 `serve`（HTTP API）

## 目標需求（題目原文）

讀 `data/raw/expense-exam.md` 的「功能 4：`CMD serve --port <N> --employees <檔> --rates <檔> [--host <位址>]`（HTTP API）」全部（啟動、端點、判定順序與狀態碼表、錯誤回應、冪等規則、其他規定），以及 G8、G9（`PORT_UNAVAILABLE`）、G10（serve 的 mock 位置跨請求累計）。

## 要讓哪些測試變綠

- `tests/test_serve.py` 全部。**你的沙箱不能綁 port，這些測試你跑不了**；請仔細照下面的設計寫，Claude 會在外面跑。
- 你能跑的：`.venv/bin/python -m pytest -q --ignore=tests/test_serve.py` 必須維持全綠。
- 另外請用不綁 port 的方式自我檢查：把「判定與產生回應」寫成純函式（見下），自己寫個暫時腳本呼叫它驗證（不要放進 `tests/`，也不要留在專案裡）。

## 可以改／不准改

- 可以改：`expense/` 底下任何檔案（新增 `expense/server.py`，`cli.py` 只加接線）
- 不准改：`tests/`、`data/`、`mock/`、根目錄資料檔、`requirements.txt`、`pytest.ini`
- 只用標準庫（`http.server.ThreadingHTTPServer`）；相容 Python 3.9

## 設計（MVC：路由只判定，邏輯在核心）

### 啟動（`serve` 指令）

1. 參數（`--port` 已在 args.py 驗證；`--host` 預設 `127.0.0.1`）→ `--employees` → `--rates`（沿用任務 01 的載入函式，同樣的錯誤碼）→ `make_llm(os.environ)` → 綁定埠。
2. 綁定失敗（`OSError`，含 host 不合法）→ `ExpenseError("PORT_UNAVAILABLE", 1, ...)`，不得開始監聽。
3. 綁定成功後在 stderr 印一行 `listening on http://<host>:<port>`，stdout 不印任何東西。`serve_forever()`；收到 SIGTERM／KeyboardInterrupt 時乾淨結束（結束碼 0），不印 Traceback。
4. `ThreadingHTTPServer`，`daemon_threads = True`，`allow_reuse_address = False`（埠被占用時才會正確失敗；macOS 上 `SO_REUSEADDR` 會讓兩個程序都綁到同一埠）。

### 純函式核心 `App.handle(method, path, headers, read_body) -> (status, headers_list, body_bytes)`

- `path` 去掉 `?` 之後的 query string 再完全比對。定義的路徑：`/health`（只允許 GET）、`/v1/categorize`（只允許 POST）。
- 依題目表格順序判定：
  1. 路徑不存在 → 404 `NOT_FOUND`（任何方法）。
  2. 方法不允許 → 405 `METHOD_NOT_ALLOWED`，加 `Allow: GET` 或 `Allow: POST`。
  3. POST：`Content-Length`（int）> 65536 → 413 `PAYLOAD_TOO_LARGE`。**此時讀掉並丟棄 body**（最多讀 Content-Length 位元組，socket 逾時就停），回應帶 `Connection: close`，避免客戶端還在送資料時被 RST。
  4. Content-Type：缺少 → 415。以 `;` 切開；第一段 strip 後 `.lower() == "application/json"`；其餘每段 strip 後必須是 `name=value`（`=` 兩側空白忽略），name `.lower() == "charset"` 且 value `.lower() == "utf-8"`，否則 415。空段（例如結尾多一個 `;`）視為 415。charset 出現兩次也是 415。
  5. 有 `Idempotency-Key` 標頭但不符合 `^[A-Za-z0-9_-]{1,64}$`（`re.fullmatch`，ASCII）→ 400 `INVALID_IDEMPOTENCY_KEY`。空字串的標頭值也算「帶了」→ 400。
  6. 讀 body（照 Content-Length 讀滿；讀不滿或逾時 → 視為該請求 400 `INVALID_JSON`，不記冪等）。有合法鍵 → 冪等處理（見下）。
  7. body 空、非 UTF-8、`parse_strict` 失敗 → 400 `INVALID_JSON`。
  8. 頂層非 dict → 400 `NOT_AN_OBJECT`。
  9. `check_claim(obj, employees, rates)`（任務 01，只做單筆＋跨檔）有錯 → 422 `VALIDATION_FAILED`，`details` = 錯誤代碼清單（已排序）。
  10. 否則 `categorize_claim(claim, llm)`（任務 02，含重試與降級）→ 200，body 是輸出檔單行的物件（`claim_id` 正規化後）。
- 錯誤 body 一律 `dumps({"error": code, "details": [...]})`，非 422 的 `details` 是 `[]`。所有 JSON 回應 `Content-Type: application/json; charset=utf-8`，body **沒有**結尾換行。`/health` 回 `{"status":"ok"}`。
- **任何情況都不得回 5xx**：`handle` 外層 `try/except Exception` → 改回 400 `INVALID_JSON`（並在 stderr 記錄），絕不讓 http.server 回 500。

### 冪等（`IdempotencyStore`，程序內記憶體）

- 結構：`dict[key] -> Entry(body_bytes, event: threading.Event, status, body)`，外加一把全域 `threading.Lock` 只保護 dict 的讀寫。
- 帶合法鍵、走到第 6 步時：
  - 取鎖：若鍵不存在 → 建立 Entry（含這次的 body bytes、未 set 的 event），我是「處理者」，放鎖後去跑第 7–10 步，得到 (status, body) 後寫入 Entry 並 `event.set()`；回應加 `Idempotent-Replayed: false`。
  - 若鍵已存在 → 放鎖，比較 body bytes：不同 → 409 `IDEMPOTENCY_CONFLICT`，**加 `Idempotent-Replayed: false`**（帶合法鍵且不是重放），不覆蓋原紀錄。相同 → `event.wait()`（可設 60 秒上限）後回 Entry 的 status 與 body，加 `Idempotent-Replayed: true`。重放不得呼叫 LLM、不得推進 mock。
  - 鍵區分大小寫（直接用字串當 dict 鍵）。
- 沒帶鍵：不加 `Idempotent-Replayed` 標頭。
- 只有走到第 7 步以後的回應才記錄（400 INVALID_JSON、400 NOT_AN_OBJECT、422、200）。413／415／400 鍵格式錯都不記。

### HTTP handler（View／Controller，薄薄一層）

- 繼承 `BaseHTTPRequestHandler`，`protocol_version = "HTTP/1.0"`（每個回應後關連線，最單純）。
- **所有方法**都要進同一個入口：實作 `__getattr__(self, name)`，`name.startswith("do_")` 時回傳 `self._dispatch`；否則丟 `AttributeError`。這樣 `PUT`、`DELETE`、`PATCH`、`FOO` 都不會變成 http.server 預設的 501。
- `Content-Length` 不是數字或沒有時當 0（題目說不測）。
- 讀 body 前設 `self.connection.settimeout(10)`。
- `log_message` 改寫到 stderr（預設就是 stderr，可保留）；不要印到 stdout。
- 回應：`send_response(status)`、逐一 `send_header`、`Content-Length`、`end_headers()`、寫 body。寫回應時遇到 `BrokenPipeError`/`ConnectionResetError` 就忽略。

### mock 跨請求累計

- 整個程序只建立一個 LLM client（`MockLLM` 的位置已有 lock 保護，跨請求累計）。

## 完成條件

```bash
.venv/bin/python -m pytest -q --ignore=tests/test_serve.py
```

全綠，並在回報中說明 `tests/test_serve.py` 因沙箱無法執行、你如何用純函式自我檢查。一律用 `.venv/bin/python`。

不要 commit，完成後回報改了哪些檔案與測試輸出。
