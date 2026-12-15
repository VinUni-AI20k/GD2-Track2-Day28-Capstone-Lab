FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY services/pipeline/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home pipeline
COPY services/pipeline/app ./app
USER 10001
EXPOSE 28116
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "28116", "--workers", "1"]
