"""schemas.py - The shape of the data that Gemini must return."""

from pydantic import BaseModel, Field


class InvoiceLine(BaseModel):
    description: str
    quantity: float
    unit_price: float = Field(description="Price of one unit before GST")
    gst_rate: float = Field(description="Total GST percentage, for example 18")
    amount: float = Field(description="Line amount before GST, exactly as printed")


class InvoiceData(BaseModel):
    """Copy values exactly as printed. Never correct or calculate them."""

    vendor_name: str
    vendor_gstin: str | None = Field(description="GSTIN of the seller, not of the buyer")
    invoice_number: str
    invoice_date: str = Field(description="As YYYY-MM-DD. Dates are printed day first.")
    po_number: str | None = Field(description="Purchase order number, or null if none is printed")
    lines: list[InvoiceLine]
    subtotal: float
    cgst: float = Field(description="0 if not printed")
    sgst: float = Field(description="0 if not printed")
    igst: float = Field(description="0 if not printed")
    total: float
    bank_account: str | None


class LineMatch(BaseModel):
    invoice_line: int = Field(description="Position on the invoice, starting at 0")
    order_line_id: int


class Match(BaseModel):
    vendor_id: int | None = None
    po_number: str | None = None
    lines: list[LineMatch] = []


class Issue(BaseModel):
    code: str
    message: str
