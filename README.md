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
