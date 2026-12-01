# Scout

Self-hosted AI sales research agent. See `PRD.md` for the product spec.

## Run it

```
docker compose up --build
```

Starts postgres, redis, api (:8000), worker and web (:3000). Open http://localhost:3000 and
the page shows `API: ok`. Database migrations run automatically when the api starts.

> Removing the database volume (`docker compose down -v`) deletes all data.
> Back up first: `docker compose exec postgres pg_dump -U scout scout > backup.sql`

## Layout

- `backend/` Python (uv): FastAPI api, arq worker, migrations, tests
- `web/` React + TypeScript + Vite (pnpm)
- `prompts/` versioned prompts, `evals/` eval fixtures and runner

## Tests

Backend tests call the REST API in-process against real Postgres and Redis, with jobs run
inline and fakes for the external ports (`scout.testing.fakes`):

```
docker compose up -d postgres redis
cd backend && uv sync && uv run pytest
cd ../web && pnpm install && pnpm test
```

Override connection strings with `SCOUT_DATABASE_URL` / `SCOUT_REDIS_URL`.

Watchlists: the worker re-researches watchlisted Companies every
`SCOUT_WATCHLIST_REFRESH_INTERVAL_HOURS` (default 168 = weekly) and emails a digest of new
Signals over SMTP (`SCOUT_SMTP_HOST`, `SCOUT_SMTP_PORT`, `SCOUT_SMTP_USERNAME`,
`SCOUT_SMTP_PASSWORD`, `SCOUT_SMTP_STARTTLS`, `SCOUT_SMTP_FROM`; digest links use
`SCOUT_PUBLIC_URL`). Locally, Mailpit catches the mail: open http://localhost:8025. The
Watchlists page has a "Refresh now" button that runs the job for your own watchlists at once.

HubSpot (optional): Settings -> Integrations connects a HubSpot account over OAuth. Set
`SCOUT_SECRET_KEY` (a Fernet key; generate one with
`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`) to
encrypt stored tokens, and `SCOUT_HUBSPOT_CLIENT_ID` / `SCOUT_HUBSPOT_CLIENT_SECRET` from a HubSpot
public app whose redirect URL is `<SCOUT_PUBLIC_URL>/api/v1/integrations/hubspot/callback`.
Without them everything else works as before.
