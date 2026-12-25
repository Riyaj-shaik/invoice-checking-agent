import pytest
from fastapi.testclient import TestClient

from app import main, service
from app.db import make_session
from app.demo_data import load
from tests.test_invoices import FakeGemini, invoice


@pytest.fixture
def client(tmp_path, monkeypatch):
    sessions = make_session(f"sqlite:///{tmp_path}/api.db")
    with sessions() as db:
        load(db)
    monkeypatch.setattr(main, "Sessions", sessions)
    real = service.process
    monkeypatch.setattr(service, "process", lambda db, name, pdf: real(db, name, pdf, FakeGemini(client.data)))
    client = TestClient(main.app)
    client.data = invoice(bank_account="123")
    yield client
    sessions.kw["bind"].dispose()


def send(client, content=b"%PDF-1.4"):
    return client.post("/api/invoices", files={"file": ("a.pdf", content)})


def test_upload_review_and_approve(client):
    made = send(client).json()
    assert made["status"] == "needs_review" and made["issues"][0]["code"] == "bank_changed"
    url = f"/api/invoices/{made['id']}"
    assert client.get(url + "/file").content == b"%PDF-1.4"
    assert [i["id"] for i in client.get("/api/invoices?status=needs_review").json()] == [made["id"]]
    done = client.post(url + "/decision", json={"approve": True, "note": "Called the vendor"}).json()
    assert (done["status"], done["decided_by"], done["note"]) == ("approved", "person", "Called the vendor")
    assert client.post(url + "/decision", json={"approve": False}).status_code == 409
    line = client.get("/api/orders").json()[0]["lines"][0]
    assert float(line["billed"]) == 100


def test_bad_uploads_are_refused(client):
    assert send(client, b"hello").status_code == 415
    assert send(client, b"%PDF" + b"x" * main.MAX_PDF_BYTES).status_code == 413
    assert client.get("/api/invoices/99").status_code == 404
