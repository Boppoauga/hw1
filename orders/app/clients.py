"""Le tre chiamate remote di orders. Ogni chiamata ha un timeout e pochi retry con
backoff; si ritenta solo cio' che e' sicuro ripetere:
  - GET a users e market-data: idempotenti per natura
  - ApplyOrder a portfolio: idempotente perche' portfolio filtra i duplicati su order_id
"""
import logging
import os
import time
from decimal import ROUND_HALF_UP, Decimal

import grpc
import httpx

from .gen import portfolio_pb2 as pb
from .gen import portfolio_pb2_grpc as pb_grpc
from .request_id import request_id_var

log = logging.getLogger("orders")

USERS_URL = os.environ.get("USERS_URL", "http://127.0.0.1:8001")
MARKET_DATA_URL = os.environ.get("MARKET_DATA_URL", "http://127.0.0.1:8002")
PORTFOLIO_GRPC = os.environ.get("PORTFOLIO_GRPC", "127.0.0.1:50051")
HTTP_TIMEOUT = float(os.environ.get("HTTP_TIMEOUT", "2"))
GRPC_TIMEOUT = float(os.environ.get("GRPC_TIMEOUT", "2"))
ATTEMPTS = int(os.environ.get("CALL_ATTEMPTS", "3"))
PAUSE = float(os.environ.get("CALL_PAUSE", "0.2"))


class Unavailable(Exception):
    """Il servizio non ha risposto dopo tutti i tentativi."""
    def __init__(self, service: str):
        super().__init__(f"{service} unavailable")
        self.service = service


def _get(service: str, url: str) -> httpx.Response:
    headers = {"X-Request-ID": request_id_var.get()}
    for attempt in range(1, ATTEMPTS + 1):
        try:
            r = httpx.get(url, headers=headers, timeout=HTTP_TIMEOUT)
            if r.status_code < 500:
                return r
            log.warning("%s answered %d attempt=%d/%d", service, r.status_code, attempt, ATTEMPTS)
        except httpx.TransportError as exc:
            log.warning("%s call failed attempt=%d/%d err=%r", service, attempt, ATTEMPTS, exc)
        if attempt < ATTEMPTS:
            time.sleep(PAUSE * attempt)
    raise Unavailable(service)


def user_exists(email: str) -> bool:
    r = _get("users", f"{USERS_URL}/users/{email}")
    if r.status_code == 404:
        return False
    r.raise_for_status()
    return True


def last_close(symbol: str) -> tuple[int, str] | None:
    """(prezzo in centesimi, data) dell'ultima chiusura, o None se non c'e' ancora un prezzo."""
    r = _get("market-data", f"{MARKET_DATA_URL}/prices/{symbol}/last")
    if r.status_code == 404:
        return None
    r.raise_for_status()
    body = r.json()
    cents = int((Decimal(body["close"]) * 100).quantize(Decimal("1"), ROUND_HALF_UP))
    return cents, body["date"]


# un solo canale gRPC per processo: riusa la connessione HTTP/2
_channel = grpc.insecure_channel(PORTFOLIO_GRPC)
_stub = pb_grpc.PortfolioStub(_channel)
RETRYABLE = {grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED}


def apply_order(order_id: str, email: str, symbol: str, side: str, quantity: int,
                price_cents: int, price_date: str, on_attempt=None) -> pb.ApplyOrderResponse:
    """Chiede a portfolio di applicare l'ordine. Su timeout non sappiamo se e' stato
    applicato: ritentiamo con lo STESSO order_id, e portfolio non lo applica due volte."""
    request = pb.ApplyOrderRequest(
        order_id=order_id, user_email=email, symbol=symbol,
        side=pb.BUY if side == "BUY" else pb.SELL,
        quantity=quantity, price_cents=price_cents, price_date=price_date)
    metadata = [("x-request-id", request_id_var.get())]
    for attempt in range(1, ATTEMPTS + 1):
        if on_attempt:
            on_attempt()
        try:
            return _stub.ApplyOrder(request, timeout=GRPC_TIMEOUT, metadata=metadata)
        except grpc.RpcError as exc:
            if exc.code() not in RETRYABLE:
                raise  # per esempio INVALID_ARGUMENT: ripetere non serve
            log.warning("portfolio call failed order_id=%s attempt=%d/%d code=%s",
                        order_id, attempt, ATTEMPTS, exc.code().name)
            if attempt < ATTEMPTS:
                time.sleep(PAUSE * attempt)
    raise Unavailable("portfolio")
