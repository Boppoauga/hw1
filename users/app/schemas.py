from datetime import datetime

from pydantic import BaseModel, EmailStr


class UserIn(BaseModel):
    """Quello che il client invia per registrarsi."""
    email: EmailStr


class UserOut(BaseModel):
    """Quello che il servizio restituisce."""
    email: str
    created_at: datetime
