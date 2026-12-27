# Cold Email Agent

Drafts personalised cold emails for job applications from your resume + a JD, using
FastAPI, PostgreSQL, LangChain/LangGraph, Groq (fallback: NVIDIA) and APScheduler.
See `docs/phases/PHASES.md` for the build plan.

## Project layout
```
cold-email-agent/
├── docs/
│   ├── resume/resume.yaml              # structured resume (single source of truth)
│   ├── resume/Ganesh_Godse_Resume.pdf  # <- put your PDF here (attached to emails)
│   ├── templates/cold_email.yaml       # subjects, bodies, slots, validation rules
│   └── phases/PHASES.md
├── app/
│   ├── main.py                 # FastAPI app + lifespan (logging, DB, scheduler)
│   ├── core/                   # config.py, logging.py, enums.py
│   ├── db/                     # engine/session, create_all
│   ├── models/                 # Contact, EmailDraft
│   ├── schemas/                # Pydantic API schemas
│   ├── api/routes/             # health, contacts, pipeline
│   ├── llm/                    # provider (Groq -> NVIDIA), prompts, output schema
│   ├── agents/                 # LangGraph drafting graph
│   ├── scheduler/              # APScheduler job
│   └── services/
│       ├── drafting/           # resume loader, template renderer, validation
│       ├── pipeline/           # run_once (business hours, daily cap)
│       ├── ingestion/          # Phase 1 (Excel import)  [stub]
│       └── gmail/              # Phase 3 (Gmail drafts)  [stub]
├── tests/                      # pytest (fake LLM + SQLite, no network)
├── scripts/seed_test_contacts.py
├── logs/                       # app.log, error.log, dry_run/ (git-ignored)
├── docker-compose.yml          # PostgreSQL
├── .env.example
└── requirements.txt
```

## Setup (Windows, PowerShell)
```powershell
cd "E:\AI Projects\cold-email-agent"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

copy .env.example .env          # then edit: POSTGRES_PASSWORD, GROQ_API_KEY, NVIDIA_API_KEY
docker compose up -d            # starts PostgreSQL on localhost:5432

python -m pytest                # should pass without any API keys
uvicorn app.main:app --reload   # http://127.0.0.1:8000/docs
```
Copy your resume PDF to `docs/resume/Ganesh_Godse_Resume.pdf`.

## Gmail drafts and sending

Email delivery already uses the Gmail API. SMTP is not needed for this app's
current workflow: `draft_for_review` creates a Gmail draft, and the UI's
**Send this email** action sends the reviewed draft through Gmail. `dry_run`
only saves a local file and never contacts Gmail.

1. In Google Cloud Console, create an OAuth desktop app client and enable the
   Gmail API for that project. Add your Google account as a test user if the
   OAuth consent screen is in testing mode.
2. Download the desktop OAuth client JSON and save it in the project root as
   `credentials.json` (or change `GMAIL_CREDENTIALS_FILE` in `.env`). Keep this
   file private and out of version control.
3. Start the backend and click **Authorize Gmail** in the UI. Complete Google's
   browser consent flow. The app saves the access/refresh token to `token.json`
   (or `GMAIL_TOKEN_FILE` if configured); keep that file private too.
4. Choose **Create Gmail draft** for a contact. Review the draft in the app and
   in Gmail, then click **Send this email** in the app to send it. The resume PDF
   configured by `RESUME_PDF` is attached; draft creation reports an error if
   that file is missing.

The UI reports whether the credentials file and authorized token are present.
Gmail drafts and sends need valid Google OAuth credentials; SMTP settings are
not currently used.

## First dry run
```powershell
python -m scripts.seed_test_contacts          # 3 fake contacts
# in Swagger (/docs): POST /pipeline/run-once  -> drafts the next pending contact
# read the result in logs/dry_run/contact_<id>_<time>.txt
# POST /contacts/{id}/reset puts a contact back to pending to re-run it
```
`SEND_MODE=dry_run` never touches Gmail. Leave `SCHEDULER_ENABLED=false` until you are happy with the drafts.

## Config notes
- Model names (`GROQ_MODEL`, `NVIDIA_MODEL`) are env values because free-tier models change. Verify them in the Groq console / build.nvidia.com.
- Business hours, daily cap and scheduler interval are in `.env`.
- Tables are created on startup (`create_all`). Move to Alembic when the schema stabilises.
- Logs: `logs/app.log`, `logs/error.log` (rotating). `LOG_FORMAT=json` for structured logs.
