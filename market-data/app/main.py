import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from sqlalchemy import text

from .db import Base, engine
from .request_id import request_id_middleware, setup_logging

SERVICE = "market-data"
setup_logging(SERVICE)
log = logging.getLogger(SERVICE)



@asynccontextmanager
async def lifespan(app: FastAPI):
    # all'avvio: crea le tabelle mancanti (i modelli arrivano nei prossimi passi)
    Base.metadata.create_all(engine)
    log.info("started")
    yield


app = FastAPI(title=SERVICE, lifespan=lifespan)
app.middleware("http")(request_id_middleware)


@app.get("/health")
def health():
    # il servizio e' sano solo se raggiunge il suo database
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        log.exception("database unreachable")
        raise HTTPException(status_code=503, detail="database unreachable")
    log.info("health ok")
    return {"service": SERVICE, "status": "ok"}
