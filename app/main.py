"""main.py - The REST API. Start with: uvicorn app.main:app --reload"""

import os
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import service, workspace
from app.db import Invoice, PurchaseOrder, Workspace, default_url, make_session

MAX_PDF_BYTES = 5 * 1024 * 1024
COOKIE = "workspace"
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"  # true on HTTPS
ADDRESS_HEADER = os.getenv("CLIENT_IP_HEADER")  # Set only when the host adds this header itself

app = FastAPI(title="Invoice Checking Agent")
Sessions = make_session(default_url())


def get_db():
    with Sessions() as db:
        yield db


def visitor(key: str = Cookie(default="", alias=COOKIE), db: Session = Depends(get_db)) -> Workspace | None:
    """The visitor's workspace, or None before their first upload."""
    return workspace.find(db, key)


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


def own_invoice(invoice_id: int, space: Workspace | None = Depends(visitor), db: Session = Depends(get_db)) -> Invoice:
    """Another visitor's invoice looks exactly like one that does not exist."""
    invoice = db.get(Invoice, invoice_id)
    if invoice is None or space is None or invoice.workspace_id != space.id:
        raise HTTPException(404, "Invoice not found.")
    return invoice


@app.post("/api/invoices", response_model=InvoiceDetail, status_code=201)
def upload(
    file: UploadFile, request: Request, response: Response,
    key: str = Cookie(default="", alias=COOKIE), db: Session = Depends(get_db),
):
    pdf = file.file.read(MAX_PDF_BYTES + 1)
    if len(pdf) > MAX_PDF_BYTES:
        raise HTTPException(413, "The file is larger than 5 MB.")
    if not pdf.startswith(b"%PDF"):
        raise HTTPException(415, "Please upload a PDF file.")
    workspace.delete_old(db)
    space = workspace.find(db, key)  # After the cleanup, which may have removed it
    address = (ADDRESS_HEADER and request.headers.get(ADDRESS_HEADER)) or (request.client.host if request.client else "")
    try:
        counted = workspace.count_upload(db, space.id if space else None, address)
    except workspace.LimitReached as error:
        raise HTTPException(429, str(error))
    if space is None:
        space, key = workspace.create(db)
        counted.workspace_id = space.id
    space.last_used = workspace.now()
    try:
        invoice = service.process(db, space.id, file.filename or "invoice.pdf", pdf)
    except service.GeminiBusy as error:
        workspace.forget_upload(db, counted)
        raise HTTPException(503, str(error))
    response.set_cookie(COOKIE, key, max_age=workspace.KEEP_DAYS * 86400, httponly=True, samesite="lax", secure=COOKIE_SECURE)
    return invoice


@app.get("/api/invoices", response_model=list[InvoiceSummary])
def list_invoices(status: str | None = None, space: Workspace | None = Depends(visitor), db: Session = Depends(get_db)):
    if space is None:
        return []
    query = select(Invoice).where(Invoice.workspace_id == space.id).order_by(Invoice.id.desc())
    return db.scalars(query.where(Invoice.status == status) if status else query).all()


@app.get("/api/invoices/{invoice_id}", response_model=InvoiceDetail)
def get_invoice(invoice: Invoice = Depends(own_invoice)):
    return invoice


@app.get("/api/invoices/{invoice_id}/file")
def get_file(invoice: Invoice = Depends(own_invoice)):
    return Response(invoice.pdf, media_type="application/pdf", headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


@app.post("/api/invoices/{invoice_id}/decision", response_model=InvoiceDetail)
def decide(decision: Decision, invoice: Invoice = Depends(own_invoice), db: Session = Depends(get_db)):
    try:
        service.decide(db, invoice, decision.approve, decision.note)
    except ValueError as error:
        raise HTTPException(409, str(error))
    return invoice


@app.get("/api/orders")
def list_orders(space: Workspace | None = Depends(visitor), db: Session = Depends(get_db)):
    if space is None:
        return []
    orders = db.scalars(select(PurchaseOrder).where(PurchaseOrder.workspace_id == space.id))
    return [{"number": o.number, "vendor": o.vendor.name, "open": o.is_open, "lines": [
        {"id": x.id, "description": x.description, "unit_price": x.unit_price, "gst_rate": x.gst_rate,
         "received": x.received, "billed": x.billed} for x in o.lines]} for o in orders]


# The built React app. In development, Vite serves it instead.
DIST = Path(__file__).parent.parent / "frontend" / "dist"
if DIST.exists():
    app.mount("/", StaticFiles(directory=DIST, html=True))
