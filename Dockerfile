FROM node:22-alpine AS web
WORKDIR /app
COPY web/ ./web/
RUN cd web && npm ci && npm run build

FROM python:3.12-slim AS builder
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src/ ./src/
COPY --from=web /app/src/kblint/server/static ./src/kblint/server/static
RUN pip wheel --no-deps -w /dist .

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/kblint \
    KBLINT_HOME=/home/kblint/.kblint
RUN groupadd --system kblint \
    && useradd --system --gid kblint --create-home --home-dir /home/kblint --shell /usr/sbin/nologin kblint \
    && mkdir -p /home/kblint/.kblint \
    && chown -R kblint:kblint /home/kblint
WORKDIR /data
COPY --from=builder /dist /dist
RUN pip install --no-cache-dir /dist/kblint-*.whl && rm -rf /dist
USER kblint
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 CMD python -c "import urllib.request, sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3).status == 200 else 1)"
CMD ["kblint", "serve", "--host", "0.0.0.0", "--port", "8000"]
