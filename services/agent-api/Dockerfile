FROM python:3.12-slim

WORKDIR /app

COPY libs/authz /libs/authz
COPY libs/mcpgw /libs/mcpgw
RUN pip install --no-cache-dir /libs/authz /libs/mcpgw

COPY services/agent-api/pyproject.toml /app/pyproject.toml
RUN pip install --no-cache-dir .

COPY services/agent-api/app /app/app

EXPOSE 28101
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "28101"]
