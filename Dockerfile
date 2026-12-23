FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DB_PATH=/tmp/measurements.db

WORKDIR /app

COPY app ./app

EXPOSE 8000

HEALTHCHECK --interval=5s --timeout=3s --start-period=5s --retries=5 \
    CMD ["python3", "-c", "import json, sys, urllib.request; resp = urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2); payload = json.loads(resp.read().decode('utf-8')); sys.exit(0 if resp.status == 200 and payload.get('status') == 'ok' else 1)"]

CMD ["python3", "-m", "app.server"]
