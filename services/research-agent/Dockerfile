FROM python:3.12-slim

WORKDIR /app

COPY libs/authz /libs/authz
COPY libs/mcpgw /libs/mcpgw
RUN pip install --no-cache-dir /libs/authz /libs/mcpgw

COPY services/research-agent/pyproject.toml /app/pyproject.toml
RUN pip install --no-cache-dir .

COPY services/research-agent/app /app/app

EXPOSE 28111
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "28111"]
