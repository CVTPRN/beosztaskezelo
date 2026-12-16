FROM python:3.12-slim
WORKDIR /app
# DejaVu fonts: Hungarian characters in the PDF exports
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home app && mkdir -p /app/data && chown app:app /app/data
COPY alembic.ini .
COPY alembic alembic
COPY backend backend
COPY frontend frontend
COPY scripts scripts
USER app
EXPOSE 8000
# Inside the container the app listens on all interfaces; what is reachable from outside is decided
# by the published port in docker-compose.yml (127.0.0.1 by default). BIND_ADDR tells the app which
# host address the port is published on, so it can refuse network exposure with the default password.
CMD ["python","-m","uvicorn","backend.app:app","--host","0.0.0.0","--port","8000"]
