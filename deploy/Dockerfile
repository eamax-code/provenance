# Production image (P1, docs/runbook-hetzner.md). Two stages: the build stage installs the
# dependencies into /opt/venv; the runtime stage copies that venv and the code and runs as a
# non-root user. The base image is pinned by digest: refresh it monthly (security releases
# sooner) with the steps in docs/runbook-hetzner.md, "Image refresh". Build from the repository
# root:  docker build -f deploy/Dockerfile -t provenance:<commit> .
ARG PYTHON_IMAGE=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

FROM ${PYTHON_IMAGE} AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH
WORKDIR /src
COPY pyproject.toml README.md ./
COPY app ./app
RUN pip install .

FROM ${PYTHON_IMAGE} AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH=/opt/venv/bin:$PATH
RUN useradd --create-home --uid 10001 appuser
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
COPY app ./app
COPY scripts ./scripts
COPY site ./site
COPY alembic.ini pyproject.toml ./
# the SEC state volume (SEC_STATE_DIR) mounts here; a new named volume takes this owner. Every
# folder the jobs write to is made here: appuser cannot create one in /app (the daily connections
# job's insider data sets failed without .sec_bulk; tests/unit/test_deploy_files.py)
RUN mkdir -p /app/.sec_cache /app/.sec_bulk /app/.markets_cache /app/.news_cache \
        /var/lib/provenance/sec-state \
    && chown appuser /app/.sec_cache /app/.sec_bulk /app/.markets_cache /app/.news_cache \
        /var/lib/provenance/sec-state
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3).status==200 else 1)"
# the API with two workers; the scheduler and the 8-K poller override the command
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
