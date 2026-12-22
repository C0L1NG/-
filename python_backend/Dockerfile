FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY python_backend/requirements.txt python_backend/constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY python_backend/app ./app
COPY python_backend/migrations ./migrations
COPY python_backend/tools/migrate.py python_backend/tools/ops.py python_backend/tools/refund_recovery.py ./tools/
COPY python_backend/main.py python_backend/alembic.ini ./
RUN python -m compileall -q app tools migrations main.py && useradd --create-home app
USER app
EXPOSE 3000
HEALTHCHECK --interval=10s --timeout=6s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:3000/health/ready', timeout=5).close()"]
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "3000", "--no-access-log"]
