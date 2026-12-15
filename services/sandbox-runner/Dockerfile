FROM python:3.12-slim

WORKDIR /app

COPY services/sandbox-runner/pyproject.toml /app/pyproject.toml
RUN pip install --no-cache-dir .

COPY services/sandbox-runner/app /app/app

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
