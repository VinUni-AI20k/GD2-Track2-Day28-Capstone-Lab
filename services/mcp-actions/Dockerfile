FROM python:3.12-slim

WORKDIR /app

COPY libs/authz /libs/authz
RUN pip install --no-cache-dir /libs/authz

COPY services/mcp-actions/pyproject.toml /app/pyproject.toml
RUN pip install --no-cache-dir .

COPY services/mcp-actions/app /app/app

EXPOSE 28114
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "28114"]
