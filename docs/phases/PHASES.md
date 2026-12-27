# Build phases

Each phase is shippable on its own. Do them in order; dry-run first, real sending last.

| Phase | Goal | Where it lives | Status |
|-------|------|----------------|--------|
| 0 | Foundation: config, logging, Postgres, FastAPI skeleton, LangGraph drafting pipeline (dry run), scheduler, tests | `app/core`, `app/db`, `app/models`, `app/api`, `app/agents`, `app/llm`, `app/scheduler`, `app/services/drafting`, `app/services/pipeline` | **Built** |
| 1 | Ingestion: Excel -> `contacts` table (validate emails, dedupe, report bad rows) | `app/services/ingestion/excel_importer.py` + `POST /contacts/import` | Stub |
| 2 | Drafting quality: tune prompt, test on 10-20 real JDs, adjust `docs/templates/cold_email.yaml` and `highlights` | `app/llm/prompts.py`, `docs/` | Core built, needs real-LLM tuning |
| 3 | Gmail: OAuth, create drafts with resume PDF attached, then optional send | `app/services/gmail/gmail_client.py` | **Built** (requires Google OAuth setup) |
| 4 | Scheduler hardening: enable `SCHEDULER_ENABLED`, business hours, daily cap, random delay | `app/scheduler`, `app/services/pipeline/runner.py` | Core built, needs Phase 1+3 |
| 5 | Replies and follow-ups: mark replied, follow-up email 5-7 days later in the same thread | new `app/services/followup/` + `follow_up` template | Not started |
| 6 | Evaluation: golden set of JDs, LLM-as-judge for drafts, regression tests | `tests/eval/` | Not started |

## Rollout order for sending
1. `SEND_MODE=dry_run` for 2-3 contacts (emails written to `logs/dry_run/`).
2. `SEND_MODE=draft_for_review` (Gmail drafts, reviewed and sent from the UI) for about 20 emails.
3. Only then consider `SEND_MODE=send`.

## Data flow (Phase 0 -> now)
```
contacts (status=pending)
  -> scheduler tick (every N min, business hours, daily cap)
  -> LangGraph: load_contact -> generate_slots (Groq -> NVIDIA) -> render -> validate
       -> retry once with feedback on validation errors
       -> save_draft (dry_run file | Gmail API draft | Gmail API send)  |  mark_failed
  -> email_drafts row + contacts.status = drafted | failed
```
