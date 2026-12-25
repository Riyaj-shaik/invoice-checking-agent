"""demo_data.py - A fictional buyer with fictional vendors and orders."""

from decimal import Decimal

from sqlalchemy.orm import Session

from app.db import OrderLine, PurchaseOrder, Vendor, Workspace

BUYER = {"name": "Deccan Foods Pvt Ltd", "gstin": "36AAACD0000A1Z5", "address": "Banjara Hills, Hyderabad, Telangana"}

# name, GSTIN (the first two digits are the state), bank account
VENDORS = [
    ("Sai Krishna Packaging Pvt Ltd", "36AABCS1111K1Z2", "50100011112222"),
    ("Nandi Office Supplies", "36AAFFN2222L1Z8", "33445500667788"),
    ("Bluepeak Computers LLP", "29AAGFB3333M1Z4", "91802033004455"),
    ("Coastal Spice Traders", "37AACFC4444N1Z6", "62001122334455"),
    ("Sunrise Electricals", "36AAHFS5555P1Z1", "77008899001122"),
    ("Metro Clean Services Pvt Ltd", "27AADCM6666Q1Z9", "10203040506070"),
]

# number, vendor position, open, [description, price, GST %, received]
ORDERS = [
    ("PO-1001", 0, True, [("Corrugated Box 12x10x8 inch, 5 ply", "42.00", 18, 1000), ("BOPP Packing Tape 48mm x 65m, brown", "38.50", 18, 300)]),
    ("PO-1002", 0, True, [("Corrugated Box 18x12x12 inch, 5 ply", "68.00", 18, 500), ("Bubble Wrap Roll 1m x 100m", "1150.00", 18, 12)]),
    ("PO-1003", 1, True, [("A4 Copier Paper 75 GSM, 500 sheets", "245.00", 12, 100), ("Ball Pen Blue, box of 50", "210.00", 18, 20), ("Lever Arch File A4", "95.00", 18, 80)]),
    ("PO-1004", 1, False, [("Whiteboard Marker Black, box of 10", "180.00", 18, 30)]),
    ("PO-1005", 2, True, [("Wireless Keyboard and Mouse Combo", "1350.00", 18, 25), ("24 inch Full HD Monitor", "8900.00", 18, 10)]),
    ("PO-1006", 2, True, [("USB-C Docking Station 9-in-1", "4200.00", 18, 8), ("HDMI Cable 2 metre", "240.00", 18, 40)]),
    ("PO-1007", 3, True, [("Guntur Red Chilli Powder, 25 kg bag", "5400.00", 5, 14), ("Turmeric Powder, 25 kg bag", "3800.00", 5, 10)]),
    ("PO-1008", 4, True, [("LED Panel Light 18W, cool white", "410.00", 18, 60), ("Copper Wire 2.5 sq mm, 90m coil", "2150.00", 18, 15)]),
    ("PO-1009", 5, True, [("Floor Cleaner Concentrate, 5 litre can", "520.00", 18, 40), ("Microfibre Mop Set", "640.00", 18, 20)]),
]


def load(db: Session, key_hash: str = "demo") -> Workspace:
    """Creates a workspace with its own copy of the vendors and orders."""
    workspace = Workspace(key_hash=key_hash)
    db.add(workspace)
    db.flush()
    vendors = [Vendor(workspace_id=workspace.id, name=n, gstin=g, bank_account=b) for n, g, b in VENDORS]
    db.add_all(vendors)
    db.flush()
    for number, vendor, is_open, lines in ORDERS:
        db.add(PurchaseOrder(workspace_id=workspace.id, number=number, vendor_id=vendors[vendor].id, is_open=is_open, lines=[
            OrderLine(description=d, unit_price=Decimal(p), gst_rate=Decimal(g), received=Decimal(r), billed=Decimal(0))
            for d, p, g, r in lines]))
    db.commit()
    return workspace
