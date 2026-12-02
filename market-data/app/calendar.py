"""Quando ci aspettiamo l'ultima giornata di borsa NYSE.

Usiamo il fuso di New York: la chiusura e' sempre alle 16:00 locali, mentre in
Italia e' alle 22:00 o alle 21:00 a seconda delle settimane, perche' l'ora legale
in USA ed Europa non cambia negli stessi giorni.
Semplificazione dichiarata: consideriamo solo i weekend, non le festivita' NYSE.
"""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
DATA_READY = time(17, 0)  # un'ora dopo la chiusura, quando la fonte ha la giornata


def previous_weekday(d: date) -> date:
    d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def expected_last_trading_day(now: datetime | None = None) -> date:
    now = (now or datetime.now(NY)).astimezone(NY)
    today = now.date()
    if today.weekday() < 5 and now.time() >= DATA_READY:
        return today
    return previous_weekday(today)


def next_collection_time(now: datetime | None = None) -> datetime:
    """Prossimo giorno feriale alle DATA_READY di New York."""
    now = (now or datetime.now(NY)).astimezone(NY)
    candidate = datetime.combine(now.date(), DATA_READY, tzinfo=NY)
    while candidate <= now or candidate.weekday() >= 5:
        candidate = datetime.combine(candidate.date() + timedelta(days=1), DATA_READY, tzinfo=NY)
    return candidate
