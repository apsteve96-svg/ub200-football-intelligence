FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UB200_ENV=production UB200_DB_PATH=/data/ub200_intelligence.db
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
COPY scripts ./scripts
COPY config ./config
RUN pip install --no-cache-dir . fastapi uvicorn[standard] && mkdir -p /data && useradd --create-home --uid 10001 ub200 && chown -R ub200:ub200 /app /data
USER ub200
EXPOSE 8000
CMD ["sh","-c","python -c 'from ub200_intelligence.storage import SQLiteStore; SQLiteStore(\"/data/ub200_intelligence.db\")' && exec uvicorn ub200_intelligence.api.main:app --host 0.0.0.0 --port 8000"]
