from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field


class WatchIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=16, pattern=r"^[A-Za-z0-9.\-]+$")


class WatchOut(BaseModel):
    user_email: str
    symbol: str
    created_at: datetime
    backfill: str | None = None  # esito del recupero dello storico, solo alla prima aggiunta


class PriceOut(BaseModel):
    symbol: str
    day: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int


class LastClose(BaseModel):
    symbol: str
    date: date          # la data della chiusura: il client vede se il dato e' vecchio
    close: Decimal
    stale: bool         # true se manca almeno una giornata di borsa piu' recente


class AverageClose(BaseModel):
    symbol: str
    days_requested: int
    days_found: int     # puo' essere minore se lo storico e' piu' corto
    average_close: Decimal
    from_date: date
    to_date: date


class CollectionOut(BaseModel):
    id: int
    started_at: datetime
    finished_at: datetime | None
    trigger: str
    status: str
    symbols: int
    api_calls: int
    rows: int
    error: str | None
