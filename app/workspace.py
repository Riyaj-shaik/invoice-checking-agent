"""
workspace.py - A private copy of the demo for each visitor, without a login.

The browser keeps a random key in a cookie that page scripts cannot read. We store only its hash.
"""

import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app import demo_data
from app.db import Invoice, OrderLine, PurchaseOrder, Upload, Vendor, Workspace

KEEP_DAYS = 7
VISITOR_LIMIT = int(os.getenv("UPLOADS_PER_VISITOR", "20"))  # In 24 hours
TOTAL_LIMIT = int(os.getenv("UPLOADS_IN_TOTAL", "100"))  # In 24 hours, so the free Gemini limit is not used up


class LimitReached(Exception):
    pass


def hashed(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def now() -> datetime:
    return datetime.now(timezone.utc)


def find(db: Session, key: str) -> Workspace | None:
    return db.scalar(select(Workspace).where(Workspace.key_hash == hashed(key))) if key else None


def create(db: Session) -> tuple[Workspace, str]:
    key = secrets.token_urlsafe(32)
    return demo_data.load(db, hashed(key)), key


def count_upload(db: Session, workspace_id: int | None, address: str) -> Upload:
    """Records an upload, or raises LimitReached. The address is counted too, so clearing cookies does not reset the limit."""
    upload = Upload(workspace_id=workspace_id, address_hash=hashed(address))
    db.add(upload)
    db.commit()  # Recorded before counting, so uploads sent together cannot all slip through
    today = select(func.count()).select_from(Upload).where(Upload.created_at > now() - timedelta(days=1))
    visitor = Upload.address_hash == upload.address_hash
    if workspace_id:
        visitor = or_(visitor, Upload.workspace_id == workspace_id)
    message = None
    if db.scalar(today.where(visitor)) > VISITOR_LIMIT:
        message = f"You have checked {VISITOR_LIMIT} invoices in 24 hours, which is the demo's limit. Please come back tomorrow."
    elif db.scalar(today) > TOTAL_LIMIT:
        message = "The demo has reached its limit for today. Please come back tomorrow."
    if message:
        forget_upload(db, upload)
        raise LimitReached(message)
    return upload


def forget_upload(db: Session, upload: Upload) -> None:
    db.delete(upload)
    db.commit()


def delete_old(db: Session) -> None:
    """Removes counts after a day, and workspaces that nobody has used for a week."""
    unused = Workspace.last_used < now() - timedelta(days=KEEP_DAYS)
    old = select(Workspace.id).where(unused)
    orders = select(PurchaseOrder.id).where(PurchaseOrder.workspace_id.in_(old))
    for statement in (
        delete(Upload).where(Upload.created_at < now() - timedelta(days=1)),
        delete(Invoice).where(Invoice.workspace_id.in_(old)),
        delete(OrderLine).where(OrderLine.order_id.in_(orders)),
        delete(PurchaseOrder).where(PurchaseOrder.workspace_id.in_(old)),
        delete(Vendor).where(Vendor.workspace_id.in_(old)),
        delete(Workspace).where(unused),
    ):
        db.execute(statement.execution_options(synchronize_session=False))
    db.commit()
