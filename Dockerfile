# B5：容器化 serve。build：docker build -t expense .
# run：docker run --rm -p 18080:18080 expense   （預設 mock 模式；真實模式加 -e EXPENSE_LLM= -e LLM_API_KEY=... -e LLM_MODEL=...）
FROM python:3.9-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY expense ./expense
COPY employees.csv rates.csv mock-llm.json ./
ENV EXPENSE_LLM=mock \
    EXPENSE_MOCK_FILE=/app/mock-llm.json \
    PYTHONUNBUFFERED=1
EXPOSE 18080
CMD ["python", "-m", "expense", "serve", "--port", "18080", "--employees", "employees.csv", "--rates", "rates.csv", "--host", "0.0.0.0"]
