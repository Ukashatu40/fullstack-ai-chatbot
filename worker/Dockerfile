FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SKIP_DOTENV=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py ./
COPY src ./src
RUN useradd --system --uid 10001 app
USER app
# SIGTERM lets in-flight generations finish (up to 30 s) before exit.
STOPSIGNAL SIGTERM
CMD ["python", "main.py"]
