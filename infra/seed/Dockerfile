FROM python:3.12-slim
RUN pip install --no-cache-dir 'psycopg[binary]==3.2.9' \
    && useradd --uid 10001 --create-home seed
WORKDIR /app
COPY data-gen/generate.py /app/generate.py
COPY infra/seed/seed.py /app/seed.py
USER seed
CMD ["python", "/app/seed.py"]
