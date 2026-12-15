FROM python:3.12-slim
WORKDIR /app
COPY services/agent-api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared/ shared/
COPY services/agent-api/ agent_api/
USER 65534:65534
CMD ["python", "-m", "uvicorn", "main:app", "--app-dir", "agent_api", "--host", "0.0.0.0", "--port", "8000"]
