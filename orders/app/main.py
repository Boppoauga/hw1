import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException, Response
from sqlalchemy import text

from . import service
from .db import Base, engine
from .request_id import request_id_middleware, setup_logging
from .schemas import OrderIn, OrderOut

SERVICE = "orders"
setup_logging(SERVICE)
log = logging.getLogger(SERVICE)

RECONCILE_INTERVAL = float(os.environ.get("RECONCILE_INTERVAL", "30"))


async def reconcile_loop():
    while True:
        await asyncio.sleep(RECONCILE_INTERVAL)
        try:
            n = await asyncio.to_thread(service.reconcile_pending)
            if n:
                log.info("reconcile: %d pending orders retried", n)
        except Exception:
            log.exception("reconcile failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    task = asyncio.create_task(reconcile_loop())
    log.info("started")
    yield
    task.cancel()


app = FastAPI(title=SERVICE, lifespan=lifespan)
app.middleware("http")(request_id_middleware)


@app.post("/orders", response_model=OrderOut, status_code=201,
          responses={200: {"description": "chiave gia' vista: l'ordine di allora"},
                     202: {"description": "esito non ancora noto: ripetere con la stessa chiave"}})
def place_order(data: OrderIn, response: Response,
                idempotency_key: str | None = Header(default=None, max_length=128)):
    if not idempotency_key:
        raise HTTPException(status_code=400, detail="Idempotency-Key header is required")
    try:
        order, new = service.place(idempotency_key, data)
    except service.KeyReused:
        raise HTTPException(status_code=422, detail="Idempotency-Key already used for a different order")
    if order.status == "PENDING":
        response.status_code = 202
    elif not new:
        response.status_code = 200
    return order


@app.get("/orders/{order_id}", response_model=OrderOut)
def get_order(order_id: str):
    order = service.get(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="order not found")
    return order


@app.get("/orders", response_model=list[OrderOut])
def list_orders(user: str):
    return service.list_for_user(user)


@app.get("/health")
def health():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        log.exception("database unreachable")
        raise HTTPException(status_code=503, detail="database unreachable")
    return {"service": SERVICE, "status": "ok"}
