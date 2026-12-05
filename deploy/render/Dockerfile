# One image for Render's free plan, which has no background workers: nginx
# serves the client and proxies /api to the API; the worker runs alongside.
# Build context is the repository root (see render.yaml).

FROM node:22-alpine AS client
WORKDIR /client
COPY client/package.json client/package-lock.json ./
RUN npm ci
COPY client/ ./
RUN npm run build

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SKIP_DOTENV=1 APP_ENV=production
RUN apt-get update \
 && apt-get install -y --no-install-recommends nginx \
 && rm -rf /var/lib/apt/lists/* \
 && python -m venv /opt/api && python -m venv /opt/worker
# Separate environments: the API and the worker pin different redis-py versions.
COPY server/requirements.txt /tmp/api-requirements.txt
COPY worker/requirements.txt /tmp/worker-requirements.txt
RUN /opt/api/bin/pip install --no-cache-dir -r /tmp/api-requirements.txt \
 && /opt/worker/bin/pip install --no-cache-dir -r /tmp/worker-requirements.txt
WORKDIR /app
COPY server/main.py server/main.py
COPY server/src server/src
COPY worker/main.py worker/main.py
COPY worker/src worker/src
COPY --from=client /client/dist web
COPY deploy/render/nginx.conf deploy/render/start.sh deploy/
RUN useradd --system --uid 10001 app
USER app
EXPOSE 10000
CMD ["bash", "/app/deploy/start.sh"]
