import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.main import app
from app.services.ingestion.store import excel_path
from app.services.linkedin.browser import LinkedInError, validate_post_url

client = TestClient(app)
POST = "We are hiring an AI Engineer with 2-3 years in Python and LangGraph. Send CV to hr [at] acme [dot] ai"


@pytest.fixture(autouse=True)
def clean_excel():
    excel_path().unlink(missing_ok=True)


def test_paste_save_and_dedupe():
    lead = client.post("/leads/extract", json={"text": POST}).json()
    assert lead["emails"] == ["hr@acme.ai"] and (lead["exp_min"], lead["exp_max"]) == (2, 3)
    body = {"email": "hr@acme.ai", "company": "=Acme", "role": "AI Engineer", "jd": lead["jd"]}
    assert client.post("/leads/save", json=body).json()["status"] == "saved"
    assert client.post("/leads/save", json=body).json()["status"] == "duplicate"
    cell = load_workbook(excel_path())["Contacts"]["C2"]
    assert cell.value == "=Acme" and cell.data_type == "s"


def test_incomplete_lead_goes_to_review():
    r = client.post("/leads/save", json={"email": "", "company": "Acme", "role": "AI Engineer"})
    assert r.json()["status"] == "review"
    assert client.get("/contacts").json() == []


def test_import_and_ui():
    client.post("/leads/save", json={"email": "a@b.co", "company": "B", "role": "AI Engineer"})
    assert client.post("/leads/import-excel", json={}).json()["skipped_duplicates"] == 1
    assert "Cold Email Agent" in client.get("/").text


@pytest.mark.parametrize("url", ["http://www.linkedin.com/posts/x", "https://evil.com/posts/x",
                                 "https://linkedin.com.evil.com/posts/x", "https://www.linkedin.com/in/x"])
def test_only_linkedin_post_urls(url):
    with pytest.raises(LinkedInError):
        validate_post_url(url)
