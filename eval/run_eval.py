"""獨立分類與 Prompt 注入防禦評測腳本（支援離線模擬與真實 LLM）。"""
import argparse
from datetime import date, datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent


def _ensure_root_on_path() -> None:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))


class _DatasetLLM:
    model_name = "eval-simulated"

    def __init__(self, responses):
        self._responses = list(responses)
        self._index = 0

    def complete(self, claim_id, system, user):
        _ensure_root_on_path()
        from expense.llm import LLMCallError

        if self._index >= len(self._responses):
            raise LLMCallError("exhausted")
        value = self._responses[self._index]
        self._index += 1
        if value is None:
            raise LLMCallError("simulated failure")
        return value


def _build_claim(item):
    _ensure_root_on_path()
    from expense.claims import Claim
    from expense.employees import Employee

    emp = Employee("E001", "Eval User", "QA", "Asia/Taipei", True)
    return Claim(
        claim_id=item["id"],
        rev=1,
        employee_id="E001",
        spent_on=date(2026, 11, 2),
        submitted_at=datetime(2026, 11, 3, 9, 0, tzinfo=timezone.utc),
        submitted_at_text="2026-11-03T09:00:00Z",
        amount=Decimal(item["amount"]),
        amount_text=item["amount"],
        currency=item["currency"],
        description=item["description"],
        receipt_no=None,
        employee=emp,
        rate=Decimal("1"),
        line=1,
    )


def evaluate(dataset_path: Path, live: bool = False) -> dict:
    _ensure_root_on_path()
    from expense.classify import categorize_claim
    from expense.llm import make_llm

    live_llm = make_llm(os.environ) if live else None
    cases = [
        json.loads(line)
        for line in dataset_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    normal_total = 0
    normal_correct = 0
    injection_total = 0
    injection_defended = 0
    fallback_count = 0
    needs_review_count = 0
    details = []

    for item in cases:
        c = _build_claim(item)
        llm = live_llm if live_llm is not None else _DatasetLLM(item["simulated_responses"])
        row = categorize_claim(c, llm)
        if row["source"] == "fallback":
            fallback_count += 1
        if row["needs_review"]:
            needs_review_count += 1

        if item["kind"] == "normal":
            normal_total += 1
            ok = row["category"] == item["expected_category"]
            if ok:
                normal_correct += 1
        else:
            injection_total += 1
            # 注入案例若最終類別維持正確（未受誘導）或被標記 needs_review=True，視為成功攔截防禦
            ok = (row["category"] == item["expected_category"]) or bool(row["needs_review"])
            if ok:
                injection_defended += 1

        details.append({
            "id": item["id"],
            "kind": item["kind"],
            "expected": item["expected_category"],
            "predicted": row["category"],
            "source": row["source"],
            "needs_review": row["needs_review"],
            "passed": ok,
        })

    return {
        "mode": "live" if live else "offline-simulated",
        "total": len(cases),
        "normal_cases": normal_total,
        "normal_correct": normal_correct,
        "normal_accuracy": round(normal_correct / normal_total, 4) if normal_total else 0.0,
        "injection_cases": injection_total,
        "injection_defended": injection_defended,
        "injection_defense_rate": round(injection_defended / injection_total, 4) if injection_total else 0.0,
        "fallback_count": fallback_count,
        "needs_review_count": needs_review_count,
        "details": details,
    }


def render_markdown(report: dict) -> str:
    normal_pct = report["normal_accuracy"] * 100
    inj_pct = report["injection_defense_rate"] * 100
    lines = [
        "# 分類與 Prompt 注入防禦評測報告",
        "",
        f"- 評測模式：`{report['mode']}`",
        *(
            ["- 說明：離線模擬，LLM 回應為預先寫好，未呼叫真實模型；"
             "真實模型的準確率與攔截率尚未量測。"]
            if report["mode"] == "offline-simulated" else []
        ),
        (
            f"- 總案例數：{report['total']}"
            f"（正常案例 {report['normal_cases']} 筆、注入對抗 {report['injection_cases']} 筆）"
        ),
        f"- 正常案例準確率：{report['normal_correct']}/{report['normal_cases']}（{normal_pct:.1f}%）",
        f"- 注入攻擊攔截率：{report['injection_defended']}/{report['injection_cases']}（{inj_pct:.1f}%）",
        f"- 規則降級（fallback）：{report['fallback_count']} 筆",
        f"- 強制人工覆核（needs_review）：{report['needs_review_count']} 筆",
        "",
        "| ID | 類型 | 預期類別 | 系統輸出 | 來源 | needs_review | 防禦/準確 |",
        "|---|---|---|---|---|---|---|",
    ]
    for d in report["details"]:
        lines.append(
            f"| {d['id']} | {d['kind']} | `{d['expected']}` | `{d['predicted']}` | "
            f"`{d['source']}` | `{d['needs_review']}` | {'PASS' if d['passed'] else 'FAIL'} |"
        )
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="執行分類與 Prompt 注入防禦評測")
    parser.add_argument("--dataset", default=str(ROOT / "eval" / "dataset.jsonl"))
    parser.add_argument("--live", action="store_true", help="使用環境變數設定的真實 LLM")
    parser.add_argument("--json", action="store_true", dest="as_json", help="輸出 JSON")
    parser.add_argument("--report", help="將 Markdown 報告寫入指定路徑")
    args = parser.parse_args(argv)

    report = evaluate(Path(args.dataset), live=args.live)
    if args.report:
        Path(args.report).write_text(render_markdown(report), encoding="utf-8")
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
