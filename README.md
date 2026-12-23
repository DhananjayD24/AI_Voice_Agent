# Hotel Voice Agent

Arya is a multilingual receptionist for one hotel. The Next.js dashboard uses
LiveKit for two-way audio and FastAPI for property details and staff records.

## Quick start with Docker Desktop

On first installation, complete [setup](#first-time-setup) and
[export the hotel catalog](#manual-hotel-catalog-refresh) once.
For subsequent starts, open Docker Desktop
and run these commands in PowerShell from the `AI_Voice_Agent` folder.

```powershell
docker compose up --build -d
docker compose ps
```

This starts the [frontend](http://localhost:3000), the
[FastAPI backend](http://localhost:8000/api/hotel) and the LiveKit voice worker
together. The API link should return hotel information as JSON. For voice calls,
open the frontend, click **Start Call**, allow microphone access and wait for Arya's short greeting.
Ask your question directly. Say “Goodbye”, “That's all” or “कॉल काट दो”
to end the call after a brief farewell. **End Call** disconnects immediately.

### One-call voice test without saving reservations

Use headphones. Start a call, wait for Arya's greeting, then speak one line
at a time. Answer any follow-up questions naturally. Use only synthetic guest
details. **Say “No” after each review.** A clear yes can save a real booking.

| Say | Check |
| --- | --- |
| Can we speak in Hindi? | Arya switches to Hindi without repeating the greeting. |
| आपका होटल कहाँ है? | Location matches Hotel Overview. |
| Breakfast कब मिलता है? | Listen for a natural time. |
| What types of rooms do you have? | Interrupt mid-answer with the next question. |
| सिर्फ Deluxe Room का rate बताइए। | Old audio stops. Listen for rupees per night. |
| Please book one Deluxe Room for two adults, arriving next Monday for two nights. | Arya checks live availability and remembers occupancy and dates. |
| Demo Guest. Then give 9876543210 when asked for a number. | Check the dates, room, guest count and total in the review. |
| No. | No confirmation or reference should appear. |
| कल रात आठ बजे चार लोगों के लिए एक टेबल बुक करनी है। | Check that Arya understands a natural time and switches to dining. |
| Use the same guest details. | Check the dining review. Repeat the test details if requested. |
| No. | No reservation is created. |
| Thanks, bye. Have a nice day! | Arya finishes speaking. The microphone stops, the timer resets and Start Call returns. |

Say “Hi” during the farewell to check it cannot reopen the call. Start a new
call to speak with Arya again. If a category is sold out, choose an available
alternative. Use an isolated test database for the affirmative booking path.


### Booking a room or table

Give Arya the guest name, contact number, category, dates or dining time,
quantity and guest count. Listen to the complete review, then say “Yes”,
“Confirm” or “हाँ जी”. That confirmation saves a new reservation to the
configured database. Use a test database for practice. The price and availability
are checked again when saving. A correction requires a new review.
Copy the reference from the transcript before hanging up. There is no OTP step.
Private guest lookups, changes and cancellations require verified ownership.
Ask reception for help with those operations.

### Requesting a callback

Ask Arya to have reception call you back. Give your name, Indian mobile
number and the reason for the call. Listen to the full summary before
confirming. Agreeing to the initial offer alone does not save anything.
If you change a detail, listen to the updated summary and confirm again.
Staff can find the saved request under **Callback Requests** with status
**Pending**. A repeated request for the same phone and reason reuses the
existing pending entry.

### Checking reservations as staff

Open **Bookings**. In your local `backend/.env`, copy only the value after
`DASHBOARD_KEY=` and paste it into **Staff key**. Click **Unlock** and
search by booking reference, name or phone. Use the reservation type and
status filters, then **Refresh** if needed. Click **Lock staff views** when done.
Keep this key private. A blank key disables both staff views.

Use `docker compose logs --tail 50 backend voice frontend` to troubleshoot.
Run `docker compose down` from the same folder to stop all three services.

## Windows development without Docker

Use Python 3.12, uv, Node.js 22 and a locally reachable `DATABASE_URL`.
If the Compose stack is running, stop it first with `docker compose down`.
Open three PowerShell terminals in `AI_Voice_Agent`. Finish the Python
installation in terminal 1 before starting terminal 2.

**Terminal 1 — FastAPI backend**

```powershell
Set-Location backend
if (!(Test-Path .venv/Scripts/python.exe)) { uv venv --python 3.12 .venv }
uv pip install --python .venv/Scripts/python.exe -r requirements.txt
& .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload --no-access-log
```

**Terminal 2 — LiveKit worker for browser calls**

```powershell
Set-Location backend
& .\.venv\Scripts\python.exe -m livekit.agents start agent.py
```

**Terminal 3 — Next.js frontend**

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Open [localhost:3000](http://localhost:3000). Keep the terminals running.
Press Ctrl+C in each to stop. On later starts you can skip the environment
creation and dependency installation commands if dependencies are unchanged.

## First-time setup

1. Install Docker Desktop with Compose 2.30+ and use a migrated external
   PostgreSQL database. For a fresh installation see the database section below.
2. If `backend/.env` does not exist, copy `backend/.env.example` there.
   Configure `DATABASE_URL` and optionally `DOCKER_DATABASE_URL` for an
   alternative route to the same database from containers. A Supabase session
   pooler can help with IPv4. No Compose service migrates or seeds automatically.
3. Set `SARVAM_API_KEY`, `GROQ_API_KEY`, `GEMINI_API_KEY`, and the
   `LIVEKIT_URL` (wss), `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET` from
   one LiveKit project. Use the same `LIVEKIT_AGENT_NAME` on API and worker.
   Set `DASHBOARD_KEY` to a long random secret for staff. Leave it blank
   to deny all staff access. Use unquoted values and keep the file private.
4. Complete the [manual catalog export](#manual-hotel-catalog-refresh) once.
   From the repository root run `docker compose up --build`. Open
   [the dashboard](http://localhost:3000) when all three services are running.
   The browser handles the microphone on Windows. No container device mapping
   is needed. Use headphones, allow microphone access, click **Start Call** and
   wait for the automatic greeting. Ask about room rates, interrupt Arya,
   try mute and end the call. A new call starts with a fresh transcript.
5. Open Hotel Overview for property data. Enter the staff key in Bookings
   or Callback Requests. The key stays in page memory until locked or reloaded.
   Staff views refresh every 15 seconds and on demand. Times use IST.
   Only a clear response to a completed voice review can authorize a new
   reservation. This is not proof of identity for accessing existing bookings.
6. Use `docker compose down` to stop. The external database is unaffected.

The Next.js server proxies four same-origin API paths to the internal API.
The frontend image receives no provider secrets. The API issues a five-minute
join token for a new microphone-only caller and dispatches Arya to that room.
The grant lifetime limits joining. The idle timer controls session expiry.
Loopback ports and a shared staff key are for local use. Before public
deployment add TLS, individual staff authentication, a gateway with call
abuse limits, and redaction of search parameters and authorization headers.
Keep the worker and API private. Use synthetic customer details for testing.

### Manual hotel catalog refresh

Arya, the text console and `GET /api/hotel` read **`backend/data/catalog/hotel.json`**
for hotel details, hours, amenities, FAQs, general cancellation rules, room
and table categories, total inventory and published prices. There is no
expiration, background refresh or database fallback. Restarting Docker leaves
this file alone.

Run this **once on a fresh installation** after the database is populated,
and again only when you want to publish new information. From the project root
with Docker Desktop running, use

```powershell
docker compose run --rm --no-deps --build backend python -m scripts.refresh_catalog
```

For native Windows development, the same script runs from `backend` with
`& .\.venv\Scripts\python.exe -m scripts.refresh_catalog`. It uses
`DATABASE_URL` locally and the configured Docker connection in Compose.
Use the database for the same property in both environments.

The script reads the three public tables in a single read-only transaction,
validates the JSON and replaces the file atomically. Failed exports preserve
the old file. Both containers share the host directory. New requests see
the replacement immediately. Reload the dashboard to update the page.
The generated file stays out of Git and image builds. A missing or malformed
file returns an unavailable response until you refresh it manually.

Availability searches combine the published inventory with live booking
occupancy. Always publish changes to hours, inventory, policies or pricing
before quoting guests. Booking reviews and writes still validate the live
price and capacity. Private bookings, personal refund estimates and callbacks
remain live and never enter this file.

### Speech output

The worker sends the first few complete words to the Sarvam streaming plugin
while generation continues. It prepares up to one more phrase while the first
plays, keeps audio in order and cancels both on interruption. During a pause,
the first chunk can go out after 160 ms if there are enough complete words.
Short answers may finish generating before the first audio arrives.
The default voice is Simran on Bulbul v3.
Configure `SARVAM_TTS_MODEL`, `SARVAM_TTS_VOICE`, `SARVAM_TTS_PACE`,
optional `SARVAM_TTS_DICTIONARY_ID` for custom pronunciation and
`SARVAM_TTS_LANGUAGE` (auto uses script and common Hindi words, or choose
hi-IN or en-IN). `TTS_TIMEOUT_SECONDS` bounds each audio wait. A transient
failure before audio gets one retry. The transcript remains available on
failure. Speech onset clears queued audio. Worker metrics include
`tts_first_audio_ms` and `endpoint_to_audio_ms` up to the first audio frame
before network transport. Check `first_text_to_audio_ms` for the delay from
the first text chunk. `generation_open=True` means the worker began sending
audio before the response ended. Reply text goes to Sarvam for synthesis.

### Frontend development and tests

With Node 22 and the API on port 8000, run `npm ci` then `npm run dev` in
`frontend` with the Compose frontend stopped. Run `npm run build` for a
production check. To test the running site from that directory install
Chromium with `npx playwright install chromium` or set `CHROME_PATH` to a
local Chrome executable. Run `npm test`. Optionally supply `DASHBOARD_KEY`
in the test process environment for read-only staff checks and `TEST_ROOM=1`
to join a real LiveKit room with a silent virtual microphone. The automatic greeting uses TTS credits. Keep test
artifacts private.

## Microphone input and spoken replies

Use an existing migrated development database. Speech and text use the same
`Call`, history, twelve tools, confirmation checks and sticky LLM selection.
The console can run without the dashboard. The terminal shows transcripts,
so use test details and do not record or share terminal output containing guest data.
Speech is sent to the configured STT provider. If Sarvam fails, the same audio
can go to Groq. Subsequent model turns can also use provider quota.

### Local Windows microphone

Docker Desktop does not normally expose a Windows microphone to Linux
containers. Use the Windows Python 3.12 virtual environment from PowerShell.
Enable microphone access for desktop apps in Windows privacy settings. Start
in the repository root. Install [uv](https://docs.astral.sh/uv/) first if needed.

```powershell
Set-Location backend
if (!(Test-Path .venv/Scripts/python.exe)) { uv venv --python 3.12 .venv }
$python = (Resolve-Path .venv/Scripts/python.exe).Path
uv pip install --python $python -r requirements.txt
& $python agent.py console --list-devices
& $python agent.py console
```

Select a different microphone with `& $python agent.py console --input-device 1`
using an ID from the list. The pinned SDK includes this Python console command.
It is deprecated upstream. The current [LiveKit CLI](https://docs.livekit.io/reference/developer-tools/livekit-cli/agent/)
also supports `lk agent console agent.py` from the activated environment.
The console uses local audio I/O without a room or LiveKit Cloud credentials.
Keep an output device available for spoken replies. Stop with Ctrl+C. For typing instead, run `& $python -m scripts.chat`.

### Speech settings

Set these in `backend/.env` before launch. Use unquoted values and restart
the process after edits. Keep keys local.

| Variable | Meaning |
| --- | --- |
| SARVAM_API_KEY | Enables primary [Sarvam streaming](https://docs.livekit.io/agents/models/stt/sarvam/). Without it only Groq Whisper runs. |
| SARVAM_STT_MODEL | `saaras:v4` by default, also supports `saaras:v3` |
| SARVAM_STT_LANGUAGE | `unknown` for automatic detection, or `hi-IN` or `en-IN` |
| SARVAM_STT_MODE | `codemix` for Hinglish. Other options are `transcribe`, `verbatim` and `translit`. |
| STT_KEYTERMS | Optional comma-separated public vocabulary such as Lonavala, Deluxe Room. Used for v4 keyterms and the Whisper prompt. |
| GROQ_API_KEY | Existing Groq credential also enables `whisper-large-v3-turbo` with automatic language detection |
| VAD_MIN_SPEECH_SECONDS | 0.14 by default. Increase if brief noises interrupt responses. |
| VAD_SILENCE_SECONDS | 0.85 by default. Increase for longer pauses within a sentence. |
| STT_TIMEOUT_SECONDS | 5 seconds for Sarvam connection and separately for finalization after silence |
| STT_FALLBACK_SECONDS | 10 seconds for one Whisper request |

After the greeting, try saying "कल के लिए two guests का Deluxe Room चाहिए".
Pause briefly before the guest count. Check speech start and end events,
provider, partial previews when available, one final transcript per utterance,
tool status, endpoint-to-result time and LLM first-event time. Speak again
during a long reply to interrupt. The greeting reads the local catalog during
connection without an LLM completion. A slow lookup falls back to a short
generic greeting. As in the browser, a confirmed new reservation writes to
the configured database.

Silero runs locally. The first speech event includes pre-roll. Each subsequent
inference frame goes to the live Sarvam socket while Silero continues listening.
Some Sarvam versions return only finalized segments. Those received during
speech are provisional until the local endpoint. No interim text initiates a
tool or model turn. The LiveKit streaming fallback adapter forwards new frames
but cannot replay the beginning of a failed stream to batch Whisper. The
pipeline instead passes Silero's complete buffered clip to Groq once on
failure, timeout or missing final. Silero buffers up to 120 seconds per turn.
Keep utterances below this limit. The next turn tries Sarvam again. If both
fail, Arya asks the caller to repeat. No audio recording is enabled.

### WebRTC worker

Set `LIVEKIT_URL`, `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET` for a LiveKit
server. Use a database endpoint reachable from the container. From the
repository root, run the worker for a dedicated one-caller room.

```sh
docker compose up --build voice
```

The worker links to the caller, publishes speech and targets transcript and
state packets to that identity on `arya.events`. It closes the session on
disconnect or expiry. No hosted keys are needed for the isolated test below.

### Offline speech and WebRTC verification

Run the full Docker test command in the offline tests section below. It includes
real Silero silence inference, scripted speech probabilities and transcripts,
loopback Sarvam WebSocket and Groq multipart tests, timeout and quota fallback,
interruptions, cleanup and database-backed tools. The separate PowerShell
test below starts an isolated LiveKit server and two real RTC clients with an
ephemeral key. It uses synthetic audio and a scripted transcript. It requires
Docker image downloads on first use and spends no hosted provider credits.

```powershell
$env:RTC_TEST_SECRET = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
try {
    docker compose -p arya-rtc-test -f backend/tests/compose.yaml -f backend/tests/rtc.yaml up --build --abort-on-container-exit --exit-code-from suite
} finally {
    docker compose -p arya-rtc-test -f backend/tests/compose.yaml -f backend/tests/rtc.yaml down
    Remove-Item Env:RTC_TEST_SECRET
}
```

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
The greeting uses the local catalog. Missing data produces a generic greeting.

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

### LLM usage and offline benchmark

Arya answers common single-topic questions and exact published FAQs locally.
Other requests use tools selected from the guest's words and call state.
The model receives structured details, up to three preceding guest turns
and the current turn with its tool results. The host still owns approval,
verification and the exact pending request.

In voice worker logs, `llm_calls` counts actual provider attempts including
fallback. `rounds` counts model rounds and `tool_calls` includes local lookups.
Each attempt records provider, model, latency and the last reported
`input_tokens` and `output_tokens`. A dash means usage was unavailable,
as can happen on interruption or early termination after a question.
A 429 puts that provider on cooldown within the call. Arya honors available
Retry-After delays and otherwise backs off from 2 to 32 seconds. Other calls
can still compete for the same account quota.

Run the ten-turn synthetic benchmark from the repository root. The image build
downloads tiktoken and its encoding. Execution uses isolated PostgreSQL and
scripted models without hosted credits.

```powershell
docker compose -p arya-budget-test -f backend/tests/compose.yaml -f backend/tests/benchmark.yaml up --build --abort-on-container-exit --exit-code-from suite
docker compose -p arya-budget-test -f backend/tests/compose.yaml -f backend/tests/benchmark.yaml down
```

| Metric | Baseline 5e2e238 | Optimized |
| --- | ---: | ---: |
| Requests | 15 | 9 |
| Estimated total input tokens | 54,769 | 8,227 |
| Estimated mean per request | 3,651 | 914 |
| Largest request | 4,235 | 1,130 |

The benchmark counts compact JSON for LiveKit's OpenAI messages and tool
declarations with o200k_base. It covers three FAQs, room categories, table
availability and five follow-ups. Live billing, reply quality, provider
latency and the frequency of 429s require observation on real calls.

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
docker compose run --rm --no-deps backend python -m scripts.refresh_catalog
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
