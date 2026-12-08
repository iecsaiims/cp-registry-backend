FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY *.py ./
COPY data ./data

RUN useradd --create-home --uid 10001 app && mkdir -p /data/uploads && chown app /data/uploads
USER app
ENV STORAGE_DIR=/data/uploads

EXPOSE 8001
# One worker: startup seeds the first Faculty account and syncs the data dictionary.
# Trust X-Forwarded-For from any peer: only nginx can reach this container in the compose network.
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8001", "--proxy-headers", "--forwarded-allow-ips", "*"]
