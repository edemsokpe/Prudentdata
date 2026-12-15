"""Database connection and SQLAlchemy models for PrudentData."""
import os
from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, Numeric, String, create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://user:password@localhost/prudentdata")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]
engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_recycle=300)
Session = sessionmaker(bind=engine, expire_on_commit=False)
Base = declarative_base()


class Bundle(Base):
    __tablename__ = "bundles"
    id = Column(Integer, primary_key=True)
    name = Column(String(80), nullable=False)
    network = Column(String(30), nullable=False, default="MTN")
    size_gb = Column(Numeric(8, 2), nullable=False)
    product_id = Column(Integer, nullable=True, unique=True)
    wholesale_price = Column(Numeric(10, 2), nullable=True)
    price = Column(Numeric(10, 2), nullable=False)
    active = Column(Integer, nullable=False, default=1)


class Order(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True)
    transaction_id = Column(String(40), unique=True, index=True, nullable=False)
    order_code = Column(String(16), nullable=False)
    phone = Column(String(10), nullable=False, index=True)
    email = Column(String(254), nullable=False)
    bundle_id = Column(Integer, nullable=False)
    amount = Column(Numeric(10, 2), nullable=False)
    status = Column(String(30), default="payment_pending", nullable=False, index=True)
    retries = Column(Integer, default=0, nullable=False)
    datamines_client_ref = Column(String(100), unique=True, nullable=True)
    datamines_reference = Column(String(100), nullable=True)
    refund_reference = Column(String(100), nullable=True)
    last_error = Column(String(500), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


def migrate_schema() -> None:
    """Add columns to existing installations; create_all alone doesn't alter tables."""
    statements = [
        "ALTER TABLE bundles ADD COLUMN IF NOT EXISTS network VARCHAR(30) NOT NULL DEFAULT 'MTN'",
        "ALTER TABLE bundles ADD COLUMN IF NOT EXISTS wholesale_price NUMERIC(10,2)",
        "ALTER TABLE bundles ADD COLUMN IF NOT EXISTS active INTEGER NOT NULL DEFAULT 1",
        "ALTER TABLE orders ADD COLUMN IF NOT EXISTS email VARCHAR(254) NOT NULL DEFAULT 'support@prudentdata.invalid'",
        "ALTER TABLE orders ADD COLUMN IF NOT EXISTS datamines_client_ref VARCHAR(100)",
        "ALTER TABLE orders ADD COLUMN IF NOT EXISTS datamines_reference VARCHAR(100)",
        "ALTER TABLE orders ADD COLUMN IF NOT EXISTS refund_reference VARCHAR(100)",
        "ALTER TABLE orders ADD COLUMN IF NOT EXISTS last_error VARCHAR(500)",
        "ALTER TABLE orders ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP",
    ]
    with engine.begin() as conn:
        for statement in statements:
            conn.execute(text(statement))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_orders_datamines_client_ref ON orders (datamines_client_ref) WHERE datamines_client_ref IS NOT NULL"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_bundles_product_id ON bundles (product_id) WHERE product_id IS NOT NULL"))
