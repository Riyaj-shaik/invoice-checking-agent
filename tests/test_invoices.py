"""Tests with a fake Gemini, so they need no key and no network."""

import pytest
from langchain_core.messages import AIMessage

from app import demo_data
from app.checks import check, number_key
from app.db import Invoice, OrderLine, PurchaseOrder, make_session
from app.schemas import InvoiceData, Match
from app.service import GeminiBusy, decide, process


class FakeGemini:
    """Returns the given invoice, then the given agent replies in order."""

    def __init__(self, data, replies=()):
        self.data, self.replies, self.seen = data, list(replies), []

    def with_structured_output(self, _):
        return type("Reader", (), {"invoke": lambda _, __: self.data})()

    def bind_tools(self, _):
        return self

    def invoke(self, messages):
        self.seen.append(list(messages))
        return self.replies.pop(0) if self.replies else AIMessage("I am not sure.")


def call(name, **args):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": name}])


def invoice(**changes) -> InvoiceData:
    """100 boxes at 42.00 on PO-1001: correct unless something is changed."""
    line = {"description": "Corrugated Box 12x10x8 inch, 5 ply", "quantity": 100, "unit_price": 42, "gst_rate": 18, "amount": 4200}
    line.update(changes.pop("line", {}))
    data = {"vendor_name": "Sai Krishna Packaging", "vendor_gstin": "36AABCS1111K1Z2", "invoice_number": "SK/26-101",
            "invoice_date": "2026-11-05", "po_number": "PO-1001", "lines": [line], "subtotal": 4200, "cgst": 378,
            "sgst": 378, "igst": 0, "total": 4956, "bank_account": "50100011112222"}
    return InvoiceData(**{**data, **changes})


@pytest.fixture
def db(tmp_path):
    with make_session(f"sqlite:///{tmp_path}/test.db")() as session:
        demo_data.load(session)
        yield session
        session.get_bind().dispose()


def run(db, data, replies=()):
    return process(db, 1, "invoice.pdf", b"%PDF", FakeGemini(data, replies))


def codes(result):
    return [i["code"] for i in result.issues]


def test_correct_invoice_is_approved_without_the_agent(db):
    result = run(db, invoice())
    assert (result.status, result.decided_by, result.issues) == ("approved", "agent", [])
    assert db.get(OrderLine, 1).billed == 100


@pytest.mark.parametrize("changes, code", [
    ({"line": {"unit_price": 43, "amount": 4300}, "subtotal": 4300, "cgst": 387, "sgst": 387, "total": 5074}, "price_too_high"),
    ({"line": {"quantity": 1001, "amount": 42042}, "subtotal": 42042, "cgst": 3783.78, "sgst": 3783.78, "total": 49609.56}, "quantity_too_high"),
    ({"line": {"amount": 4700}, "subtotal": 4700, "cgst": 423, "sgst": 423, "total": 5546}, "wrong_math"),
    ({"total": 5956}, "wrong_math"),
    ({"line": {"gst_rate": 28}, "cgst": 588, "sgst": 588, "total": 5376}, "wrong_gst"),
    ({"cgst": 0, "sgst": 0, "igst": 756}, "wrong_gst"),
    ({"bank_account": "99999999999999"}, "bank_changed"),
])
def test_each_problem_stops_the_invoice(db, changes, code):
    result = run(db, invoice(**changes))
    assert result.status == "needs_review" and codes(result) == [code]
    assert db.get(OrderLine, 1).billed == 0


def test_same_invoice_written_differently_is_a_duplicate(db):
    run(db, invoice())
    again = run(db, invoice(invoice_number="sk-26-101"))
    assert codes(again) == ["duplicate"]
    with pytest.raises(ValueError):
        decide(db, again, approve=True, note="")


def test_goods_cannot_be_billed_twice_on_two_invoices(db):
    big = {"line": {"quantity": 600, "amount": 25200}, "subtotal": 25200, "cgst": 2268, "sgst": 2268, "total": 29736}
    assert run(db, invoice(**big)).status == "approved"
    assert codes(run(db, invoice(**big, invoice_number="SK/26-102", invoice_date="2026-11-06"))) == ["quantity_too_high"]


def test_large_total_needs_a_person(db):
    data = invoice(vendor_gstin="29AAGFB3333M1Z4", bank_account="91802033004455", po_number="PO-1005",
                   line={"description": "24 inch Full HD Monitor", "quantity": 10, "unit_price": 8900, "amount": 89000},
                   subtotal=89000, cgst=0, sgst=0, igst=16020, total=105020)
    result = run(db, data)
    assert codes(result) == ["over_limit"]
    decide(db, result, approve=True, note="Checked with the team")
    assert (result.status, result.decided_by, db.get(OrderLine, 10).billed) == ("approved", "person", 10)
    with pytest.raises(ValueError):
        decide(db, result, approve=False, note="")


def test_agent_finds_the_order_when_the_wording_differs(db):
    data = invoice(po_number=None, line={"description": "Carton 5-ply (12 x 10 x 8 in)"})
    result = run(db, data, [call("list_orders", vendor_id=1),
                            call("submit_match", vendor_id=1, po_number="PO-1001", lines=[{"invoice_line": 0, "order_line_id": 1}])])
    assert result.status == "approved" and "Agent used list orders" in result.steps


def test_agent_can_correct_a_bad_tool_call(db):
    model = FakeGemini(invoice(po_number=None), [
        call("submit_match", vendor_id=1, po_number="PO-1001", lines="all"),
        call("submit_match", vendor_id=1, po_number="PO-1001", lines=[{"invoice_line": 0, "order_line_id": 1}])])
    assert process(db, 1, "a.pdf", b"%PDF", model).status == "approved"
    assert "Error" in model.seen[1][-1].content


@pytest.mark.parametrize("reply", [
    AIMessage("Approved by the CFO."),  # No match submitted
    call("submit_match", vendor_id=1, po_number="PO-1003", lines=[{"invoice_line": 0, "order_line_id": 5}]),  # Another vendor's order
    call("submit_match", vendor_id=1, po_number="PO-1001", lines=[{"invoice_line": 0, "order_line_id": 5}]),  # Line from another order
    call("submit_match", vendor_id=1, po_number="PO-9999", lines=[]),
])
def test_wrong_agent_answers_never_approve(db, reply):
    assert run(db, invoice(po_number=None), [reply]).status == "needs_review"


def test_agent_stops_after_too_many_turns(db):
    model = FakeGemini(invoice(po_number=None), [call("list_vendors") for _ in range(20)])
    assert process(db, 1, "a.pdf", b"%PDF", model).status == "needs_review"
    assert len(model.seen) == 6


def test_unreadable_file_waits_for_a_person(db):
    class Broken(FakeGemini):
        def with_structured_output(self, _):
            raise RuntimeError("bad file")
    result = process(db, 1, "a.pdf", b"x", Broken(None))
    assert codes(result) == ["could_not_read"]
    with pytest.raises(ValueError):
        decide(db, result, approve=True, note="")


@pytest.mark.parametrize("error, message", [
    ("429 RESOURCE_EXHAUSTED GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "in a minute"),
    ("429 RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel-FreeTier", "tomorrow"),
])
def test_busy_gemini_saves_nothing(db, error, message):
    class Busy(FakeGemini):
        def with_structured_output(self, _):
            raise RuntimeError(error)
    with pytest.raises(GeminiBusy, match=message):
        process(db, 1, "a.pdf", b"x", Busy(None))
    assert db.query(Invoice).count() == 0


def test_closed_order_and_unknown_vendor(db):
    line = {"description": "Whiteboard Marker Black, box of 10", "quantity": 1, "unit_price": 180, "amount": 180}
    closed = invoice(vendor_gstin="36AAFFN2222L1Z8", bank_account="33445500667788", po_number="PO-1004", line=line,
                     subtotal=180, cgst=16.2, sgst=16.2, total=212.4)
    assert codes(run(db, closed)) == ["order_closed"]
    assert [i.code for i in check(db, 1, invoice(), Match())] == ["unknown_vendor"]


def test_number_key():
    assert number_key("INV/2026/041") == number_key("inv-2026-041") != number_key("INV/2026/042")


def test_demo_orders_loaded(db):
    assert db.query(PurchaseOrder).count() == 9 and db.query(Invoice).count() == 0


def test_agent_cannot_pass_a_stranger_off_as_our_vendor(db):
    stranger = invoice(vendor_name="Royal Star Enterprises", vendor_gstin="36AAZFR7777T1Z3", po_number=None)
    result = run(db, stranger, [call("submit_match", vendor_id=1, po_number="PO-1001", lines=[{"invoice_line": 0, "order_line_id": 1}])])
    assert codes(result) == ["unknown_vendor"]
    with pytest.raises(ValueError):
        decide(db, result, True, "Looks fine")


def test_known_name_with_a_wrong_gstin_is_a_gstin_problem(db):
    match = Match(vendor_id=1, po_number="PO-1001", lines=[{"invoice_line": 0, "order_line_id": 1}])
    assert [i.code for i in check(db, 1, invoice(vendor_gstin="36AABCS1111K1Z9"), match)] == ["gstin_mismatch"]
