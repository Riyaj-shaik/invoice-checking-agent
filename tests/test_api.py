from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import main, service, workspace
from app.db import Invoice, OrderLine, Upload, Workspace, make_session
from tests.test_invoices import FakeGemini, call, invoice


@pytest.fixture
def gemini(tmp_path, monkeypatch):
    """What the fake Gemini reads next, with a fresh database."""
    sessions = make_session(f"sqlite:///{tmp_path}/api.db")
    monkeypatch.setattr(main, "Sessions", sessions)
    fake = {"data": invoice(bank_account="123"), "replies": [], "sessions": sessions}
    real = service.process
    monkeypatch.setattr(service, "process", lambda db, space, name, pdf: real(
        db, space, name, pdf, FakeGemini(fake["data"], fake["replies"])))
    yield fake
    sessions.kw["bind"].dispose()


def send(client, content=b"%PDF-1.4"):
    return client.post("/api/invoices", files={"file": ("a.pdf", content)})


def test_upload_review_and_approve(gemini):
    client = TestClient(main.app)
    assert client.get("/api/invoices").json() == client.get("/api/orders").json() == []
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


def test_bad_uploads_are_refused(gemini):
    client = TestClient(main.app)
    assert send(client, b"hello").status_code == 415
    assert send(client, b"%PDF" + b"x" * main.MAX_PDF_BYTES).status_code == 413
    assert client.get("/api/invoices/99").status_code == 404
    with gemini["sessions"]() as db:
        assert db.scalar(select(func.count()).select_from(Upload)) == 0  # They do not use up the limit


def test_visitors_cannot_see_or_change_each_other(gemini):
    asha, ravi = TestClient(main.app), TestClient(main.app)
    made = send(asha)
    assert "HttpOnly" in made.headers["set-cookie"] and "SameSite=lax" in made.headers["set-cookie"]
    url = f"/api/invoices/{made.json()['id']}"
    assert ravi.get(url).status_code == 404  # Before Ravi has a workspace
    theirs = send(ravi).json()
    assert [i["code"] for i in theirs["issues"]] == ["bank_changed"]  # Asha's invoice does not make Ravi's a duplicate
    assert ravi.get(url).status_code == ravi.get(url + "/file").status_code == 404
    assert ravi.post(url + "/decision", json={"approve": True, "note": "x"}).status_code == 404
    assert [i["id"] for i in ravi.get("/api/invoices").json()] == [theirs["id"]]

    asha.post(url + "/decision", json={"approve": True, "note": "ok"})
    billed = [float(c.get("/api/orders").json()[0]["lines"][0]["billed"]) for c in (asha, ravi)]
    assert billed == [100, 0]


def test_the_ai_cannot_reach_another_workspace(gemini):
    asha, ravi = TestClient(main.app), TestClient(main.app)
    gemini["data"] = invoice(po_number=None)
    send(asha)
    # Vendor 1 and order line 1 are Asha's. The AI names them while checking Ravi's invoice.
    gemini["replies"] = [call("list_orders", vendor_id=1),
                         call("submit_match", vendor_id=1, po_number="PO-1001", lines=[{"invoice_line": 0, "order_line_id": 1}])]
    assert [i["code"] for i in send(ravi).json()["issues"]] == ["unknown_vendor"]
    with gemini["sessions"]() as db:
        assert db.get(OrderLine, 1).billed == 0


def test_visitor_returning_after_a_week_starts_again(gemini):
    client = TestClient(main.app)
    send(client)
    with gemini["sessions"]() as db:
        db.get(Workspace, 1).last_used = workspace.now() - timedelta(days=8)
        db.commit()
    made = send(client)
    assert made.status_code == 201 and [i["code"] for i in made.json()["issues"]] == ["bank_changed"]
    assert [i["id"] for i in client.get("/api/invoices").json()] == [made.json()["id"]]


def test_limits(gemini, monkeypatch):
    monkeypatch.setattr(workspace, "VISITOR_LIMIT", 2)
    client = TestClient(main.app)
    assert [send(client).status_code for _ in range(3)] == [201, 201, 429]
    assert send(TestClient(main.app)).status_code == 429  # Clearing cookies does not help
    monkeypatch.setattr(main, "ADDRESS_HEADER", "x-client")
    client.headers["x-client"] = "another network"
    assert send(client).status_code == 429  # Changing network does not help either
    other = TestClient(main.app, headers={"x-client": "someone else"})
    assert send(other).status_code == 201
    monkeypatch.setattr(workspace, "TOTAL_LIMIT", 3)
    third = send(TestClient(main.app, headers={"x-client": "third"}))
    assert third.status_code == 429 and "demo has reached" in third.json()["detail"]


def test_a_busy_gemini_does_not_use_up_the_limit(gemini, monkeypatch):
    def busy(*_):
        raise service.GeminiBusy("busy")
    monkeypatch.setattr(service, "process", busy)
    assert send(TestClient(main.app)).status_code == 503
    with gemini["sessions"]() as db:
        assert db.scalar(select(func.count()).select_from(Upload)) == 0


def test_old_workspaces_are_deleted_and_used_ones_kept(gemini):
    old, used = TestClient(main.app), TestClient(main.app)
    send(old), send(used)
    with gemini["sessions"]() as db:
        db.get(Workspace, 1).last_used = workspace.now() - timedelta(days=8)
        db.commit()
        workspace.delete_old(db)
        for table in (Workspace, Invoice):
            assert db.scalar(select(func.count()).select_from(table)) == 1
        assert db.scalar(select(func.count()).select_from(OrderLine)) == sum(len(o["lines"]) for o in used.get("/api/orders").json())
    assert old.get("/api/invoices").json() == [] and len(used.get("/api/invoices").json()) == 1
    assert send(old).status_code == 201  # Starts again with a new workspace
