"""Identificativo di richiesta: letto dall'header X-Request-ID o generato,
messo in ogni riga di log e restituito al client nella risposta."""
import contextvars
import logging
import time
import uuid

from fastapi import Request

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True


def setup_logging(service: str) -> None:
    handler = logging.StreamHandler()
    handler.addFilter(RequestIdFilter())
    handler.setFormatter(logging.Formatter(
        f"%(asctime)s %(levelname)s {service} request_id=%(request_id)s %(message)s"))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    # httpx logga ogni URL chiamato: lo teniamo a WARNING per non scrivere parametri nei log
    logging.getLogger("httpx").setLevel(logging.WARNING)


async def request_id_middleware(request: Request, call_next):
    rid = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    token = request_id_var.set(rid)
    start = time.perf_counter()
    try:
        response = await call_next(request)
        logging.getLogger("access").info("%s %s -> %d in %.0f ms", request.method, request.url.path,
                                         response.status_code, (time.perf_counter() - start) * 1000)
    finally:
        request_id_var.reset(token)
    response.headers["X-Request-ID"] = rid
    return response
