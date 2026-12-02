from datetime import datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class OrderIn(BaseModel):
    user_email: EmailStr
    symbol: str = Field(min_length=1, max_length=16, pattern=r"^[A-Za-z0-9.\-]+$")
    side: Literal["BUY", "SELL"]
    quantity: int = Field(gt=0)


class OrderOut(BaseModel):
    id: str
    user_email: str
    symbol: str
    side: str
    quantity: int
    status: str
    reason: str | None
    price_cents: int | None
    price_date: str | None
    cash_after_cents: int | None
    position_after: int | None
    attempts: int
    created_at: datetime
    updated_at: datetime
