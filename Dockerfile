# 容器化 serve（Python 3.12+、非 root 執行、內建 HEALTHCHECK）
# build：docker build -t expense .
# run：docker run --rm -p 18080:18080 expense   （預設 mock 模式；真實模式加 -e EXPENSE_LLM= -e LLM_API_KEY=... -e LLM_MODEL=...）
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin appuser

COPY expense ./expense
COPY employees.csv rates.csv mock-llm.json ./
RUN chown -R appuser:appuser /app

ENV EXPENSE_LLM=mock \
    EXPENSE_MOCK_FILE=/app/mock-llm.json \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER appuser
EXPOSE 18080

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:18080/health', timeout=2)"

CMD ["python", "-m", "expense", "serve", "--port", "18080", "--employees", "employees.csv", "--rates", "rates.csv", "--host", "0.0.0.0"]
