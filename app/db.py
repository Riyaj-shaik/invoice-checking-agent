"""db.py - Database tables. SQLite on a laptop, PostgreSQL when DATABASE_URL is set."""

import os
from datetime import datetime, timezone
from decimal import Decimal

from dotenv import load_dotenv
from sqlalchemy import JSON, ForeignKey, LargeBinary, Numeric, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

load_dotenv()

Money = Numeric(12, 2)


class Base(DeclarativeBase):
    pass


class Vendor(Base):
    __tablename__ = "vendors"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    gstin: Mapped[str] = mapped_column(unique=True)
    bank_account: Mapped[str]


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    number: Mapped[str] = mapped_column(primary_key=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"))
    is_open: Mapped[bool] = mapped_column(default=True)
    vendor: Mapped[Vendor] = relationship()
    lines: Mapped[list["OrderLine"]] = relationship(order_by="OrderLine.id")


class OrderLine(Base):
    __tablename__ = "order_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    po_number: Mapped[str] = mapped_column(ForeignKey("purchase_orders.number"))
    description: Mapped[str]
    unit_price: Mapped[Decimal] = mapped_column(Money)
    gst_rate: Mapped[Decimal] = mapped_column(Numeric(4, 1))
    received: Mapped[Decimal] = mapped_column(Money)  # Goods that have arrived
    billed: Mapped[Decimal] = mapped_column(Money, default=0)  # Already on approved invoices


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str]
    pdf: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    status: Mapped[str]  # approved, needs_review or rejected
    decided_by: Mapped[str | None]  # "agent" or "person"; empty while waiting
    note: Mapped[str | None]
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"))
    number: Mapped[str | None]
    number_key: Mapped[str | None]  # Number without punctuation, for finding duplicates
    date: Mapped[str | None]
    total: Mapped[Decimal | None] = mapped_column(Money)
    data: Mapped[dict | None] = mapped_column(JSON)  # Everything read from the PDF
    match: Mapped[dict | None] = mapped_column(JSON)
    issues: Mapped[list] = mapped_column(JSON, default=list)
    steps: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(timezone.utc))


def make_session(url: str):
    if url.startswith("postgres"):
        url = "postgresql+psycopg://" + url.split("://", 1)[1]
    engine = create_engine(url, pool_pre_ping=True)
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)


def default_url() -> str:
    return os.getenv("DATABASE_URL") or "sqlite:///invoices.db"
