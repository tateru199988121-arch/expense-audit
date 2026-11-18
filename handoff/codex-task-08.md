# Codex 任務單 08：第二次驗收抓到的問題

## 要讓哪些測試變綠

- `tests/test_validate.py::test_lone_surrogate_is_invalid_json`、`test_csv_nul_and_lone_cr_are_data`
- `tests/test_categorize.py::test_check_response_lone_surrogate`
- `tests/test_serve.py::test_port_held_on_all_interfaces`（綁 port，Claude 在沙箱外跑；照下面設計寫）
- 其他全部維持綠燈；且 `tests/test_serve.py::test_restart_same_port_after_requests`、`test_serve_port_unavailable` 不能壞
- 你能跑的：`.venv/bin/python -m pytest -q --ignore=tests/test_serve.py --ignore=tests/test_web.py`

## 問題與修法（照做）

1. **單獨的 surrogate**（例如 JSON 文字裡的 `"\ud800"`）：語法合法但無法輸出成 UTF-8，現在會讓 validate 以 `ERROR INTERNAL` 中止。
   - 修法：`expense/jsonparse.py` 的 `parse_strict` 解析成功後，遞迴檢查所有字串（**含物件的鍵**）；任何字元在 U+D800–U+DFFF → 丟 `JSONParseError`。成對的 surrogate 轉義（`"😀"`）會被 json 合成一個合法字元，不受影響。
   - 效果：expenses 那行 → `INVALID_JSON`；LLM 回應 → `NOT_JSON`；HTTP body → 400 `INVALID_JSON`；categories 檔 → `CATEGORIES_INVALID`；mock 檔 → `MOCK_INVALID`。都是期望行為。
   - 另外：mock 檔的值本身若是含單獨 surrogate 的 Python 字串（`"\ud800"` 直接當回應），`check_response` 拿到的 raw 也要判 `NOT_JSON`（parse_strict 的檢查會涵蓋）。
2. **CSV 欄位含 NUL（`\x00`）或單獨 CR（`\r`）**：Python 3.9 的 `csv.reader` 會丟 `csv.Error`，導致 `ERROR INTERNAL`。
   - 修法：`expense/readers.py` 改用自己寫的 RFC 4180 單行解析器取代 `csv.reader([line])`：逗號分隔；欄位以 `"` 開頭時讀到下一個不是 `""` 的 `"` 為止，`""` 代表一個 `"`；其餘字元（含 NUL、CR）都是資料。題目保證沒有跨行引號欄位與不成對引號；若真的遇到不成對引號，就把剩餘文字當作該欄位內容（不得丟例外）。
   - 必須保持既有行為：`E008,"Lee, Daniel",研發部,...` 是 5 欄；空欄位（`x,,y`）保留空字串；結尾逗號產生一個空欄位。
3. **macOS 埠衝突偵測失效**：`allow_reuse_address = True` 讓 BSD 系統允許「特定位址」綁到已被「所有介面」（`0.0.0.0` 或 `::`）監聽的埠，於是 serve 照樣啟動。必須保留 SO_REUSEADDR（否則 TIME_WAIT 會讓立即重啟失敗）。
   - 修法：在 `ExpenseHTTPServer.server_bind`（或 `run_serve` 建立 server 之前）先做「有沒有人在聽」的探測：對 `127.0.0.1` 和 `::1`（IPv6 不可用就略過）各做一次 `socket.create_connection((addr, port), timeout=0.5)`；若 `--host` 不是 `0.0.0.0`／`::`／`127.0.0.1`／`localhost`，也對該 host 探一次。任一連線成功 → 關掉連線，丟 `ExpenseError("PORT_UNAVAILABLE", 1, ...)`。連線被拒、逾時、位址不可用 → 視為沒人在聽，繼續綁定。
   - 探測必須在開始監聽之前，失敗時不得開始監聽。
   - 這個探測在 Linux 上也無害（Linux 本來就會讓 bind 失敗）。

## 可以改／不准改

- 可以改：`expense/` 底下任何檔案
- 不准改：`tests/`、`data/`、`mock/`、`sample-output/`、根目錄資料檔、`requirements.txt`、`pytest.ini`、`README.md`、`scripts/`、`CLAUDE.md`、`todo.md`、`templates/`
- 只用標準庫；相容 Python 3.9

## 完成條件

```bash
.venv/bin/python -m pytest -q --ignore=tests/test_serve.py --ignore=tests/test_web.py
```

全綠。一律用 `.venv/bin/python`。

不要 commit，完成後回報改了哪些檔案與測試輸出。
