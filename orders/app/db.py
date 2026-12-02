import os

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

# configurazione nell'ambiente (Twelve-Factor, fattore III)
DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./local.db")

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine)


class Base(DeclarativeBase):
    pass


def get_session():
    # una sessione per richiesta, chiusa alla fine della richiesta
    with SessionLocal() as session:
        yield session
