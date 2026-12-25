"""
checks.py - The rules that decide whether an invoice is safe to approve.
Plain code only. The AI never sees or changes these decisions.
"""

import re
from decimal import ROUND_HALF_UP, Decimal
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import Invoice, OrderLine, PurchaseOrder, Vendor
from app.schemas import InvoiceData, Issue, Match

BUYER_STATE = "36"  # Telangana: the first two digits of the buyer's GSTIN
AUTO_APPROVE_LIMIT = Decimal(100_000)
ROUNDING = Decimal(1)  # Invoices are often rounded to the nearest rupee


def dec(value) -> Decimal:
    return Decimal(str(value))


def rs(value) -> str:
    return f"Rs. {dec(value):,.2f}"


def number_key(number: str) -> str:
    """INV/2026/041 and inv-2026-041 are the same invoice."""
    return re.sub(r"[^A-Z0-9]", "", number.upper())


def same_company(name: str, vendor: Vendor) -> bool:
    """True for small differences, such as "Sai Krishna Packaging" and "Sai Krishna Packaging Pvt Ltd"."""
    short = [re.sub(r"\b(pvt|private|ltd|limited|llp|co|company|and)\b|[^a-z0-9]", "", n.lower()) for n in (name, vendor.name)]
    return SequenceMatcher(None, *short).ratio() >= 0.75


def find_vendor(db: Session, workspace_id: int, vendor_id: int | None) -> Vendor | None:
    return db.scalar(select(Vendor).where(Vendor.id == vendor_id, Vendor.workspace_id == workspace_id))


def find_order(db: Session, workspace_id: int, number: str | None) -> PurchaseOrder | None:
    return db.scalar(select(PurchaseOrder).where(PurchaseOrder.number == number, PurchaseOrder.workspace_id == workspace_id))


def check(db: Session, workspace_id: int, data: InvoiceData, match: Match) -> list[Issue]:
    issues: list[Issue] = []

    def add(code, message):
        issues.append(Issue(code=code, message=message))

    _check_math(data, add)

    vendor = find_vendor(db, workspace_id, match.vendor_id)
    # The agent can pick the wrong vendor, so the name or the GSTIN must agree with our record
    if vendor and number_key(data.vendor_gstin or "") != vendor.gstin and not same_company(data.vendor_name, vendor):
        vendor = None
    if vendor is None:
        add("unknown_vendor", f"{data.vendor_name} is not an approved vendor.")
        return issues

    _check_vendor(data, vendor, add)
    _check_duplicate(db, data, vendor, add)
    _check_order(data, find_order(db, workspace_id, match.po_number), match, vendor, add)
    if dec(data.total) > AUTO_APPROVE_LIMIT:
        add("over_limit", f"Totals above Rs. {AUTO_APPROVE_LIMIT:,} always need a person.")
    return issues


def _check_math(data, add):
    for line in data.lines:
        expected = dec(line.quantity) * dec(line.unit_price)
        if abs(expected - dec(line.amount)) > ROUNDING:
            add("wrong_math", f"{line.description}: {line.quantity:g} x {rs(line.unit_price)} is {rs(expected)}, "
                              f"but the invoice says {rs(line.amount)}.")
    lines_total = sum((dec(line.amount) for line in data.lines), Decimal(0))
    if abs(lines_total - dec(data.subtotal)) > ROUNDING:
        add("wrong_math", f"The lines add up to {rs(lines_total)}, but the subtotal is {rs(data.subtotal)}.")
    gst = dec(data.cgst) + dec(data.sgst) + dec(data.igst)
    if abs(dec(data.subtotal) + gst - dec(data.total)) > ROUNDING:
        add("wrong_math", f"Subtotal plus GST is {rs(dec(data.subtotal) + gst)}, but the total is {rs(data.total)}.")


def _check_vendor(data, vendor, add):
    if number_key(data.vendor_gstin or "") != vendor.gstin:
        add("gstin_mismatch", f"The GSTIN is {data.vendor_gstin or 'missing'}. Our record for {vendor.name} is {vendor.gstin}.")
    if data.bank_account and number_key(data.bank_account) != vendor.bank_account:
        add("bank_changed", f"The bank account is not the one on record for {vendor.name}. Call the vendor before paying.")


def _check_duplicate(db, data, vendor, add):
    earlier = db.scalars(select(Invoice).where(Invoice.vendor_id == vendor.id, Invoice.status != "rejected"))
    for old in earlier:
        if old.number_key == number_key(data.invoice_number):
            add("duplicate", f"We already have invoice {old.number} from {vendor.name}.")
            return
        if old.total == dec(data.total).quantize(Decimal("0.01"), ROUND_HALF_UP) and old.date == data.invoice_date:
            add("possible_duplicate", f"Same date and total as invoice {old.number}, with a different number.")
            return


def _check_order(data, order, match, vendor, add):
    if order is None or order.vendor_id != vendor.id:
        add("no_order", f"No purchase order from {vendor.name} fits this invoice.")
        return
    if data.po_number and number_key(data.po_number) != number_key(order.number):
        add("wrong_po_number", f"The invoice says {data.po_number}, but the goods fit {order.number}.")
    if not order.is_open:
        add("order_closed", f"{order.number} is already closed.")

    order_lines = {line.id: line for line in order.lines}
    matched = {m.invoice_line: order_lines.get(m.order_line_id) for m in match.lines}
    billed_now: dict[int, Decimal] = {}
    expected_gst = Decimal(0)
    for position, line in enumerate(data.lines):
        ordered: OrderLine | None = matched.get(position)
        if ordered is None:
            add("not_ordered", f"{line.description} is not on {order.number}.")
            continue
        if dec(line.unit_price) > ordered.unit_price:
            add("price_too_high", f"{line.description}: charged {rs(line.unit_price)}, agreed {rs(ordered.unit_price)}.")
        billed_now[ordered.id] = billed_now.get(ordered.id, Decimal(0)) + dec(line.quantity)
        remaining = ordered.received - ordered.billed
        if billed_now[ordered.id] > remaining:
            add("quantity_too_high", f"{line.description}: billed {line.quantity:g}, but only {remaining.normalize():f} "
                                     "received and not yet billed.")
        if dec(line.gst_rate) != ordered.gst_rate:
            add("wrong_gst", f"{line.description}: GST is {line.gst_rate:g}%, but should be {ordered.gst_rate.normalize():f}%.")
        expected_gst += dec(line.amount) * dec(line.gst_rate) / 100

    # Same state: half CGST, half SGST. Another state: all IGST.
    if vendor.gstin.startswith(BUYER_STATE):
        expected = (expected_gst / 2, expected_gst / 2, Decimal(0))
    else:
        expected = (Decimal(0), Decimal(0), expected_gst)
    printed = (dec(data.cgst), dec(data.sgst), dec(data.igst))
    if None not in [matched.get(i) for i in range(len(data.lines))] and any(
        abs(e - p) > ROUNDING for e, p in zip(expected, printed)
    ):
        kind = "CGST and SGST" if expected[2] == 0 else "IGST"
        add("wrong_gst", f"GST should be {rs(expected_gst)} as {kind}. "
                         f"The invoice has CGST {rs(data.cgst)}, SGST {rs(data.sgst)}, IGST {rs(data.igst)}.")
