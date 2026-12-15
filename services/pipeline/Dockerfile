FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt && useradd --uid 10001 --create-home pipeline
COPY vinpipe ./vinpipe
USER 10001
EXPOSE 8080
CMD ["uvicorn", "vinpipe.api:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]
