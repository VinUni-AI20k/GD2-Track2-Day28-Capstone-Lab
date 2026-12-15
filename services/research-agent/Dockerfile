FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app/common
WORKDIR /app
COPY common/requirements.txt common/requirements.txt
RUN pip install --no-cache-dir -r common/requirements.txt
COPY common/ common/
COPY research-agent/app.py app.py
USER 65534
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
