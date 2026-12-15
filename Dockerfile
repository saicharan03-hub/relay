# ---- stage 1: build the React app ----
FROM node:20-alpine AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- stage 2: slim Python runtime serving API + built UI ----
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 RELAY_DATABASE_URL=sqlite:////data/relay.db RELAY_STATIC_DIR=/app/frontend/dist HOST=0.0.0.0
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY --from=web /web/dist /app/frontend/dist
RUN useradd -m relay && mkdir /data && chown relay /data
USER relay
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/api/health')"
CMD ["python", "run.py"]
