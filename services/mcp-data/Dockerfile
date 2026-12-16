FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY libs/authz /libs/authz
RUN pip install --no-cache-dir /libs/authz
COPY services/mcp-data/pyproject.toml /app/pyproject.toml
RUN pip install --no-cache-dir .
COPY services/mcp-data/app /app/app
USER 65534:65534
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
