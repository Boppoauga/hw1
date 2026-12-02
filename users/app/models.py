from datetime import datetime, timezone

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


class User(Base):
    """L'entita': una riga della tabella users. L'email e' la chiave primaria,
    quindi e' il database a garantire che uno stesso utente esista una volta sola."""
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
