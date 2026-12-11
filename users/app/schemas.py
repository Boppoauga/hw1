from datetime import datetime

from pydantic import BaseModel, EmailStr


class UserIn(BaseModel):
    email: EmailStr


class UserOut(BaseModel):
    email: str
    created_at: datetime
