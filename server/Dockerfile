# Build stage
FROM python:3.12-alpine AS builder

WORKDIR /build

RUN apk add --no-cache gcc musl-dev

COPY pyproject.toml README.md ./
COPY telegram_mcp/ ./telegram_mcp/

RUN pip install --no-cache-dir --target=/build/deps .

# Runtime stage
FROM python:3.12-alpine

WORKDIR /app

RUN apk add --no-cache curl

COPY --from=builder /build/deps /usr/local/lib/python3.12/site-packages
COPY telegram_mcp/ ./telegram_mcp/
COPY landing/ ./landing/

ENV PYTHONUNBUFFERED=1
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD curl -sf http://localhost:8000/health || exit 1

CMD ["python", "-m", "telegram_mcp", "--http", "--host", "0.0.0.0", "--port", "8000"]
