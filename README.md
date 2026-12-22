# Hotel Voice Agent

Backend foundation for a single fictional property, Sahyadri Valley Resort.
FastAPI has no routes in this phase. A 404 at the root is expected.

## Arya text console

Use this section with an already migrated development database. The console
does not migrate or seed it. It needs no LiveKit server, microphone or speakers.
Configure the following entries in `backend/.env` and keep that file private.

| Setting | Purpose |
| --- | --- |
| DATABASE_URL | PostgreSQL URL accessible from the backend process |
| GROQ_API_KEY, GROQ_MODEL | Primary provider and model, default `openai/gpt-oss-120b` |
| GEMINI_API_KEY, GEMINI_MODEL | Secondary provider and model, default `gemini-3.8-flash` |
| LLM_TIMEOUT_SECONDS | Per-provider first response deadline, default 8 seconds |
| CALL_IDLE_SECONDS | Time between turns before clearing the call, default 300 seconds |

Use the [Supabase Connect panel](https://supabase.com/docs/guides/database/connecting-to-postgres)
to get the Session pooler URL on port 5432 if the direct host is IPv6-only and
Docker reports network unreachable. Copy the whole pooler URL, including its
project-specific username, and use the percent-encoded database password.
A database error produces a generic greeting and a safe tool error.

From the repository root, run the following commands.

```sh
docker compose build backend
docker compose run --rm backend python -m scripts.chat
```

From an activated Python 3.12 environment in `backend`, the equivalent command
is `python -m scripts.chat` after installing `requirements.txt`. Use Docker if
Windows blocks LiveKit's native library. No model keys are needed for the initial
greeting. One configured key enables a single provider. Both enable fallback.
Subsequent turns send conversation history and tool schemas to the selected
provider and can consume quota. Use synthetic guest details while testing.

Try "Hello", "Do you have a pool?", then "Uske timings kya hain?".
The first greeting reads the hotel name without requesting a completion.
An enquiry after the greeting in the same turn goes to the model.
Use `/status` for the next model, message count and tool count, `/new` for a
fresh call, and `/quit` to disconnect. The terminal only accepts typed input.

The console defaults to no approvals. `/pending` displays the exact action
locally, including any personal details. `/decline` discards it. To deliberately
test real writes on a development database, add `--allow-writes` to the chat
command and type `/confirm <id>` using the reviewed ID from `/pending`.
The terminal cannot grant identity verification. A chat message saying "yes"
or claiming a verified phone cannot authorize a write or disclose bookings.

### Offline conversation demo and tests

After the Docker images are built, this scripted demo and the tests have no
external network access. Each uses a separate temporary PostgreSQL database.
The demo inserts only the fictional hotel into the demo database. Enter
"hello", then three short messages and use `/status` between them. Simulated
Groq rate-limits the first request, Gemini performs a real local tool lookup,
stays selected, then fails so Groq takes over. Use `/quit` to end the demo.

```sh
docker compose -p arya-demo -f backend/tests/compose.yaml run --build --rm suite sh -ec "alembic upgrade head && python -m tests.demo"
docker compose -p arya-demo -f backend/tests/compose.yaml down
docker compose -p receptionist-tools-test -f backend/tests/compose.yaml up --build --abort-on-container-exit --exit-code-from suite
```

### Integrating a transport

Create one `app.agent.session.Call.start()` per connection within a running
event loop. Use `async with` and iterate `call.stream(text)` to receive text
chunks. On interruption, await `call.interrupt()` before starting the next turn.
Exit the context or await `call.aclose()` on disconnect. In-memory history,
customer details from tool inputs, pending actions and results expire together.
An interrupted response does not undo an already committed operation.

Only a trusted host may call `call.state.verify(phone)` after independent
verification. Review `call.state.pending` and bind explicit customer consent
to its exact `request_id` via `call.stream(text, confirmation_id=reviewed_id)`.
Never derive that argument from model output. Approvals cannot be passed in
tool arguments. Retried bookings use the same trusted action ID.

The per-call [LiveKit fallback adapter](https://docs.livekit.io/agents/logic/fallback-strategies/)
uses sticky selection and zero adapter retries. It avoids background replays
of private prompts and keeps already-streamed partial answers from being repeated.
After a partial failure the next request uses the other provider. Each turn is
bounded to five model rounds and eight tool calls. Provider and tool logs
report model, status and timings without logging conversation content.
The custom stream recovery hook and Gemini signature handling depend on the
pinned LiveKit version. Rerun the Docker tests before upgrading.

## Database setup for a new installation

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
docker compose run --rm backend python -m unittest tests.test_foundation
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
& $python -m unittest tests.test_foundation
& $python -m alembic upgrade head
& $python -m scripts.seed
& $python -m scripts.seed
& $python -m scripts.verify_seed
```

Run the last check only on a fresh demo database. It compares every seeded
field with the original fixtures and tests invalid writes in rolled-back
transactions. The Docker equivalent is
`docker compose run --rm backend python -m scripts.verify_seed`.
