已完成共用規則與 `validate`，提供可重用的 `load_all()`、`check_claim()`。未 commit，未修改禁止變更的檔案。

修改／新增共 12 個檔案，均在 `expense/`：
`args.py`、`claims.py`、`cli.py`、`commands.py`、`employees.py`、`errors.py`、`formats.py`、`jsonout.py`、`jsonparse.py`、`rates.py`、`readers.py`、`text.py`。

指定測試：
```text
143 passed in 7.40s
```

完整 `.venv/bin/python -m pytest -q`：
```text
73 failed, 143 passed, 1 deselected in 9.00s
```

完整測試的失敗均來自額外出現的 `test_categorize.py`；依本任務限制，保留分類功能樁，未擴充實作。