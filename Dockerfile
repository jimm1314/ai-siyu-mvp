# API / worker 共用镜像：Python 3.12 + 依赖锁定。本地模拟，不含密钥。
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app:/app/packages/domain:/app/packages/application:/app/packages/persistence:/app/adapters:/app/apps/api:/app/apps/worker

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-wqy-zenhei \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini pyproject.toml ./
COPY migrations ./migrations
COPY packages ./packages
COPY adapters ./adapters
COPY apps/api ./apps/api
COPY apps/worker ./apps/worker
COPY tests ./tests
COPY ops ./ops

RUN mkdir -p /data/private

EXPOSE 8000
CMD ["uvicorn", "app.main:create_local_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
