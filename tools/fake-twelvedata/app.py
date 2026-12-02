"""Finta Twelve Data per i test: stessa forma di risposta di /time_series,
prezzi inventati ma deterministici, e una modalita' per simulare i guasti.

  POST /mode/ok          risponde normalmente
  POST /mode/error500    risponde 500 (la raccolta ritenta e poi fallisce)
  POST /mode/ratelimit   risponde {"code": 429, ...} come quando finiscono i crediti
  POST /mode/slow        aspetta 10 s (scatta il timeout del client)
  GET  /calls            quante chiamate ha ricevuto (per contare i crediti)
"""
import time
from datetime import date, timedelta

from fastapi import FastAPI, Response

app = FastAPI(title="fake-twelvedata")
state = {"mode": "ok", "calls": 0}


def weekdays_back(n: int) -> list[date]:
    days, d = [], date.today()  # come la vera: include anche la giornata in corso
    while len(days) < n:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    return days


@app.post("/mode/{mode}")
def set_mode(mode: str):
    state["mode"] = mode
    return state


@app.get("/calls")
def calls():
    return state


@app.get("/time_series")
def time_series(symbol: str, response: Response, outputsize: int = 30):
    state["calls"] += 1
    mode = state["mode"]
    if mode == "error500":
        response.status_code = 500
        return {"status": "error"}
    if mode == "ratelimit":
        return {"code": 429, "message": "You have run out of API credits for the current minute.", "status": "error"}
    if mode == "slow":
        time.sleep(10)
    if symbol.upper() == "NOPE":
        return {"code": 400, "message": "symbol not found", "status": "error"}
    base = 100 + sum(map(ord, symbol)) % 200
    values = []
    for i, d in enumerate(weekdays_back(outputsize)):
        close = base + (i % 7) - 3
        values.append({"datetime": d.isoformat(), "open": f"{close - 1:.2f}", "high": f"{close + 2:.2f}",
                       "low": f"{close - 2:.2f}", "close": f"{close:.2f}", "volume": str(1_000_000 + i)})
    return {"meta": {"symbol": symbol, "interval": "1day"}, "values": values, "status": "ok"}
