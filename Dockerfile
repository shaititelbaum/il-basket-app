# syntax=docker/dockerfile:1

FROM python:3.14-slim AS builder

WORKDIR /build
COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

FROM python:3.14-slim AS runtime

RUN groupadd --system app && useradd --system --gid app app
WORKDIR /app

COPY --from=builder /install /usr/local
RUN find /usr/local /usr/lib -depth -iname "*setuptools*" -exec rm -rf {} + 2>/dev/null || true \
    && rm -rf /usr/local/lib/python*/ensurepip
COPY app ./app

USER app
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
