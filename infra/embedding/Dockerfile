FROM python:3.11-slim
RUN pip install --no-cache-dir --disable-pip-version-check \
    numpy==2.2.6 onnxruntime==1.22.1 tokenizers==0.21.4 fastapi==0.116.1 uvicorn==0.35.0
WORKDIR /app
COPY app.py .
USER 65534:65534
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
