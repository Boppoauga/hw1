"""Livello dati: l'unico codice del servizio che scrive SQL."""
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import CollectionRun, Price, WatchItem, now_utc


class MarketRepository:
    def __init__(self, session: Session):
        self.session = session

    # --- watchlist -------------------------------------------------------
    def get_watch(self, email: str, symbol: str) -> WatchItem | None:
        return self.session.get(WatchItem, (email, symbol))

    def add_watch(self, email: str, symbol: str) -> tuple[WatchItem, bool]:
        """Aggiunge (email, simbolo). Restituisce (riga, creata_ora); la chiave
        primaria decide se due richieste concorrenti aggiungono la stessa coppia."""
        item = WatchItem(user_email=email, symbol=symbol)
        self.session.add(item)
        try:
            self.session.commit()
            return item, True
        except IntegrityError:
            self.session.rollback()
            return self.get_watch(email, symbol), False

    def remove_watch(self, email: str, symbol: str) -> bool:
        item = self.get_watch(email, symbol)
        if item is None:
            return False
        self.session.delete(item)
        self.session.commit()
        return True

    def list_watch(self, email: str) -> list[WatchItem]:
        stmt = select(WatchItem).where(WatchItem.user_email == email).order_by(WatchItem.symbol)
        return list(self.session.scalars(stmt))

    def watched_symbols(self) -> list[str]:
        """I simboli distinti di tutte le watchlist: uno per chiamata alla fonte."""
        stmt = select(WatchItem.symbol).distinct().order_by(WatchItem.symbol)
        return list(self.session.scalars(stmt))

    # --- prezzi ----------------------------------------------------------
    def upsert_prices(self, rows: list[dict]) -> int:
        """Scrive le righe OHLCV. INSERT ... ON CONFLICT DO UPDATE sulla chiave
        (symbol, day): raccogliere due volte la stessa giornata non duplica nulla,
        quindi la raccolta si puo' ripetere senza danni (idempotente)."""
        if not rows:
            return 0
        stmt = insert(Price).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=[Price.symbol, Price.day],
            set_={c: stmt.excluded[c] for c in ("open", "high", "low", "close", "volume", "fetched_at")},
        )
        self.session.execute(stmt)
        self.session.commit()
        return len(rows)

    def has_prices(self, symbol: str) -> bool:
        stmt = select(func.count()).select_from(Price).where(Price.symbol == symbol)
        return self.session.scalar(stmt) > 0

    def last_prices(self, symbol: str, n: int, up_to: date | None = None) -> list[Price]:
        stmt = select(Price).where(Price.symbol == symbol)
        if up_to is not None:
            stmt = stmt.where(Price.day <= up_to)
        stmt = stmt.order_by(Price.day.desc()).limit(n)
        return list(self.session.scalars(stmt))

    def last_day(self, symbol: str) -> date | None:
        return self.session.scalar(select(func.max(Price.day)).where(Price.symbol == symbol))

    # --- raccolte --------------------------------------------------------
    def start_run(self, trigger: str) -> CollectionRun:
        run = CollectionRun(trigger=trigger, status="running")
        self.session.add(run)
        self.session.commit()
        return run

    def finish_run(self, run: CollectionRun) -> None:
        run.finished_at = now_utc()
        self.session.commit()
        self.session.refresh(run)

    def recent_runs(self, n: int) -> list[CollectionRun]:
        stmt = select(CollectionRun).order_by(CollectionRun.id.desc()).limit(n)
        return list(self.session.scalars(stmt))
