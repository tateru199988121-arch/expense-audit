#!/usr/bin/env bash
# 用 mock 模式與官方 mock 檔，對題目資料產生 sample-output/（可逐位元組重現）。
# 用法：scripts/make_sample.sh
set -u
cd "$(dirname "$0")/.."
PY="${PY:-.venv/bin/python}"
mkdir -p sample-output
unset LLM_API_KEY LLM_MODEL LLM_PROVIDER LLM_BASE_URL
export EXPENSE_LLM=mock EXPENSE_MOCK_FILE=mock-llm.json
F=(--expenses expenses.jsonl --employees employees.csv --rates rates.csv)
"$PY" -m expense validate "${F[@]}" > sample-output/validate.json; v=$?
"$PY" -m expense categorize "${F[@]}" --out sample-output/categories.jsonl > sample-output/categorize.json; c=$?
"$PY" -m expense audit "${F[@]}" --categories sample-output/categories.jsonl > sample-output/audit.json; a=$?
printf 'validate %s\ncategorize %s\naudit %s\n' "$v" "$c" "$a" > sample-output/exit-codes.txt
cat sample-output/exit-codes.txt
