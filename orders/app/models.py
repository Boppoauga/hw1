from datetime import datetime, timezone

from sqlalchemy import BigInteger, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


class Order(Base):
    """Un ordine e il suo esito.

    status:
      PENDING   ricevuto, esito non ancora noto (per esempio portfolio non ha risposto):
                verra' completato dal client che ripete la richiesta o dal recupero automatico
      EXECUTED  applicato al portafoglio
      REJECTED  rifiutato (reason dice perche')
    """
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)          # = order_id inviato a portfolio
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)  # scelto dal client
    user_email: Mapped[str] = mapped_column(String(320), index=True)
    symbol: Mapped[str] = mapped_column(String(16))
    side: Mapped[str] = mapped_column(String(4))                            # BUY o SELL
    quantity: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16), default="PENDING")
    reason: Mapped[str | None] = mapped_column(String(64))
    price_cents: Mapped[int | None] = mapped_column(BigInteger)              # fissato al primo tentativo
    price_date: Mapped[str | None] = mapped_column(String(10))
    cash_after_cents: Mapped[int | None] = mapped_column(BigInteger)
    position_after: Mapped[int | None] = mapped_column(BigInteger)
    attempts: Mapped[int] = mapped_column(Integer, default=0)                # chiamate a portfolio
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)
