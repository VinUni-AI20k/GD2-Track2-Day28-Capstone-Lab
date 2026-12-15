# Build context = thu muc goc repo (de COPY libs/authz dung chung), xem compose/knowledge.yaml.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY libs/authz /libs/authz
RUN pip install --no-cache-dir /libs/authz
COPY services/mcp-knowledge/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY services/mcp-knowledge/server.py .
USER 65534:65534
EXPOSE 8000
CMD ["python", "server.py"]
