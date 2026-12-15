# syntax=docker/dockerfile:1
# Clinical reconciliation: pipeline CLI and read-only API. Synthetic data only.
# Default command serves the API. The pipeline runs from the same image (see docker-compose.yml).
# PySpark is not in this image (it needs a JRE); the Spark job runs on Databricks. See infra/README.md.

FROM python:3.13-slim AS build
WORKDIR /src
RUN pip install --no-cache-dir build==1.6.1
COPY pyproject.toml README.md LICENSE ./
COPY clinical_recon ./clinical_recon
COPY scripts ./scripts
COPY reference ./reference
COPY dbt_recon ./dbt_recon
RUN python -m build --wheel --outdir /dist .

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    RECON_DB=/data/recon.duckdb \
    DBT_SEND_ANONYMOUS_USAGE_STATS=False
RUN useradd --create-home --uid 10001 recon && mkdir /data && chown recon /data
COPY --from=build /dist/*.whl /tmp/
RUN whl="$(ls /tmp/clinical_recon-*.whl)" && pip install "${whl}[dbt,api]" && rm /tmp/*.whl
USER recon
WORKDIR /home/recon
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"
CMD ["recon-api", "--host", "0.0.0.0", "--port", "8000"]
