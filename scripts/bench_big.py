"""B4 壓力測試：產生約 1,000,000 行（約 250 MB）的 expenses.jsonl，量 validate 的時間與峰值記憶體。
用法：.venv/bin/python scripts/bench_big.py <輸出目錄> [行數]
claim_id 只有 C0000–C9999 一萬種，所以用「claim_id 循環、rev 遞增」讓大多數紀錄自身有效。"""
import json
import os
import subprocess
import sys
import time

out_dir = sys.argv[1]
n = int(sys.argv[2]) if len(sys.argv) > 2 else 1_000_000
path = os.path.join(out_dir, "big.jsonl")
emps = ["E%03d" % i for i in (1, 2, 3, 4, 6)]
with open(path, "w", encoding="utf-8") as f:
    for i in range(n):
        f.write(json.dumps({
            "claim_id": "C%04d" % (i % 10000), "rev": i // 10000 + 1, "employee_id": emps[i % 5],
            "spent_on": "2026-11-%02d" % (i % 28 + 1), "submitted_at": "2026-12-01T09:00:00+08:00",
            "amount": "%d.%02d" % (i % 5000 + 1, i % 100), "currency": ["TWD", "USD", "JPY"][i % 3],
            "description": "壓力測試資料 第%d筆 計程車與午餐費用報銷，包含一些較長的說明文字以接近實際大小" % i,
            "receipt_no": "R-%07d" % i}, ensure_ascii=False) + "\n")
size = os.path.getsize(path)
start = time.time()
p = subprocess.run(["/usr/bin/time", "-l", sys.executable, "-m", "expense", "validate", "--expenses", path,
                    "--employees", "employees.csv", "--rates", "rates.csv"], capture_output=True)
elapsed = time.time() - start
rss = [l for l in p.stderr.decode().splitlines() if "maximum resident set size" in l]
peak_mb = int(rss[0].split()[0]) / 1024 / 1024 if rss else -1
summary = json.loads(p.stdout)["expenses"] if p.stdout else None
print("lines={} size_mb={:.0f} exit={} seconds={:.1f} peak_rss_mb={:.0f}".format(
    n, size / 1e6, p.returncode, elapsed, peak_mb))
if summary:
    print({k: v for k, v in summary.items() if k != "rejected"}, "rejected:", len(summary["rejected"]))
