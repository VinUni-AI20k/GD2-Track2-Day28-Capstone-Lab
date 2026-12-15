FROM python:3.12-slim
WORKDIR /app
COPY services/mcp-data/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared/ shared/
COPY services/mcp-data/mcp_data/ mcp_data/
USER 65534:65534
CMD ["python", "-m", "uvicorn", "mcp_data.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
