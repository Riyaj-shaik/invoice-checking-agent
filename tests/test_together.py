"""Two invoices or two people at the same moment. Row locks need PostgreSQL, so most of these run only with TEST_DATABASE_URL."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from app import demo_data, service
from app.db import Base, Invoice, OrderLine, make_session
from tests.test_invoices import FakeGemini, codes, invoice

URL = os.getenv("TEST_DATABASE_URL")
postgres = pytest.mark.skipif(not URL, reason="needs PostgreSQL")


def big(number, date="2026-11-05"):
    """600 of the 1,000 boxes received, so only one of two can be right."""
    return invoice(invoice_number=number, invoice_date=date, line={"quantity": 600, "amount": 25200},
                   subtotal=25200, cgst=2268, sgst=2268, total=29736)


@pytest.fixture
def sessions(tmp_path):
    made = make_session(URL or f"sqlite:///{tmp_path}/test.db")
    engine = made.kw["bind"]
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with made() as db:
        demo_data.load(db)
    yield made
    engine.dispose()


def after_reading(monkeypatch, action):
    """Runs the action when an invoice has been read and matched, but not yet saved."""
    real, kept = service.build_graph, []

    def build(db, workspace_id, model):
        class Graph:
            def invoke(self, state):
                old = db.query(OrderLine).all()  # Kept in memory, so the session would reuse these values
                result = real(db, workspace_id, model).invoke(state)
                action(model)
                kept.append(old)
                return result
        return Graph()
    monkeypatch.setattr(service, "build_graph", build)


def send(sessions, data):
    with sessions() as db:
        return service.process(db, 1, "a.pdf", b"%PDF", FakeGemini(data))


def test_uses_quantities_billed_while_this_invoice_was_being_read(sessions, monkeypatch):
    def another_is_approved(model):
        if model.data.invoice_number == "A-1":
            assert send(sessions, big("B-2", "2026-11-06")).status == "approved"
    after_reading(monkeypatch, another_is_approved)
    assert codes(send(sessions, big("A-1"))) == ["quantity_too_high"]


@postgres
@pytest.mark.parametrize("second, problem", [(big("A-1"), "duplicate"), (big("B-2", "2026-11-06"), "quantity_too_high")])
def test_only_one_of_two_uploads_passes(sessions, monkeypatch, second, problem):
    both_read = Barrier(2, timeout=20)
    after_reading(monkeypatch, lambda _: both_read.wait())
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda data: send(sessions, data), [big("A-1"), second]))
    assert sorted(r.status for r in results) == ["approved", "needs_review"]
    assert problem in next(codes(r) for r in results if r.status == "needs_review")


@postgres
def test_two_people_approving_together_count_both(sessions):
    ids = [send(sessions, invoice(invoice_number=n, invoice_date=d, bank_account="1")).id for n, d in [("A-1", "2026-11-05"), ("B-2", "2026-11-06")]]
    both_open = Barrier(2, timeout=20)

    def approve(invoice_id):
        with sessions() as db:
            waiting = db.get(Invoice, invoice_id)
            line = db.get(OrderLine, 1)
            assert line.billed == 0
            both_open.wait()
            service.decide(db, waiting, True, "Checked")
            assert line.billed in (100, 200)

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(approve, ids))
    with sessions() as db:
        assert db.get(OrderLine, 1).billed == 200
