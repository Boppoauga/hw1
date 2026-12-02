import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import service
from .db import Base, engine, get_session
from .repository import MarketRepository
from .request_id import request_id_middleware, setup_logging
from .scheduler import daily_loop
from .schemas import AverageClose, CollectionOut, LastClose, PriceOut, WatchIn, WatchOut
from .users_client import UsersUnavailable

SERVICE = "market-data"
setup_logging(SERVICE)
log = logging.getLogger(SERVICE)

SCHEDULER_ENABLED = os.environ.get("SCHEDULER_ENABLED", "true") == "true"
COLLECT_ON_STARTUP = os.environ.get("COLLECT_ON_STARTUP", "true") == "true"


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    task = asyncio.create_task(daily_loop(COLLECT_ON_STARTUP)) if SCHEDULER_ENABLED else None
    log.info("started scheduler=%s", SCHEDULER_ENABLED)
    yield
    if task:
        task.cancel()


app = FastAPI(title=SERVICE, lifespan=lifespan)
app.middleware("http")(request_id_middleware)


def get_repo(session: Session = Depends(get_session)) -> MarketRepository:
    return MarketRepository(session)


# --- watchlist -----------------------------------------------------------
@app.post("/watchlist/{email}", response_model=WatchOut, status_code=201,
          responses={200: {"description": "simbolo gia' seguito"}})
def add_to_watchlist(email: str, data: WatchIn, response: Response,
                     repo: MarketRepository = Depends(get_repo)):
    try:
        item, created, backfill = service.watch(email, data.symbol, repo)
    except UsersUnavailable:
        raise HTTPException(status_code=503, detail="users service unavailable")
    except service.UnknownUser:
        raise HTTPException(status_code=404, detail="unknown user")
    if not created:
        response.status_code = 200
    return WatchOut(user_email=item.user_email, symbol=item.symbol,
                    created_at=item.created_at, backfill=backfill)


@app.get("/watchlist/{email}", response_model=list[str])
def get_watchlist(email: str, repo: MarketRepository = Depends(get_repo)):
    return [w.symbol for w in repo.list_watch(email.strip().lower())]


@app.delete("/watchlist/{email}/{symbol}", status_code=204)
def remove_from_watchlist(email: str, symbol: str, repo: MarketRepository = Depends(get_repo)):
    if not repo.remove_watch(email.strip().lower(), service.normalize_symbol(symbol)):
        raise HTTPException(status_code=404, detail="symbol not in watchlist")


# --- prezzi ----------------------------------------------------------------
@app.get("/prices/{symbol}/last", response_model=LastClose)
def get_last_close(symbol: str, repo: MarketRepository = Depends(get_repo)):
    try:
        return service.last_close(symbol, repo)
    except service.NoPrices:
        raise HTTPException(status_code=404, detail="no prices for symbol")


@app.get("/prices/{symbol}/average", response_model=AverageClose)
def get_average_close(symbol: str, days: int = Query(20, ge=1, le=365),
                      repo: MarketRepository = Depends(get_repo)):
    try:
        return service.average_close(symbol, days, repo)
    except service.NoPrices:
        raise HTTPException(status_code=404, detail="no prices for symbol")


@app.get("/prices/{symbol}", response_model=list[PriceOut])
def get_prices(symbol: str, days: int = Query(30, ge=1, le=365),
               repo: MarketRepository = Depends(get_repo)):
    return repo.last_prices(service.normalize_symbol(symbol), days)


# --- raccolte ----------------------------------------------------------------
@app.post("/collections", status_code=202)
def start_collection(background: BackgroundTasks):
    """Avvia a mano una raccolta (utile nei test); risponde subito, la raccolta va in background."""
    background.add_task(service.collect, "manual")
    return {"detail": "collection started"}


@app.get("/collections", response_model=list[CollectionOut])
def list_collections(limit: int = Query(10, ge=1, le=100), repo: MarketRepository = Depends(get_repo)):
    return repo.recent_runs(limit)


@app.get("/health")
def health():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        log.exception("database unreachable")
        raise HTTPException(status_code=503, detail="database unreachable")
    return {"service": SERVICE, "status": "ok"}
