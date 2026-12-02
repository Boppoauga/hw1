"""Livello service: le regole di market-data, senza HTTP e senza SQL."""
import logging
import os
import threading
import time
from decimal import ROUND_HALF_UP, Decimal

from . import twelvedata, users_client
from .calendar import expected_last_trading_day
from .db import SessionLocal
from .repository import MarketRepository

log = logging.getLogger("market-data")

HISTORY_DAYS = int(os.environ.get("HISTORY_DAYS", "30"))        # storico quando si segue un nuovo simbolo
DAILY_OUTPUTSIZE = int(os.environ.get("DAILY_OUTPUTSIZE", "5"))  # giornate chieste ogni giorno: copre i giorni saltati
MIN_INTERVAL = float(os.environ.get("TWELVE_DATA_MIN_INTERVAL", "8"))  # 60 s / 8 crediti al minuto


class UnknownUser(Exception):
    pass


class NoPrices(Exception):
    pass


def normalize_symbol(symbol: str) -> str:
    return symbol.strip().upper()


def watch(email: str, symbol: str, repo: MarketRepository):
    """Aggiunge un simbolo alla watchlist. Idempotente sulla coppia (email, simbolo).
    Alla prima aggiunta di un simbolo che nessuno segue ancora, recupera lo storico."""
    email, symbol = email.strip().lower(), normalize_symbol(symbol)
    if not users_client.user_exists(email):   # UsersUnavailable -> 503 nella route
        raise UnknownUser()
    item, created = repo.add_watch(email, symbol)
    backfill = None
    if created and not repo.has_prices(symbol):
        try:
            rows = twelvedata.fetch_daily(symbol, HISTORY_DAYS)
            repo.upsert_prices(rows)
            backfill = f"ok: {len(rows)} days"
        except twelvedata.SourceError as exc:
            # il simbolo resta seguito: lo storico arrivera' con la prossima raccolta
            log.warning("backfill failed symbol=%s err=%s", symbol, exc)
            backfill = f"failed: {exc}; retried at next collection"
    return item, created, backfill


def last_close(symbol: str, repo: MarketRepository) -> dict:
    symbol = normalize_symbol(symbol)
    expected = expected_last_trading_day()
    prices = repo.last_prices(symbol, 1, up_to=expected)  # mai una giornata non ancora chiusa
    if not prices:
        raise NoPrices()
    p = prices[0]
    return {"symbol": symbol, "date": p.day, "close": p.close, "stale": p.day < expected}


def average_close(symbol: str, n: int, repo: MarketRepository) -> dict:
    symbol = normalize_symbol(symbol)
    prices = repo.last_prices(symbol, n, up_to=expected_last_trading_day())
    if not prices:
        raise NoPrices()
    avg = sum(p.close for p in prices) / Decimal(len(prices))
    return {"symbol": symbol, "days_requested": n, "days_found": len(prices),
            "average_close": avg.quantize(Decimal("0.0001"), ROUND_HALF_UP),
            "from_date": prices[-1].day, "to_date": prices[0].day}


# --- raccolta giornaliera ------------------------------------------------
_collect_lock = threading.Lock()  # una sola raccolta alla volta in questo processo


def collect(trigger: str) -> int | None:
    """Raccoglie le ultime DAILY_OUTPUTSIZE giornate di ogni simbolo seguito.

    - Una chiamata per simbolo distinto, non per utente: 10 utenti che seguono AAPL = 1 credito.
    - Una pausa di MIN_INTERVAL secondi tra le chiamate rispetta gli 8 crediti al minuto.
    - L'upsert rende la raccolta idempotente: rifarla o farla da due repliche non duplica righe.
    - Chiedere 5 giornate e non 1 recupera da solo i giorni saltati (servizio spento, errore).
    Restituisce l'id della raccolta, o None se ne era gia' in corso un'altra.
    """
    if not _collect_lock.acquire(blocking=False):
        log.info("collection already running, skipped trigger=%s", trigger)
        return None
    try:
        with SessionLocal() as session:
            repo = MarketRepository(session)
            run = repo.start_run(trigger)
            symbols = repo.watched_symbols()
            run.symbols = len(symbols)
            failures = []

            def count_call():
                run.api_calls += 1
            for i, symbol in enumerate(symbols):
                if i > 0:
                    time.sleep(MIN_INTERVAL)
                try:
                    try:
                        size = DAILY_OUTPUTSIZE if repo.has_prices(symbol) else HISTORY_DAYS
                        rows = twelvedata.fetch_daily(symbol, size, count_call)
                    except twelvedata.SourceError as exc:
                        if not exc.rate_limited:
                            raise
                        log.warning("rate limited, waiting 60 s symbol=%s", symbol)
                        time.sleep(60)
                        rows = twelvedata.fetch_daily(symbol, size, count_call)
                    run.rows += repo.upsert_prices(rows)
                except twelvedata.SourceError as exc:
                    failures.append(f"{symbol}: {exc}")
                    log.error("collection failed symbol=%s err=%s", symbol, exc)
            if failures:
                run.status = "failed" if len(failures) == len(symbols) else "partial"
                run.error = "; ".join(failures)[:2000]
            else:
                run.status = "ok"
            repo.finish_run(run)
            log.info("collection done id=%d status=%s symbols=%d calls=%d rows=%d",
                     run.id, run.status, run.symbols, run.api_calls, run.rows)
            return run.id
    finally:
        _collect_lock.release()
