"""Adapter verso la fonte esterna Twelve Data (endpoint time_series).

Piano gratuito (da verificare sul sito): 8 crediti al minuto e 800 al giorno;
una richiesta time_series per un simbolo costa 1 credito.
"""
import logging
import os
import time
from datetime import date

import httpx

from .calendar import expected_last_trading_day

log = logging.getLogger("market-data")

BASE_URL = os.environ.get("TWELVE_DATA_URL", "https://api.twelvedata.com")
API_KEY = os.environ.get("TWELVE_DATA_API_KEY", "")
TIMEOUT = float(os.environ.get("TWELVE_DATA_TIMEOUT", "5"))
ATTEMPTS = int(os.environ.get("TWELVE_DATA_ATTEMPTS", "3"))
PAUSE = float(os.environ.get("TWELVE_DATA_PAUSE", "1"))


class SourceError(Exception):
    """La fonte non ha dato i dati. rate_limited: abbiamo superato i crediti al minuto."""
    def __init__(self, message: str, rate_limited: bool = False):
        super().__init__(message)
        self.rate_limited = rate_limited


def fetch_daily(symbol: str, outputsize: int, on_call=None) -> list[dict]:
    """Le ultime `outputsize` giornate di `symbol`, come righe pronte per la tabella prices.

    La GET e' idempotente (non cambia nulla presso la fonte), quindi la ripetiamo
    in caso di errore di rete o 5xx, con una pausa crescente (backoff).
    Ogni tentativo pero' consuma un credito: per questo i tentativi sono pochi,
    e on_call() viene chiamata a ogni tentativo per contarli.
    """
    params = {"symbol": symbol, "interval": "1day", "outputsize": outputsize,
              "timezone": "America/New_York"}
    # la chiave va nell'header e non nell'URL, cosi' non finisce nei log
    headers = {"Authorization": f"apikey {API_KEY}"}
    for attempt in range(1, ATTEMPTS + 1):
        if on_call:
            on_call()
        try:
            response = httpx.get(f"{BASE_URL}/time_series", params=params, headers=headers, timeout=TIMEOUT)
            if response.status_code >= 500:
                raise httpx.HTTPStatusError("server error", request=response.request, response=response)
            body = response.json()
        except (httpx.TransportError, httpx.HTTPStatusError, ValueError) as exc:
            log.warning("source call failed symbol=%s attempt=%d/%d err=%r", symbol, attempt, ATTEMPTS, exc)
            if attempt == ATTEMPTS:
                raise SourceError(f"source unavailable: {exc!r}")
            time.sleep(PAUSE * attempt)
            continue

        if body.get("status") == "error":
            code = body.get("code")
            message = body.get("message", "")
            # 429: crediti del minuto finiti. Non ritentiamo qui: decide il chiamante.
            raise SourceError(f"source error {code}: {message}", rate_limited=(code == 429))

        # La fonte restituisce anche la giornata in corso, con il prezzo del momento
        # come "close". Teniamo solo le giornate gia' chiuse.
        last_closed = expected_last_trading_day()
        rows, skipped = [], 0
        for v in body.get("values", []):
            day = date.fromisoformat(v["datetime"][:10])
            if day > last_closed:
                skipped += 1
                continue
            rows.append({
                "symbol": symbol,
                "day": day,
                "open": v["open"], "high": v["high"], "low": v["low"], "close": v["close"],
                "volume": int(float(v.get("volume", 0) or 0)),
            })
        log.info("source ok symbol=%s rows=%d skipped_open_days=%d", symbol, len(rows), skipped)
        return rows
    return []
