from app.core.enums import EmailKind
from app.services.drafting.resume_loader import load_resume
from app.services.drafting.template_service import load_templates
from app.services.drafting.validation import validate_email

resume = load_resume()
tpl = load_templates()


def _render(kind=EmailKind.ROLE_SPECIFIC, hook="I built LLM routing that fits this role.", ids=("intent_routing", "multi_agent")):
    return tpl.render(kind, "role_name", resume=resume, company="Acme AI", role="GenAI Developer",
                      recruiter_name="Priya Shah", jd_hook=hook, highlight_ids=list(ids),
                      original_subject="GenAI Developer - Ganesh Godse (LLM/Agentic AI)")


def test_choose_kind():
    assert tpl.choose_kind("some jd") == EmailKind.ROLE_SPECIFIC
    assert tpl.choose_kind("  ") == EmailKind.GENERAL_INTEREST
    assert tpl.choose_kind("jd", is_follow_up=True) == EmailKind.FOLLOW_UP


def test_render_ok_and_short():
    e = _render()
    assert "Hi Priya," in e.body and "Acme AI" in e.body
    assert "{{" not in e.body and len(e.body.split()) <= 150
    res = validate_email(e, to_email="priya@acme.ai", jd="x y z", highlight_ids=["intent_routing", "multi_agent"],
                         resume=resume, rules=tpl.validation)
    assert res.ok, res.errors


def test_unknown_recipient_name_falls_back():
    e = tpl.render(EmailKind.GENERAL_INTEREST, "general", resume=resume, company="Acme", role="AI Engineer",
                   recruiter_name=None, jd_hook=None, highlight_ids=["intent_routing", "multi_agent"])
    assert e.body.startswith("Hi Hiring Team,")


def test_validation_catches_problems():
    e = _render(hook="I am passionate about this! I cut latency by ~99 percent.")
    res = validate_email(e, to_email="bad-email", jd=None, highlight_ids=["nope"], resume=resume, rules=tpl.validation)
    joined = " | ".join(res.errors)
    assert "banned phrase" in joined and "exclamation" in joined
    assert "metric not found" in joined and "invalid recipient" in joined and "unknown highlight" in joined


def test_jd_paste_detected():
    jd = "We are looking for an engineer who can design build and ship production LLM agents for our platform"
    e = _render(hook=jd[:70])
    res = validate_email(e, to_email="a@b.co", jd=jd, highlight_ids=["intent_routing", "multi_agent"],
                         resume=resume, rules=tpl.validation)
    assert any("pasted" in x for x in res.errors)
