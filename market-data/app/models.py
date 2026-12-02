from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import BigInteger, Date, DateTime, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


class WatchItem(Base):
    """Un simbolo seguito da un utente. La coppia (utente, simbolo) e' la chiave:
    seguire due volte lo stesso simbolo non crea una seconda riga."""
    __tablename__ = "watchlist"

    user_email: Mapped[str] = mapped_column(String(320), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class Price(Base):
    """Una giornata di borsa di un simbolo (OHLCV): una riga per simbolo e giornata."""
    __tablename__ = "prices"

    symbol: Mapped[str] = mapped_column(String(16), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    open: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    high: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    low: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    close: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    volume: Mapped[int] = mapped_column(BigInteger)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class CollectionRun(Base):
    """Una raccolta dalla fonte esterna, riuscita o no: serve a sapere quando
    e' andata l'ultima e a mostrarlo al client."""
    __tablename__ = "collection_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trigger: Mapped[str] = mapped_column(String(16))          # schedule, startup, manual
    status: Mapped[str] = mapped_column(String(16))           # running, ok, partial, failed
    symbols: Mapped[int] = mapped_column(Integer, default=0)   # simboli da raccogliere
    api_calls: Mapped[int] = mapped_column(Integer, default=0)  # chiamate alla fonte (crediti)
    rows: Mapped[int] = mapped_column(Integer, default=0)     # righe scritte
    error: Mapped[str | None] = mapped_column(Text)
