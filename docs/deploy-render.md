# Deploy for free: Render + Redis Cloud

Redis Cloud's free plan says it needs no card. Render's free web services
haven't required one in the past, but check when you sign up. The whole app runs as **one Render web service**:
nginx serves the client and proxies `/api`, and the API and the worker run
next to it. Render's free plan has no background workers, so they can't be
separate services. Redis Cloud's free database holds the data.

```
browser ──HTTPS──▶ Render (free web service, one container)
                     nginx :$PORT ─▶ API :3500 (127.0.0.1)
                     worker ─────────────▶ Groq
                         │                  │
                         └──── Redis Cloud (free, 30 MB) ◀┘
```

Files: `render.yaml` (the Blueprint), `deploy/render/` (Dockerfile, nginx
config, start script).

## 1. Create the Redis database

1. Sign up at [redis.io/try-free](https://redis.io/try-free/).
2. Create the **free** database. Choose **AWS, us-east-1** (Virginia,
   next to the Render region in `render.yaml`) and the newest Redis version
   offered (8.x).
3. Open the database page and copy two values:
   - **Public endpoint**, for example
     `redis-12345.c1.us-east-1-2.ec2.redns.redis-cloud.com:12345` (this is
     `REDIS_URL`);
   - the **default user's password** (this is `REDIS_PASSWORD`).

The app needs Redis's JSON type. If the database lacks it, the deploy fails
at startup with `This Redis has no JSON support`. Redis 8 includes it.

## 2. Create a Groq key for the deployment

Create a new key at [console.groq.com/keys](https://console.groq.com/keys).
Every key in a Groq organisation shares the same daily quota, so the public
app, your local development and the evals all draw from one budget.

## 3. Create the Render service

1. Sign up at [render.com](https://render.com) with GitHub.
2. **New → Blueprint**. Pick `Ukashatu40/fullstack-ai-chatbot` and the
   branch that contains `render.yaml`.
3. Render asks for the three secrets: `REDIS_URL` (the endpoint, `host:port`),
   `REDIS_PASSWORD` and `GROQ_API_KEY`. Paste them there, and nowhere else.
4. **Apply**. The first build takes several minutes. The app's address is
   `https://tessel-….onrender.com`, shown on the service page.

Every push to that branch redeploys.

## 4. Check it

- `https://<app>/api/health` returns `{"status":"ok","redis":"up"}`.
- `https://<app>/api/meta` shows the model and `"workers_online": 1`.
- Send a message in the app. If a reply fails, the service's **Logs** tab
  shows the reason. Logs never include message text or keys.

## Limits set for a public demo

All are environment variables in `render.yaml`; change them there or in the
Render dashboard.

| Setting | Value | Why |
|---|---|---|
| `RATE_LIMIT_PER_MINUTE` | 6 per user | Groq's free tier allows 8,000 tokens a minute for the whole app |
| `RATE_LIMIT_PER_DAY` | 30 per user | One user can't use up the day |
| `RATE_LIMIT_GLOBAL_PER_DAY` | 150 for everyone | Stays under Groq's 200,000 tokens a day; past it, users see "Tessel has used today's message allowance for everyone" instead of provider errors |
| Workspaces per IP | 20 per hour (default) | Limits fake workspaces |
| `RETENTION_DAYS` | 14 | The database is 30 MB |
| `WORKER_FLUSH_INTERVAL_S` | 0.1 | Fewer Redis writes per reply; the free database is throttled at about 100 operations a second |
| Redis connections | API 16, worker 6 (in `start.sh`) | The free database allows 30 |

## What to expect on the free plans

- **Sleep.** Render stops the service after 15 minutes without requests.
  The next visit waits while it starts, up to about a minute. An open tab
  keeps it awake.
- **Concurrency.** Up to 8 replies are generated at once. Further replies
  wait, and fail with "No assistant worker picked up the request" if none
  frees up within 20 s. Groq's free tier allows less than that anyway.
- **Storage.** 30 MB is a few thousand conversations. When it fills up,
  Redis Cloud's eviction policy decides what happens; check it on the
  database page.
- **No failover or backups** on the free database.
- **Encryption between Render and Redis.** If the free database offers TLS,
  set `REDIS_URL` to the full `rediss://default:<password>@host:port` form
  instead. Otherwise conversation data crosses the internet unencrypted
  between Render and Redis Cloud. That's acceptable for a demo, not for
  private data.
- **Client IP.** Render's `X-Forwarded-For` keeps whatever the client sent
  and ends with a changing internal address (`fake, client, Cloudflare,
  10.x`), so neither end can be trusted. Render's edge overwrites
  `True-Client-IP` with the real client address. nginx passes that to the
  API, which bases the per-IP workspace limit on it. Render doesn't document
  this, so it was tested on the live app (2026-12-05): with forged
  `X-Forwarded-For` values, the limit held at 20. After that, a forged
  `True-Client-IP`, alone or with a forged `X-Forwarded-For`, was still
  refused. A first version that used the last `X-Forwarded-For` entry had
  let all 22 forged requests through.

## Verified locally before release

The Render image was built and run with Render-like limits: 512 MB memory,
0.1 CPU, a Redis capped at 30 connections, and the mock model.

- Startup: about 27 s to healthy. Memory: 73 MB.
- Streaming: incremental (161 events over 16.6 s), and the reply is saved.
- Security headers: CSP, HSTS, `nosniff`. API docs are disabled. Deep links
  load the app.
- Limits:
  - the per-user minute limit applies;
  - a forged `X-Forwarded-For` can't bypass the workspace limit;
  - another client is unaffected;
  - the app-wide cap has an automated test.
- Concurrency: 10 users at once peaked at 23 of 30 Redis connections, with
  none rejected. 8 replies completed; 2 waited beyond 20 s behind 16-second
  mock replies, as described under "Concurrency" above.
- The provider key is not visible to the API process.
- If any process dies, the container exits so Render restarts it.
  Shutdown on deploy is clean.
- A Redis without JSON fails at startup with a clear message.
