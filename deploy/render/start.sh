#!/usr/bin/env bash
# Runs nginx, the API and the worker in one container. If any of them exits,
# the others are stopped and the container exits, so Render restarts it.
set -uo pipefail
PORT="${PORT:-10000}"
sed "s/__PORT__/${PORT}/" /app/deploy/nginx.conf > /tmp/nginx.conf

# The API never needs the provider key: only the worker gets it.
# Connection caps keep both processes inside a 30-connection Redis plan.
(cd /app/server && exec env -u GROQ_API_KEY REDIS_MAX_CONNECTIONS="${API_REDIS_MAX_CONNECTIONS:-16}" \
  /opt/api/bin/uvicorn main:api --host 127.0.0.1 --port 3500 \
  --proxy-headers --forwarded-allow-ips 127.0.0.1 --no-server-header) &
(cd /app/worker && exec env REDIS_MAX_CONNECTIONS="${WORKER_REDIS_MAX_CONNECTIONS:-6}" \
  /opt/worker/bin/python main.py) &
nginx -c /tmp/nginx.conf -g 'daemon off;' &

stop() { kill -TERM $(jobs -p) 2>/dev/null; wait; }
trap 'stop; exit 0' TERM INT
wait -n
echo "start.sh: a process exited (status $?); stopping the container" >&2
stop
exit 1
