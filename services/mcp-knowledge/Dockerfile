FROM python:3.12-slim
WORKDIR /app
COPY services/mcp-knowledge/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared/ shared/
COPY services/mcp-knowledge/mcp_knowledge/ mcp_knowledge/
USER 65534:65534
CMD ["python", "-m", "uvicorn", "mcp_knowledge.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
