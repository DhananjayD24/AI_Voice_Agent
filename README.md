# Arya | Multilingual Hotel Voice Assistant

Arya is an AI receptionist for a single hotel. Guests can speak in **English, Hindi or Hinglish** to ask about the property, compare rooms, reserve a room or restaurant table, or request a call from reception.

The project gives guests a way to complete routine enquiries and reservations in one conversation. Staff can view bookings and follow up on callback requests from the same web dashboard.

## What Arya does

- **Answers hotel questions** about check-in, breakfast, amenities, prices and policies using information published by the hotel.
- **Checks availability** for the requested dates, dining time, party size and number of rooms or tables.
- **Reviews reservations aloud** and waits for explicit confirmation. If the guest changes a detail, Arya presents a new review.
- **Records callback requests** with the guest’s name, phone number and reason after confirmation.
- **Handles interruptions** so guests can correct details while Arya is speaking. The browser displays a live transcript.

Private booking lookups, changes and cancellations require verified ownership. Arya directs callers to reception when verification is unavailable.

## Architecture

```mermaid
flowchart TD
    UI["Next.js dashboard"] -->|Hotel details, call access and staff views| API["FastAPI"]
    UI <-->|Audio and transcript| LK["LiveKit WebRTC"]
    LK <--> Worker["Python voice worker"]
    Worker <-->|Speech recognition and playback| Speech["Sarvam AI"]
    Worker -->|Backup transcription| Whisper["Groq Whisper"]
    Worker <-->|Conversation and tool selection| LLM["Groq or Gemini"]
    Worker --> Tools["Validated hotel tools"]
    Tools -->|Published facts and prices| Catalog["Local hotel catalog"]
    Tools -->|Availability, bookings and callbacks| DB[("PostgreSQL on Supabase")]
    API --> Catalog
    API -->|Staff records| DB
    DB -.->|Manual export| Catalog
```

### How a call works

1. The browser requests a short-lived access token from FastAPI and joins a LiveKit room. Arya greets the guest.
2. Silero detects speech and pauses. Sarvam transcribes the guest’s speech. If transcription fails, Groq Whisper receives the buffered audio.
3. Arya answers common FAQs directly from the local catalog. For other requests, the worker sends the model recent dialogue, structured call details and relevant tools. This reduces repeated input and helps limit API usage.
4. The application validates tool arguments and checks live availability. Only the application can authorize a write after the guest hears the full review and confirms. Room and table reservations are checked again before saving.
5. Sarvam streams the spoken reply back through LiveKit. The guest can interrupt or end the call at any time.

## Technology stack and design choices

| Component | Technology | Why it was chosen |
| --- | --- | --- |
| Web dashboard | Next.js, React, TypeScript, Tailwind CSS | Combines browser calling, live transcripts and searchable staff views in one interface. |
| Backend | Python 3.12, FastAPI, Pydantic | Supports asynchronous operations and validates requests before they reach hotel services. |
| Real-time audio | LiveKit Agents, WebRTC, Silero VAD | Connects the browser microphone to the worker and detects when a guest starts or stops speaking. |
| Speech | Sarvam Saaras and Bulbul, Groq Whisper | Supports multilingual speech input and output, with a second transcription option if needed. |
| Language models | Groq GPT-OSS 120B and Google Gemini Flash | Interprets guest requests and selects tools. If one provider fails, Arya can switch and continue with the working provider. |
| Database | Supabase PostgreSQL, SQLAlchemy, asyncpg, Alembic | Stores reservations and callbacks, supports transactional writes and tracks schema changes. |
| Hotel catalog | Local JSON snapshot | Serves frequently requested facts without repeated database reads. Live bookings still determine availability. |
| Deployment | Docker Compose | Starts the frontend, API and voice worker with consistent dependencies. |

## Getting started

Use **Docker Desktop with Compose 2.30 or newer**, Git, a microphone and a PostgreSQL database accessible from Docker. The full voice demo also needs a LiveKit project and API keys for Sarvam AI, Groq and Gemini. The commands below use PowerShell.

### 1. Clone and configure the project

```powershell
git clone https://github.com/DhananjayD24/AI_Voice_Agent.git
Set-Location AI_Voice_Agent
Copy-Item backend/.env.example backend/.env
```

For an existing checkout, keep your current `backend/.env`. Set the following values in that file using unquoted, single-line entries.

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | PostgreSQL connection string. For Supabase, use the session pooler if Docker cannot reach the direct endpoint. |
| `DOCKER_DATABASE_URL` | Optional alternative connection string for containers. Leave blank to use `DATABASE_URL`. |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | WebSocket URL and credentials from the same LiveKit project. |
| `SARVAM_API_KEY` | Speech recognition and voice synthesis key. |
| `GROQ_API_KEY`, `GEMINI_API_KEY` | Primary and fallback model credentials. Groq also provides backup transcription. |
| `DASHBOARD_KEY` | A long, private value you choose for staff access. A blank value disables staff views. |

Keep `backend/.env` private. Share only the [configuration template](backend/.env.example) with the source code.

### 2. Prepare the database and hotel catalog

For a **new, empty demo database**, run the following commands once. They create the schema and load a fictional hotel with sample inventory, bookings and callback requests. Skip this block if the database is already migrated and populated.

```powershell
docker compose build backend
docker compose run --rm --no-deps backend alembic upgrade head
docker compose run --rm --no-deps backend python -m scripts.seed
```

Export the hotel catalog on the first installation and whenever you publish changes to hotel details, prices or inventory.

```powershell
docker compose run --rm --no-deps --build backend python -m scripts.refresh_catalog
```

This creates `backend/data/catalog/hotel.json`. The API and voice worker share this file. New bookings and callbacks do not require a catalog refresh.

#### Deploying the API to Render

Render needs its own catalog because Git and the Docker build exclude the
generated file. Set the service root to `backend` and configure `DATABASE_URL`
for the populated database. Docker uses the included Dockerfile. For a
native Python service, use this **Start Command**.

```sh
uvicorn app.main:app --host 0.0.0.0 --port $PORT --no-access-log
```

On Render, FastAPI creates a missing catalog at startup using a read-only
database transaction. If the read fails, this assignment serves the bundled
Sahyadri Valley Resort catalog from memory. If only the file write fails,
it serves the successful database snapshot from memory. Check Render logs
for `stage=database_read` or `stage=file_publish`. A working hotel page
does not prove that live bookings or staff queries can reach PostgreSQL.
Existing snapshots still require a manual refresh. Check
`/api/hotel` for HTTP 200 before configuring the frontend. A separately hosted
voice worker also needs its own export before it starts.

### 3. Start the application

```powershell
docker compose up --build -d
docker compose ps
```

Open the [dashboard](http://localhost:3000). The [hotel API](http://localhost:8000/api/hotel) should return the property details as JSON.

### 4. Try a call

Click **Start Call**, allow microphone access and wait for Arya’s greeting. Try these questions in the same call.

- “What time is breakfast served?”
- “Standard और Deluxe Room में क्या फर्क है?”
- “Can I reserve a table for four tomorrow at 8 PM?”

Use synthetic guest details for a demo. Say **No** after the review to avoid saving a reservation. Saying **Yes** after the full review saves it to the configured database. Click **End Call** to disconnect.

### 5. Unlock the staff dashboard

Open **Bookings** or **Callback Requests**. In the **Staff key** field, paste only the value after `DASHBOARD_KEY=` from your local `backend/.env`, then click **Unlock**. If you changed the key after startup, run `docker compose up -d backend` first.

Search bookings by reference, guest name or phone number. Use **Callback Requests** to see who requested a call and why. Click **Lock staff views** when finished.

### Stop the application

```powershell
docker compose down
```

The external PostgreSQL database retains its records.
