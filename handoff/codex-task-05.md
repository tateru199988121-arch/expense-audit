# Codex 任務單 05：加分項 B1 網頁、B2 快取、B3 並行

## 目標需求（題目原文，第四節加分項）

讀 `data/raw/expense-exam.md` 第四節 B1、B2、B3 三列，照原文實作。重點摘錄：

- **B1**：`GET /` 回 200，`Content-Type` 為 `text/html; charset=utf-8`。頁面要能貼上單筆申請 JSON，選填 Idempotency-Key，然後送出到 `POST /v1/categorize`。成功時以表格顯示 `category`、`merchant`、`confidence`、`needs_review`、`source`、`failures`。失敗時在頁面上顯示狀態碼、`error` 和 `details`，不得出現空白頁。申請內容和 LLM 回傳的文字一律以純文字顯示，不得被當成 HTML 解讀。實作 B1 之後，`/` 成為已定義的路徑，只允許 GET。
- **B2**：`categorize --cache-dir <目錄>`。快取鍵由正規化後的 `claim_id`、`rev`、`description`、`amount`、`currency`，以及模型名稱（mock 模式固定為 `mock`）共同決定，任一項不同就不得命中。`source` 為 `fallback` 的結果不得寫入快取。第二次執行時，命中快取的申請不呼叫 LLM、不取用 mock。有沒有快取，輸出檔和 stdout 除 `llm_calls` 外都必須逐位元組相同。
- **B3**：`categorize --workers <N>`，1 ≤ N ≤ 16，預設 1。任何 N 的輸出檔、stdout 和結束碼，都必須和 N=1 時逐位元組相同。N 超出範圍時結束碼 2（`args.py` 已經做好）。

## 要讓哪些測試變綠

- `tests/test_bonus.py`、`tests/test_web.py`（後者要綁 port，你的沙箱跑不了，由 Claude 在外面跑）
- 指令：`.venv/bin/python -m pytest -q --ignore=tests/test_serve.py --ignore=tests/test_web.py` 全綠

## 可以改／不准改

- 可以改：`expense/` 底下任何檔案（新增 `expense/web.py`、`expense/cache.py`）
- 不准改：`tests/`、`data/`、`mock/`、`sample-output/`、根目錄資料檔、`requirements.txt`、`pytest.ini`、`README.md`
- 只用標準庫；相容 Python 3.9

## 設計決定（照做）

### B1（`expense/web.py` 放 HTML 字串常數；`server.py` 只加路由）

- `_ROUTES` 加 `"/": "GET"`。`GET /` 回 200、`Content-Type: text/html; charset=utf-8`、body 是單一靜態 HTML（UTF-8，內嵌 CSS 與 JS，不載入任何外部資源）。其他判定順序不變（POST `/` → 405 `Allow: GET`）。
- 頁面：一個 `<textarea>`（申請 JSON，預填一筆範例）、一個文字輸入框（Idempotency-Key，選填，留空就不送這個標頭）、送出按鈕。
- 用 `fetch("/v1/categorize", {method:"POST", headers:{"Content-Type":"application/json; charset=utf-8", ...}, body: textarea.value})`。**body 原樣送出，不要先 JSON.parse 再 stringify**（讓伺服器判定 INVALID_JSON）。
- 回應：先 `await res.text()`，再 `try { JSON.parse }`。
  - `res.ok`：表格，欄位 `category`、`merchant`、`confidence`、`needs_review`、`source`、`failures`（`failures` 以 `, ` 接起來，空陣列顯示 `（無）`；merchant null 顯示 `null`）。另顯示 `claim_id`、`attempts`、`Idempotent-Replayed` 標頭（若有）。
  - 非 ok：顯示 `狀態碼 <status>`、`error`、`details`（逐項列出；空的顯示 `（無）`）。回應不是 JSON 時顯示狀態碼與原始文字。
  - `fetch` 本身失敗（網路錯誤）也要顯示錯誤訊息。
- **全部用 `document.createElement` + `textContent` 建 DOM**。整份 HTML 不得出現 `innerHTML`、`outerHTML`、`insertAdjacentHTML`、`document.write` 這些字（測試會檢查）。清空容器用 `el.replaceChildren()`。

### B2（`expense/cache.py`）

- 快取鍵：`sha256(dumps([model_name, claim_id, rev, description, amount_text, currency]))` 的 hex。`model_name`：mock 為 `"mock"`，真實模式為 `LLM_MODEL`（用 llm client 的 `model_name`）。值都用正規化後的（`Claim` 物件上已有）。`amount` 用正規化後字串 `amount_text`（題目只說正規化後的 amount）。
- 檔案：`<cache-dir>/<key>.json`，內容 `dumps({"category","merchant","confidence","attempts","failures"})`。寫入用同目錄暫存檔 + `os.replace`（並行安全）。
- 讀取：檔案不存在、讀不了、不是合法 JSON、結構不對 → 當作沒命中（不可崩潰，可在 stderr 印一行警告）。
- 命中時：輸出檔那一行用快取的內容組回（`source` 為 `llm`、`needs_review = confidence < 50`），**不呼叫 LLM**，且這筆的實際呼叫次數算 0（`llm_calls` 不加）。`attempts`、`failures` 用快取裡第一次的值，這樣輸出檔才會和無快取時逐位元組相同。
- 只有 `source == "llm"` 的結果寫入快取；`fallback` 不寫。
- `--cache-dir` 不存在就 `os.makedirs(exist_ok=True)`；建立失敗 → stderr 警告、不用快取繼續（不改變結束碼）。
- **`llm_calls` 不能再用 `sum(attempts)` 算**：要累加每筆的實際呼叫次數（命中快取 = 0）。

### B3

- `--workers N`（預設 1）：用 `concurrent.futures.ThreadPoolExecutor(max_workers=N)` 對已依 claim_id 排序的有效申請 `executor.map(...)`，結果順序與輸入相同，再依序寫檔。
- mock 的位置是每個 claim_id 各自獨立且有 lock，所以並行不影響結果；`RealLLM` 的 client 延遲建立要加 lock（避免多執行緒同時建立）。
- N=1 時可以直接走原本的迴圈。

## 完成條件

```bash
.venv/bin/python -m pytest -q --ignore=tests/test_serve.py --ignore=tests/test_web.py
```

全綠。一律用 `.venv/bin/python`。

不要 commit，完成後回報改了哪些檔案與測試輸出。
