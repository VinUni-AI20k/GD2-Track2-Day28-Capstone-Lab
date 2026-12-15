FROM python:3.12-slim
WORKDIR /app
COPY services/research-agent/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY shared/ shared/
COPY services/research-agent/research_agent/ research_agent/
USER 65534:65534
CMD ["python", "-m", "uvicorn", "research_agent.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
