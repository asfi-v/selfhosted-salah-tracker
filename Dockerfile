FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/app/data \
    PORT=5022

WORKDIR /app

# Create non-root user matching common Linux host UID/GID (1000:1000)
RUN groupadd -g 1000 appuser && \
    useradd -u 1000 -g 1000 -m -s /usr/sbin/nologin appuser

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY run.py .
COPY tracker/ ./tracker/
COPY templates/ ./templates/
COPY static/ ./static/

RUN mkdir -p /app/data && chown -R appuser:appuser /app

USER appuser

EXPOSE 5022

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c 'import os, urllib.request; urllib.request.urlopen("http://127.0.0.1:" + os.environ.get("PORT", "5022") + "/healthz", timeout=4)'

CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-5022} --workers 2 --threads 4 --timeout 30 --access-logfile - --error-logfile - run:app"]
