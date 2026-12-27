"""Insert 3 fake contacts for a dry run (use YOUR OWN email addresses as recipients while testing).

Run from project root:  python -m scripts.seed_test_contacts
"""
from app.core.logging import setup_logging
from app.db.init_db import init_db
from app.db.session import session_scope
from app.models import Contact

SAMPLES = [
    dict(email="test1@example.com", recruiter_name="Priya Shah", company="Acme AI", role="GenAI Developer",
         jd="We need an engineer to build LLM agents, RAG pipelines and evaluation for our support products."),
    dict(email="test2@example.com", recruiter_name=None, company="Globex", role="AI Engineer",
         jd="Python backend with FastAPI and Celery; experience with LLM-based classification and guardrails."),
    dict(email="test3@example.com", recruiter_name="Rahul", company="Initech", role="AI Developer", jd=None),
]

if __name__ == "__main__":
    setup_logging()
    init_db()
    with session_scope() as db:
        for s in SAMPLES:
            if not db.query(Contact).filter_by(email=s["email"]).first():
                db.add(Contact(**s))
    print("Seeded", len(SAMPLES), "test contacts (skipped existing)")
