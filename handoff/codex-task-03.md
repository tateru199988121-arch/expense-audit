# Codex 任務單 03：功能 3 `audit`

## 目標需求（題目原文）

讀 `data/raw/expense-exam.md` 的「功能 3：`CMD audit --expenses <檔> --employees <檔> --rates <檔> --categories <categories.jsonl>`」全部（輸入與關聯、換算新台幣、違規規則、stdout 格式、欄位與排序、結束碼），以及 G8、G9 的 `CATEGORIES_INVALID`。

## 要讓哪些測試變綠

- `tests/test_audit.py` 全部
- 其他測試維持綠燈：`.venv/bin/python -m pytest -q --ignore=tests/test_serve.py`（serve 還沒做，且需要綁 port）

## 可以改／不准改

- 可以改：`expense/` 底下任何檔案（新增 `expense/audit.py`，`cli.py` 只加接線）
- 不准改：`tests/`、`data/`、`mock/`、根目錄資料檔、`requirements.txt`、`pytest.ini`
- 只用標準庫；相容 Python 3.9

## 設計決定（照做）

1. 檢查順序：參數 → `--expenses` → `--employees` → `--rates` → `--categories`（都在處理之前）。沿用 `commands.load_all` 取得有效申請。
2. categories 檔讀取：
   - 不存在 → `FILE_NOT_FOUND`；目錄／OSError → `FILE_UNREADABLE`；**整個檔有任何非 UTF-8 位元組 → `FILE_UNREADABLE`**（G9）。
   - G6：去 BOM、LF 分行、去 CR、空白行跳過但計行號。
   - 每個非空白行依序檢查，**第一個出錯的行**就丟 `ExpenseError("CATEGORIES_INVALID", 1, "line <N>: <原因>")`：`parse_strict` 失敗或頂層非物件；沒有 `claim_id` 或不是字串或 ID-正規化後不符 `^C[0-9]{4}$`；沒有 `category` 或不是列舉中的字串（逐字比對，不正規化）；正規化後的 `claim_id` 已出現過（行號用第二次出現的那行）。其他鍵忽略。
3. `amount_twd = (amount × rate).quantize(Decimal(1), rounding=ROUND_HALF_UP)` 轉 int。rate 用有效申請上已查好的匯率（TWD = 1）。
4. 違規：
   - `LATE_SUBMISSION`：L = `submitted_at` 換到員工 tz 的當地日期；DL = `spent_on + timedelta(days=30)`；L > DL 違規，`days_late = (L - DL).days`，`limit_twd` null，`amount_twd` 該筆。
   - `DAILY_MEAL_LIMIT`：依 (employee_id, spent_on) 分組，分類 meal 的合計 > 1500；`claim_ids` 碼位遞增；`amount_twd` 合計；`limit_twd` 1500。
   - `SINGLE_LIMIT`：上限 lodging 6000、transport 5000、software 10000、office 3000、other 2000；meal 沒有；> 上限才違規。
   - 每項 `{"rule","employee_id","date","claim_ids","amount_twd","limit_twd","days_late"}`，`date` = spent_on（`YYYY-MM-DD`）。
   - 排序 key：(規則順序 LATE→DAILY→SINGLE, employee_id, date, claim_ids[0])。
5. 找不到分類的有效申請 → 分類 `other`，claim_id 列入 `missing_categories`；categories 裡有但不是有效申請 → `orphan_categories`。兩者都碼位遞增。
6. 統計：`claims`、`total_twd` 只算有效申請。`by_department`：`total_twd` 遞減、同值 `department` 碼位遞增。`by_employee`：只列有有效申請的員工，`employee_id` 遞增，`violations` = 涉及該員工的違規項數。`name`、`department` 用 T-正規化後的值。
7. stdout 鍵序：`claims, total_twd, by_department, by_employee, violations, missing_categories, orphan_categories`。by_department 元素 `department, claims, total_twd`；by_employee 元素 `employee_id, name, department, claims, total_twd, violations`。
8. 結束碼：有任何違規 → 6，否則 0。被拒的紀錄不影響結束碼。
9. 極端日期不得崩潰：`spent_on + 30 天` 溢位（OverflowError）時視為不晚交；換到員工時區溢位時，當地日期視為不早於 spent_on。`tests/test_validate.py::test_extreme_dates_do_not_crash` 和 `tests/test_audit.py::test_extreme_dates_do_not_crash` 都要綠（validate 那條要改 `claims.py` 的 SUBMITTED_BEFORE_SPENT）。
10. 順手修兩個任務 02 審查抓到的問題（沒有既有測試，請照做）：
    - `expense/llm.py` 的 `RealLLM`：`LLM_PROVIDER` 是空字串時要當成預設 `openai`（用 `env.get("LLM_PROVIDER") or "openai"`），`LLM_BASE_URL` 空字串當作沒設。
    - `expense/categorize_cmd.py`：`mkstemp` 建的暫存檔權限是 0600，`os.replace` 後輸出檔也變 0600。改成：若目標檔已存在，沿用它的權限；不存在則用 `0o666 & ~umask`（`os.umask` 讀取後立刻還原）。
11. 實作不准依特定 claim_id 或員工編號寫死分支。

## 完成條件

```bash
.venv/bin/python -m pytest -q --ignore=tests/test_serve.py
```

全綠。一律用 `.venv/bin/python`。

不要 commit，完成後回報改了哪些檔案與測試輸出。
