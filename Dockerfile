# syntax=docker/dockerfile:1
FROM node:22-alpine AS web
WORKDIR /app
COPY web/package.json web/package-lock.json ./web/
RUN --mount=type=cache,target=/root/.npm cd web && npm ci --no-audit --no-fund
COPY web/ ./web/
RUN cd web && npm run build

FROM python:3.12-slim AS runtime
ARG KBLINT_UID=1000
ARG KBLINT_GID=1000
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/kblint \
    KBLINT_HOME=/home/kblint/.kblint
RUN groupadd --gid ${KBLINT_GID} kblint \
    && useradd --uid ${KBLINT_UID} --gid kblint --create-home --home-dir /home/kblint --shell /usr/sbin/nologin kblint \
    && mkdir -p /home/kblint/.kblint /out \
    && chown -R kblint:kblint /home/kblint /out
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src/ ./src/
COPY --from=web /app/src/kblint/server/static ./src/kblint/server/static
RUN pip install --no-cache-dir .
USER kblint
WORKDIR /out
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 CMD python -c "import urllib.request, sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3).status == 200 else 1)"
ENTRYPOINT ["kblint"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8000"]
