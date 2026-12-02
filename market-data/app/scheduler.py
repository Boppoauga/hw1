"""Raccolta giornaliera: un task asyncio che dorme fino al prossimo giorno feriale
alle 17:00 di New York e poi lancia collect() in un thread."""
import asyncio
import logging
from datetime import datetime

from .calendar import NY, next_collection_time
from .service import collect

log = logging.getLogger("market-data")


async def daily_loop(collect_on_startup: bool) -> None:
    if collect_on_startup:
        # recupera subito cio' che e' mancato mentre il servizio era spento
        try:
            await asyncio.to_thread(collect, "startup")
        except Exception:
            log.exception("startup collection crashed")
    while True:
        target = next_collection_time()
        delay = (target - datetime.now(NY)).total_seconds()
        log.info("next collection at %s (in %.0f s)", target.isoformat(), delay)
        await asyncio.sleep(max(delay, 1))
        try:
            await asyncio.to_thread(collect, "schedule")
        except Exception:
            log.exception("scheduled collection crashed")
