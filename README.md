# Hotel Voice Agent

Backend foundation for a single fictional property, Sahyadri Valley Resort.
FastAPI has no routes in this phase. A 404 at the root is expected.

## Setup

Use Docker Desktop or Docker Engine with Compose 2.30+ (raw env files).
Copy `backend/.env.example` to `backend/.env` only if the latter is missing.
Set DATABASE_URL to the unquoted, single-line direct PostgreSQL connection
string for an empty development database. Percent-encode special characters in
credentials. Keep this file private. Use a role with schema creation rights.

The app accepts postgres, postgresql and postgresql+asyncpg schemes.
Use sslmode=require for encrypted hosted connections or verify-full for
certificate and hostname verification with a trusted CA. Use a provider URL
compatible with asyncpg. The channel_binding option is unsupported.
APP_NAME sets the application title, APP_ENV identifies the environment and
DEBUG controls FastAPI debugging. Disable debug outside development.

Run from the repository root. No local Python or PostgreSQL installation is needed.

```sh
docker compose build backend
docker compose run --rm backend python -m unittest discover -s tests
docker compose run --rm backend alembic upgrade head --sql
```

The last command previews SQL offline. Review it before applying migrations.
Then run the following commands against the intended development database.

```sh
docker compose run --rm backend alembic upgrade head
docker compose run --rm backend alembic current
docker compose run --rm backend python -m scripts.seed
docker compose run --rm backend python -m scripts.seed
docker compose up -d backend
docker compose ps
docker compose down
```

The second seed should report zero inserts. Startup never seeds or migrates.
Rebuild after editing source files. The service binds to localhost port 8000.

## Layout and data

- `backend/app/core` loads settings. `app/db` defines metadata and async sessions.
- `backend/app/models` defines the five tables. `backend/alembic/versions`
  holds the schema history. Alembic also maintains its own version table.
  Downgrading the initial revision removes all business tables and their data.
- `backend/data/seed_data.json` contains the property, policies and inventory.
  `backend/scripts/seed.py` generates bookings relative to the first seed date in
  Asia/Kolkata. Prices are INR. Restaurant reservations are free.
- `backend/tests` checks fixtures and URL normalization without connecting.

An empty database should receive 49 business rows. Verify in your SQL console.

```sql
SELECT (SELECT count(*) FROM hotel_info) AS hotels,
       (SELECT count(*) FROM room_types) AS rooms,
       (SELECT count(*) FROM table_types) AS tables,
       (SELECT count(*) FROM bookings WHERE booking_type='room') AS stays,
       (SELECT count(*) FROM bookings WHERE booking_type='table') AS meals,
       (SELECT count(*) FROM callback_requests) AS callbacks;
-- Expected 1, 4, 4, 20, 15, 5
```

Seeding uses stable IDs and skips unique conflicts without changing existing
rows or shifting dates. A conflicting inventory name with a different ID may
cause a foreign key failure. The transaction rolls back on failure.
The script briefly locks inventory and bookings against concurrent writes
and checks overlapping quantities, excluding cancellations. Use demo data
only in development. Availability is not stored.

## Optional Windows virtual environment

If Docker cannot reach an IPv6-only direct endpoint, use the Supabase session
pooler on port 5432 or run from Windows with IPv6 connectivity. From the
repository root in PowerShell, create the environment once and use its interpreter.

```powershell
Set-Location backend
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
$python = (Resolve-Path .venv/Scripts/python.exe).Path
& $python -m unittest discover -s tests
& $python -m alembic upgrade head
& $python -m scripts.seed
& $python -m scripts.seed
& $python -m scripts.verify_seed
```

Run the last check only on a fresh demo database. It compares every seeded
field with the original fixtures and tests invalid writes in rolled-back
transactions. The Docker equivalent is
`docker compose run --rm backend python -m scripts.verify_seed`.
