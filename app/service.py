"""service.py - Processes an uploaded invoice and records the decision."""

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import build_graph
from app.checks import check, dec, find_order, find_vendor, number_key
from app.db import Invoice, OrderLine, Vendor
from app.schemas import InvoiceData, Match

logger = logging.getLogger(__name__)


class GeminiBusy(Exception):
    """Gemini is over its limit or down. The invoice is fine, so nothing is saved and it can be sent again."""


# Problems a person cannot wave through, because paying would be wrong whatever the reason
BLOCKING = {"duplicate", "unknown_vendor"}


def process(db: Session, workspace_id: int, filename: str, pdf: bytes, model=None) -> Invoice:
    """Approves the invoice if every check passes. Anything else waits for a person."""
    invoice = Invoice(workspace_id=workspace_id, filename=filename, pdf=pdf, status="needs_review")
    try:
        result = build_graph(db, workspace_id, model).invoke({"pdf": pdf})
    except Exception as error:
        if "timeout" in type(error).__name__.lower() or any(
            code in str(error) for code in ("429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE", "504", "DEADLINE_EXCEEDED")
        ):
            if "PerDay" in str(error):
                raise GeminiBusy("The free daily AI limit is used up. Please try again tomorrow.") from error
            raise GeminiBusy("The AI service is busy. Please try again in a minute.") from error
        logger.exception("Could not process %s", filename)
        invoice.issues = [{"code": "could_not_read", "message": "This file could not be read. Check it by hand."}]
        db.add(invoice)
        db.commit()
        return invoice

    data, match = result["data"], result.get("match") or Match()
    vendor = find_vendor(db, workspace_id, match.vendor_id)
    if vendor:
        _lock(db, vendor.id)
        issues = check(db, workspace_id, data, match)
    else:
        issues = result["issues"]
    invoice.vendor_id = vendor.id if vendor else None
    invoice.number, invoice.number_key = data.invoice_number, number_key(data.invoice_number)
    invoice.date, invoice.total = data.invoice_date, dec(data.total)
    invoice.data, invoice.match = data.model_dump(), match.model_dump()
    invoice.issues = [i.model_dump() for i in issues]
    invoice.steps = result["steps"]
    if not issues:
        _approve(db, invoice, "agent")
    db.add(invoice)
    db.commit()
    return invoice


def decide(db: Session, invoice: Invoice, approve: bool, note: str) -> None:
    """A person's decision on an invoice that is waiting."""
    if invoice.vendor_id:
        _lock(db, invoice.vendor_id)
    db.refresh(invoice, with_for_update=True)
    if invoice.status != "needs_review":
        raise ValueError("This invoice has already been decided.")
    blocking = [i["message"] for i in invoice.issues if i["code"] in BLOCKING]
    if approve and (blocking or invoice.data is None):
        raise ValueError(blocking[0] if blocking else "The file could not be read, so it cannot be approved.")
    invoice.note = note
    if approve:
        _approve(db, invoice, "person")
    else:
        invoice.status, invoice.decided_by = "rejected", "person"
    db.commit()


def _lock(db, vendor_id):
    """One invoice per vendor at a time, so two sent together cannot both pass."""
    db.scalar(select(Vendor).where(Vendor.id == vendor_id).with_for_update())
    db.expire_all()  # Forget what was read before the wait: another invoice may have changed it


def _approve(db, invoice, by):
    invoice.status, invoice.decided_by = "approved", by
    data, match = InvoiceData(**invoice.data), Match(**invoice.match)
    order = find_order(db, invoice.workspace_id, match.po_number)
    allowed = {line.id for line in order.lines} if order else set()
    for m in match.lines:
        if m.order_line_id in allowed and m.invoice_line < len(data.lines):
            line = db.get(OrderLine, m.order_line_id)
            line.billed = line.billed + dec(data.lines[m.invoice_line].quantity)
