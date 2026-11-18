# Codex 任務單 01：通用規則（G2–G7、G9）＋ 功能 1 `validate`

## 目標需求（題目原文）

題目全文在 `data/raw/expense-exam.md`，**請先完整讀以下各節**，照原文實作：
- 「通用規定」G1–G11 全部
- 「共用規則 A：employees.csv」「共用規則 B：rates.csv」「共用規則 C：expenses.jsonl」全部
- 「功能 1：`CMD validate --expenses <檔> --employees <檔> --rates <檔>`」

`CMD` = `.venv/bin/python -m expense`。

## 要讓哪些測試變綠

- `tests/test_common.py`、`tests/test_validate.py` 全部（143 個）
- 指令：`.venv/bin/python -m pytest -q`

## 可以改／不准改

- 可以新增／修改：`expense/` 底下任何檔案
- 不准改：`tests/`、`data/`、根目錄的 `expenses.jsonl` `employees.csv` `rates.csv` `mock-llm.json`、`requirements.txt`、`pytest.ini`
- 只用標準庫與已安裝的 `tzdata`（不准 pip install）；**相容 Python 3.9**（不能用 `match`、`X | Y` 型別註記）

## 介面（已有樁，簽名不准改）

- `expense/text.py`：`t_norm(s) -> str`、`id_norm(s) -> str`
  - White_Space 集合**寫死**：U+0009–000D、0020、0085、00A0、1680、2000–200A、2028、2029、202F、205F、3000。不要用 `str.isspace()`／`str.split()`（會把 U+001C–001F 當空白）。
  - T：NFKC → 去頭尾 White_Space → 內部連續 White_Space 換成一個 U+0020。ID：T 之後只把 ASCII a–z 轉大寫。
- `expense/jsonout.py`：`dumps(obj) -> str`（無結尾換行）。用 `json.dumps(obj, ensure_ascii=False, separators=(",", ":"))` 即可符合 G4（Python 對控制字元輸出小寫 `\u00xx`）。輸出不得出現 float。
- `expense/jsonparse.py`：`parse_strict(data: bytes|str)`，丟 `JSONParseError`
  - bytes 用嚴格 UTF-8 解碼，失敗就丟。
  - `object_pairs_hook` 偵測重複鍵（巢狀物件也算）；`parse_constant` 遇 NaN／Infinity／-Infinity 就丟；`parse_float=decimal.Decimal`（所以 `1.0`、`1e0` 是 Decimal，不是 int）；整數維持 int。
  - 空字串、只有空白、語法錯、`RecursionError` 都丟 `JSONParseError`。
  - 不檢查頂層型別（由呼叫者判斷）。

## 建議的檔案切分（Pipeline，每段可單測）

- `expense/errors.py`：`class ExpenseError(Exception)`，屬性 `code`（G9 代碼）、`exit_code`、`message`。
- `expense/args.py`：`parse_args(argv) -> (subcommand, dict)`，錯就丟 `ExpenseError("USAGE", 2, ...)`。**不要用 argparse**（它不會擋重複選項，且會印自己的訊息）。四個子指令的選項表現在就全部定義好（後續任務會用）：
  - `validate`：必要 `--expenses --employees --rates`
  - `categorize`：必要 `--expenses --employees --rates --out`；選用 `--cache-dir`、`--workers`（整數 1–16，ASCII 數字）
  - `audit`：必要 `--expenses --employees --rates --categories`
  - `serve`：必要 `--port --employees --rates`；選用 `--host`（預設 `127.0.0.1`）。`--port` 必須是 ASCII 數字字串且值 1–65535（`０`、`８０８０`、`abc`、`0`、`65536` 都是 USAGE）
  - 選項後面一定接一個值（即使值看起來像 `--xxx` 也當值）；缺值、未定義選項、重複選項、多出的位置參數、未定義或缺少子指令、`--help` 都是 USAGE。
  - 參數錯誤時 stderr 可先印一行 usage，最後一行必須是 `ERROR USAGE: <說明>`。
- `expense/readers.py`：
  - 讀檔：路徑不存在 → `FILE_NOT_FOUND`；是目錄或無權限／OSError → `FILE_UNREADABLE`。
  - G6：去開頭 BOM（只在檔案最開頭）、以 LF 分行、去行尾一個 CR、最後一個 LF 之後不算一行、行號從 1、空白行（只有 White_Space）跳過但計行號。
  - `expenses.jsonl` 以**二進位逐行**讀（不要一次讀全檔或 `readlines()`，之後有大檔加分項），每行自己解碼；非 UTF-8 的行是該行 `INVALID_JSON`（不是檔案錯誤）。解碼失敗的行不算空白行。
  - CSV（G7）：整個檔有任何非法 UTF-8 → `FILE_UNREADABLE`；第 1 行（去 BOM、去 CR 後）必須和標題逐字相同，否則或空檔 → `BAD_HEADER`。資料列每行各自用 `csv.reader([line])` 解析。
- `expense/employees.py`、`expense/rates.py`：共用規則 A、B。可用員工存 `{employee_id: Employee(id, name, department, tz, active)}`（值都是正規化後）。匯率提供 `lookup(currency, date) -> Decimal | None`（TWD 固定 1）。
- 時區：在模組載入時呼叫 `zoneinfo.reset_tzpath(to=[])`，強制只用 `tzdata` 套件（macOS 檔案系統不分大小寫，系統時區路徑會讓 `asia/taipei` 誤判為合法）。合法時區 = `zoneinfo.available_timezones()`。
- `expense/claims.py`：共用規則 C 的單筆、跨檔、去重三階段。
- `expense/commands.py`（或 `validate.py`）：組出功能 1 的 stdout 物件。
- `expense/cli.py`：`main(argv) -> int`。只做接線：解析參數 → 依選項順序檢查輸入檔 → 執行 → 印 JSON。捕捉 `ExpenseError` 印 `ERROR <code>: <msg>` 到 stderr；任何未預期例外也要捕捉，印 `ERROR INTERNAL: <msg>` 回 1，**絕不印 Traceback**。stdout 用 `sys.stdout.buffer.write((dumps(obj)+"\n").encode("utf-8"))`。

## 模糊地帶的決定（照做）

1. **檢查順序**：參數 → 輸入檔依選項順序逐一完整檢查（`--expenses` 存在／可讀，再 `--employees` 存在／可讀／標題，再 `--rates`）→ 才開始處理。
2. `expenses.jsonl` 是空檔：不是錯誤，`total_lines` 0。
3. **rates 的 `rejected[]` 元素只有 `{"row":N,"errors":[...]}`**（題目沒有定義其他欄位）。employees 是 `{"row","employee_id","errors"}`，欄數錯誤時 `employee_id` 為 null。
4. `EMP_DUPLICATE_ID`：在所有 `employee_id` 格式合法的列中算（不管該列其他欄位有沒有錯），附加在該列錯誤清單最後。`RATE_DUPLICATE` 同理：在幣別與日期都合法的列中算。
5. `claim_id` 回報值：原值是字串 → ID-正規化後字串（即使格式不合法）；存在但非字串 → 原 JSON 值（null 就是 null）；缺少或 INVALID_JSON → null。
6. 單筆階段每個欄位最多一個錯，取 MISSING → TYPE → INVALID_FORMAT → LENGTH → OUT_OF_RANGE 中第一個符合。型別：`rev` 必須 `type(v) is int`（bool、Decimal 都是型別錯）；必要欄位值為 null 是型別錯；`receipt_no` 可以是 null 或缺少，其他型別是型別錯。
7. 只有「格式」規則沒有「長度」規則的欄位（例如 `amount`、`claim_id`），正規化後空字串就是 `INVALID_FORMAT`。有長度規則的欄位（`description`、`receipt_no`）空字串是 `LENGTH_OUT_OF_RANGE`。
8. `amount`：先格式 `^\d+(\.\d{1,2})?$`（ASCII 數字，用 `[0-9]` 不要用 `\d`），再用 Decimal 判斷 `> 0` 且 `<= 1000000`，否則 `OUT_OF_RANGE:amount`。`rev` 不在 1–999 → `OUT_OF_RANGE:rev`。
9. `submitted_at`：`^([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})(Z|[+-][0-9]{2}:[0-9]{2})$`，日期真實、時分秒範圍、時差分 ≤ 59 且 |時差| ≤ 14:00。換算當地日期：轉 UTC 再 `astimezone(ZoneInfo(員工 tz))`。
10. 錯誤排序：先依代碼順序（INVALID_JSON、MISSING_FIELD、TYPE_ERROR、INVALID_FORMAT、LENGTH_OUT_OF_RANGE、OUT_OF_RANGE、UNKNOWN_EMPLOYEE、INACTIVE_EMPLOYEE、NO_RATE、SUBMITTED_BEFORE_SPENT、SUPERSEDED、DUPLICATE_REVISION、REVISION_CONFLICT、DUPLICATE_RECEIPT），同代碼依欄位順序（claim_id、rev、employee_id、spent_on、submitted_at、amount、currency、description、receipt_no）。
11. 去重「內容相同」：九欄正規化後比較，`amount` 用 Decimal 比、`submitted_at` 用 UTC 時間點比、`receipt_no` 缺少＝null。
12. `DUPLICATE_RECEIPT`：版本步驟後的有效申請依行號遞增，鍵 (employee_id, receipt_no)，receipt_no 為 null 不比；被判重複的那筆不算「前面的有效申請」以外的影響（只跟前面仍有效的比）。
13. 結束碼：成功 0；三份檔任一筆被拒（expenses rejected、employees rejected、rates rejected 任一非空）→ 3。
14. 有效申請要保留成結構化資料（正規化後的值、Decimal 金額、spent_on date、submitted_at datetime、員工、行號），後續 `categorize`／`audit`／`serve` 會重用：請提供一個函式，例如 `load_all(expenses_path, employees_path, rates_path) -> ValidationResult`（含 `effective` 清單、`rejected` 清單、計數、employees 與 rates 結果），以及單筆用的 `check_claim(obj, employees, rates) -> (Claim | None, errors)`（只做單筆＋跨檔，serve 會用）。
15. 實作不准依特定 claim_id、員工編號或內文寫死分支。

## 注意

- stdout 只輸出規定的 JSON；日誌寫 stderr。
- 輸入檔只讀不寫。
- 不要動 `serve`／`categorize`／`audit` 的功能（除了參數表）；它們參數合法時可以先 `raise ExpenseError("INTERNAL", 1, "not implemented")`。

## 完成條件

```bash
.venv/bin/python -m pytest -q
```

全綠。一律用 `.venv/bin/python`。

不要 commit，完成後回報改了哪些檔案與測試輸出。
