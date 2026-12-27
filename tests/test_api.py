from fastapi.testclient import TestClient

from app.agents.graph import build_graph
from app.main import app
from app.services.pipeline import runner


def test_health_contacts_and_run_once(make_chain, good_slots, monkeypatch):
    monkeypatch.setattr(runner, "_graph", build_graph(chain=make_chain([good_slots])))
    with TestClient(app) as client:
        assert client.get("/health").json()["status"] == "ok"

        r = client.post("/contacts", json={"email": "Priya@Acme.ai", "recruiter_name": "Priya", "company": "Acme AI",
                                           "role": "GenAI Developer", "jd": "Build LLM agents and RAG."})
        assert r.status_code == 201 and r.json()["email"] == "priya@acme.ai"
        assert client.post("/contacts", json={"email": "priya@acme.ai", "company": "x", "role": "y"}).status_code == 409

        run = client.post("/pipeline/run-once").json()
        assert run["status"] == "drafted"
        assert client.get("/contacts?status=drafted").json()[0]["id"] == run["contact_id"]
        assert len(client.get(f"/contacts/{run['contact_id']}/drafts").json()) == 1
        assert client.post("/pipeline/run-once").json()["status"] == "idle"
        assert client.post(f"/contacts/{run['contact_id']}/reset").json()["status"] == "pending"
        assert client.get("/pipeline/status").json()["drafts_today"] == 1
