"""main.py - The REST API. Start with: uvicorn app.main:app --reload"""

from datetime import datetime
from decimal import Decimal
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Response, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import demo_data, service
from app.db import Invoice, PurchaseOrder, Vendor, default_url, make_session

MAX_PDF_BYTES = 5 * 1024 * 1024

app = FastAPI(title="Invoice Checking Agent")
Sessions = make_session(default_url())
with Sessions() as start:
    if start.scalar(select(Vendor).limit(1)) is None:
        demo_data.load(start)


def get_db():
    with Sessions() as db:
        yield db


class InvoiceSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    filename: str
    status: str
    decided_by: str | None
    number: str | None
    date: str | None
    total: Decimal | None
    issues: list[dict]
    created_at: datetime


class InvoiceDetail(InvoiceSummary):
    data: dict | None
    match: dict | None
    steps: list[str]
    note: str | None


class Decision(BaseModel):
    approve: bool
    note: str = ""


def find(db: Session, invoice_id: int) -> Invoice:
    invoice = db.get(Invoice, invoice_id)
    if invoice is None:
        raise HTTPException(404, "Invoice not found.")
    return invoice


@app.post("/api/invoices", response_model=InvoiceDetail, status_code=201)
def upload(file: UploadFile, db: Session = Depends(get_db)):
    pdf = file.file.read(MAX_PDF_BYTES + 1)
    if len(pdf) > MAX_PDF_BYTES:
        raise HTTPException(413, "The file is larger than 5 MB.")
    if not pdf.startswith(b"%PDF"):
        raise HTTPException(415, "Please upload a PDF file.")
    try:
        return service.process(db, file.filename or "invoice.pdf", pdf)
    except service.GeminiBusy as error:
        raise HTTPException(503, str(error))


@app.get("/api/invoices", response_model=list[InvoiceSummary])
def list_invoices(status: str | None = None, db: Session = Depends(get_db)):
    query = select(Invoice).order_by(Invoice.id.desc())
    return db.scalars(query.where(Invoice.status == status) if status else query).all()


@app.get("/api/invoices/{invoice_id}", response_model=InvoiceDetail)
def get_invoice(invoice_id: int, db: Session = Depends(get_db)):
    return find(db, invoice_id)


@app.get("/api/invoices/{invoice_id}/file")
def get_file(invoice_id: int, db: Session = Depends(get_db)):
    return Response(find(db, invoice_id).pdf, media_type="application/pdf", headers={"X-Content-Type-Options": "nosniff"})


@app.post("/api/invoices/{invoice_id}/decision", response_model=InvoiceDetail)
def decide(invoice_id: int, decision: Decision, db: Session = Depends(get_db)):
    invoice = find(db, invoice_id)
    try:
        service.decide(db, invoice, decision.approve, decision.note)
    except ValueError as error:
        raise HTTPException(409, str(error))
    return invoice


@app.get("/api/orders")
def list_orders(db: Session = Depends(get_db)):
    return [{"number": o.number, "vendor": o.vendor.name, "open": o.is_open, "lines": [
        {"id": x.id, "description": x.description, "unit_price": x.unit_price, "gst_rate": x.gst_rate,
         "received": x.received, "billed": x.billed} for x in o.lines]} for o in db.scalars(select(PurchaseOrder))]


# The built React app. In development, Vite serves it instead.
DIST = Path(__file__).parent.parent / "frontend" / "dist"
if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True))
