# Codex 任務單 06：加分項 B4 大檔串流（validate 峰值記憶體 ≤ 300 MB）

## 目標需求（題目原文，第四節 B4）

> 評審會產生約 1,000,000 行、約 250 MB 的 `expenses.jsonl`，大多是有效紀錄，claim_id 不重複。`validate` 必須在 90 秒內完成，結果正確，峰值常駐記憶體不超過 300 MB。評審機為 4 核、8 GB。

## 現況（Claude 量測）

`scripts/bench_big.py` 產生 100 萬行 332 MB：25.7 秒、**峰值 RSS 1453 MB**。原因：`commands.load_all` 把每筆自身有效紀錄都存成 `Claim` 物件到 `candidates`，被拒紀錄也全部以 dict 放在 `rejected` 清單，最後 `summary()` 再整個 `dumps`。

## 關鍵觀察

`claim_id` 必須符合 `^C[0-9]{4}$` 才能自身有效，所以**自身有效的 claim_id 最多 10,000 種**。去重只需要每個 claim_id 保留「目前最大 rev 的那一組」；被拒紀錄數量可能接近 100 萬，必須邊讀邊序列化，不能留成 dict。

## 設計（照做）

1. **串流去重**（取代 `candidates` 清單）：`groups: dict[claim_id] -> Group(rev, members)`。
   - 讀到自身有效紀錄 c：
     - 沒有這個 claim_id → 建立 Group(rev=c.rev, members=[c])。
     - c.rev > group.rev → group 原有的 members 全部記為 SUPERSEDED，換成 Group(c.rev, [c])。
     - c.rev < group.rev → c 直接記為 SUPERSEDED。
     - 相等 → 加入 members。為了省記憶體，`members` 只需保留**第一筆的 `Claim`**，其餘只存 `(line, content_key_digest)`；內容是否相同用 content key 的雜湊比較（例如 `hashlib.blake2b(repr(content_key).encode(), digest_size=16)`，content_key 已處理 Decimal 數值比較與時間點比較——**注意 `Decimal("2400")` 和 `Decimal("2400.00")` 的 repr 不同**，雜湊前要正規化：amount 用 `amount.normalize()` 或 `format(amount, "f")` 去掉尾端 0 後的固定字串；submitted_at 用 UTC 的 `isoformat()`）。
   - 讀完後依原規則決定每組：全部相同 → 行號最小的有效、其餘 DUPLICATE_REVISION；不同 → 全部 REVISION_CONFLICT。
   - 再對各組勝出者依行號做 DUPLICATE_RECEIPT 判定（勝出者最多 10,000 筆）。
2. **被拒紀錄不留 dict**：
   - 單筆／跨檔階段的被拒紀錄，當下就 `dumps({"line","claim_id","errors"})` 成位元組，寫到一個 `tempfile.TemporaryFile()`（這些本來就依行號遞增產生），同時計數。
   - 去重階段的被拒紀錄只存 `(line, claim_id, code)` 小 tuple（claim_id 用 `sys.intern`），最後依 line 排序。
   - 輸出時把兩個來源依 `line` 做合併（暫存檔那邊依序讀回；每行前面存 line 方便合併，例如存成 `"<line>\t<json>\n"`）。
3. **validate 的 stdout 串流輸出**：依 G4 鍵序直接寫 `{"expenses":{"total_lines":..,"blank_lines":..,"records":..,"effective":..,"rejected":[` → 逐筆合併寫出（逗號分隔）→ `]},"employees":` + `dumps(...)` + `,"rates":` + `dumps(...)` + `}\n`。輸出必須和現在的 `dumps(summary)` 逐位元組相同（`tests/test_validate.py` 會檢查）。
4. `categorize`／`audit` 仍需要有效申請的 `Claim` 物件：有效申請 ≤ 10,000 筆，可直接用 Group 裡保留的第一筆 `Claim`。它們需要 `rejected` 的**筆數**（categorize 的 stdout），不需要內容。請保持 `load_all` 對這兩個指令的回傳介面（`effective` 清單、`rejected` 筆數或可取得筆數的方式），並更新呼叫端。
5. `Claim` 若是 dataclass，加 `__slots__`（Python 3.9 不支援 `dataclass(slots=True)`，請手動寫 `__slots__` 或改成一般 class）。
6. 不要一次讀整個檔；逐行讀 binary。

## 要讓哪些測試變綠／驗收方式

- 既有測試全部維持綠燈：`.venv/bin/python -m pytest -q --ignore=tests/test_serve.py --ignore=tests/test_web.py`
- 自我量測：`D=$(mktemp -d) && .venv/bin/python scripts/bench_big.py "$D" 1000000; rm -rf "$D"`，目標 **seconds < 60、peak_rss_mb < 250**（留餘裕）。回報量測數字。若 `/usr/bin/time` 在沙箱不能用，回報即可，Claude 會在外面量。

## 可以改／不准改

- 可以改：`expense/` 底下任何檔案
- 不准改：`tests/`、`scripts/bench_big.py`、`data/`、`mock/`、`sample-output/`、根目錄資料檔、`requirements.txt`、`pytest.ini`、`README.md`
- 只用標準庫；相容 Python 3.9

## 完成條件

上面的 pytest 指令全綠，量測數字達標。一律用 `.venv/bin/python`。

不要 commit，完成後回報改了哪些檔案與測試輸出。
