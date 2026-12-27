from pathlib import Path

from app.agents.graph import build_graph
from app.core.config import get_settings
from app.db.session import session_scope
from app.llm.schemas import DraftSlots
from app.models import Contact, EmailDraft


def test_dry_run_happy_path(make_chain, good_slots, add_contact):
    cid = add_contact()
    graph = build_graph(chain=make_chain([good_slots]))
    out = graph.invoke({"contact_id": cid})
    assert out["outcome"] == "drafted"
    with session_scope() as db:
        assert db.get(Contact, cid).status == "drafted"
        d = db.query(EmailDraft).one()
        assert d.mode == "dry_run" and d.subject.startswith("GenAI Developer")
    files = list((get_settings().log_path / "dry_run").glob("contact_*.txt"))
    assert files and "To: priya@acme.ai" in files[0].read_text(encoding="utf-8")


def test_retry_after_validation_failure(make_chain, good_slots, add_contact):
    cid = add_contact()
    bad = DraftSlots(jd_hook="I cut costs by ~99 percent!", highlight_ids=["intent_routing", "multi_agent"],
                     subject_id="role_name")
    chain = make_chain([bad, good_slots])
    out = build_graph(chain=chain).invoke({"contact_id": cid})
    assert out["outcome"] == "drafted" and chain.calls["n"] == 2


def test_fails_after_two_bad_attempts(make_chain, add_contact):
    cid = add_contact()
    bad = DraftSlots(jd_hook="I am passionate!", highlight_ids=["intent_routing", "multi_agent"], subject_id="role_name")
    out = build_graph(chain=make_chain([bad, bad])).invoke({"contact_id": cid})
    assert out["outcome"] == "failed"
    with session_scope() as db:
        c = db.get(Contact, cid)
        assert c.status == "failed" and "banned phrase" in c.error


def test_llm_outage_marks_failed(make_chain, add_contact):
    cid = add_contact()
    out = build_graph(chain=make_chain([RuntimeError("both providers down")])).invoke({"contact_id": cid})
    assert out["outcome"] == "failed"
    with session_scope() as db:
        assert "llm error" in db.get(Contact, cid).error


def test_no_jd_uses_general_interest(make_chain, add_contact):
    cid = add_contact(jd=None)
    slots = DraftSlots(jd_hook="x", highlight_ids=["intent_routing", "multi_agent"], subject_id="general")
    out = build_graph(chain=make_chain([slots])).invoke({"contact_id": cid})
    assert out["outcome"] == "drafted" and out["kind"] == "general_interest"
