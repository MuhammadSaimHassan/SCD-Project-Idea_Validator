ARG PYTHON_IMAGE=python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1

FROM ${PYTHON_IMAGE} AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build
COPY requirements-runtime.txt .
RUN python -m pip install --prefix=/install -r requirements-runtime.txt

FROM ${PYTHON_IMAGE} AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    CONFIG_DIR=/app/config \
    RUBRICS_DIR=/app/rubrics \
    AGENTOPS_TRACE_DIR=/app/data/traces

WORKDIR /app
COPY --from=builder /install/ /usr/local/
COPY shared/ ./shared/
COPY services/ ./services/
COPY jobs/ ./jobs/
COPY eval/ ./eval/
COPY config/ ./config/
COPY rubrics/ ./rubrics/
COPY prompts/ ./prompts/
COPY schemas/ ./schemas/

RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app app \
    && mkdir -p /app/data/traces /app/data/snapshot \
    && chown -R app:app /app

ARG APP_MODULE
ENV APP_MODULE=${APP_MODULE}
ARG SNAPSHOT_FIXTURE=none
RUN if [ "$SNAPSHOT_FIXTURE" = "fixture" ]; then \
      mkdir -p /app/data/snapshot \
      && cp /app/eval/retrieval/eval_cards.jsonl /app/data/snapshot/cards.jsonl \
      && chown -R app:app /app/data/snapshot; \
    fi

USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import json; from urllib.request import urlopen; response = json.load(urlopen('http://127.0.0.1:8000/ready', timeout=2)); raise SystemExit(0 if response.get('status') == 'ready' else 1)"
CMD ["sh", "-c", "exec uvicorn ${APP_MODULE}:app --host 0.0.0.0 --port 8000"]
