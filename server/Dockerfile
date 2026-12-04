FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SKIP_DOTENV=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py ./
COPY src ./src
RUN useradd --system --uid 10001 app
USER app
EXPOSE 3500
# --proxy-headers: trust X-Forwarded-For from the reverse proxy so per-IP
# limits see the real client. Narrow FORWARDED_ALLOW_IPS to your proxy.
CMD ["sh", "-c", "exec uvicorn main:api --host 0.0.0.0 --port 3500 --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-127.0.0.1}\" --no-server-header"]
