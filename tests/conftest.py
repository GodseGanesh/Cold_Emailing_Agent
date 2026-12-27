import os
import tempfile
from pathlib import Path

# Must be set BEFORE the app is imported (settings are cached).
_tmp = Path(tempfile.mkdtemp(prefix="cea_tests_"))
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp / 'test.db'}"
os.environ["LOG_DIR"] = str(_tmp / "logs")
os.environ["SEND_MODE"] = "dry_run"
os.environ["SCHEDULER_ENABLED"] = "false"
os.environ["GROQ_API_KEY"] = ""
os.environ["NVIDIA_API_KEY"] = ""
os.environ["LEADS_EXCEL"] = str(_tmp / "contacts.xlsx")  # never touch the real data file
os.environ["LINKEDIN_EMAIL"] = ""
os.environ["LINKEDIN_PASSWORD"] = ""

import pytest
from langchain_core.runnables import RunnableLambda

from app.db.base import Base
from app.db.session import engine, session_scope
from app.llm.schemas import DraftSlots
from app import models  # noqa: F401


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture
def make_chain():
    """Fake LLM chain: pass a list of DraftSlots (or exceptions) returned in order."""
    def _make(outputs):
        it = iter(outputs)
        calls = {"n": 0}

        def _fn(_messages):
            calls["n"] += 1
            out = next(it)
            if isinstance(out, Exception):
                raise out
            return out

        chain = RunnableLambda(_fn)
        chain.calls = calls
        return chain
    return _make


@pytest.fixture
def good_slots():
    return DraftSlots(
        jd_hook="Your focus on LLM-based automation lines up with the intent-routing system I built.",
        highlight_ids=["intent_routing", "multi_agent"],
        subject_id="role_name",
    )


@pytest.fixture
def add_contact():
    from app.models import Contact

    def _add(**kw):
        data = dict(email="priya@acme.ai", recruiter_name="Priya Shah", company="Acme AI",
                    role="GenAI Developer", jd="We need an engineer to build LLM agents and RAG pipelines.")
        data.update(kw)
        with session_scope() as db:
            c = Contact(**data)
            db.add(c)
            db.flush()
            return c.id
    return _add
