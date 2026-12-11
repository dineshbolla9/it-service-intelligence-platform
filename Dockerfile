# syntax=docker/dockerfile:1
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    ITSI_LOG_FORMAT=json

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-deps -e .

COPY dbt ./dbt
COPY dashboard ./dashboard
COPY docker/entrypoint.sh /entrypoint.sh

RUN useradd --create-home appuser && mkdir -p /app/data /app/reports && chown -R appuser /app /entrypoint.sh
USER appuser

EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')"

ENTRYPOINT ["/entrypoint.sh"]
