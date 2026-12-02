"""Livello service di orders: il flusso dell'ordine.

  client --POST /orders, Idempotency-Key--> orders
     1. la chiave e' gia' nota?          -> restituisce l'ordine di allora (o lo riprende se in sospeso)
     2. users: l'utente esiste?           -> altrimenti REJECTED USER_NOT_FOUND (portafoglio congelato)
     3. market-data: ultima chiusura      -> altrimenti REJECTED NO_PRICE; il prezzo viene FISSATO sull'ordine
     4. portfolio (gRPC): ApplyOrder      -> EXECUTED o REJECTED con il motivo
  Se una chiamata non risponde l'ordine resta PENDING: lo completa il client ripetendo
  la richiesta con la stessa chiave, oppure il recupero automatico (reconcile_pending).

Nessuna sessione del database resta aperta durante le chiamate remote (lezione 13-extended).
"""
import logging
import uuid
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from . import clients
from .db import SessionLocal
from .models import Order, now_utc
from .schemas import OrderIn

log = logging.getLogger("orders")

REASONS = {
    "REJECTED_INSUFFICIENT_CASH": "INSUFFICIENT_CASH",
    "REJECTED_INSUFFICIENT_QUANTITY": "INSUFFICIENT_QUANTITY",
    "REJECTED_NO_PORTFOLIO": "NO_PORTFOLIO",
}


class KeyReused(Exception):
    """La stessa Idempotency-Key con un ordine diverso: errore del client."""


def _same_request(o: Order, data: OrderIn) -> bool:
    return (o.user_email, o.symbol, o.side, o.quantity) == (
        data.user_email.lower(), data.symbol.upper(), data.side, data.quantity)


def place(key: str, data: OrderIn) -> tuple[Order, bool]:
    """Restituisce (ordine, nuovo). nuovo=False se la chiave era gia' stata vista."""
    order_id = str(uuid.uuid4())
    with SessionLocal() as s:
        s.add(Order(id=order_id, idempotency_key=key, user_email=data.user_email.lower(),
                    symbol=data.symbol.upper(), side=data.side, quantity=data.quantity))
        try:
            s.commit()  # il vincolo UNIQUE sulla chiave decide tra due richieste uguali e concorrenti
            new = True
        except IntegrityError:
            s.rollback()
            new = False
            existing = s.scalar(select(Order).where(Order.idempotency_key == key))
            if not _same_request(existing, data):
                raise KeyReused()
            log.info("repeated request key=%s id=%s status=%s", key, existing.id, existing.status)
            order_id, final = existing.id, existing.status != "PENDING"
    # la sessione e' chiusa (connessione restituita al pool) PRIMA delle chiamate remote
    if new:
        log.info("order received id=%s key=%s", order_id, key)
        return complete(order_id), True
    return (get(order_id) if final else complete(order_id)), False


def get(order_id: str) -> Order | None:
    with SessionLocal() as s:
        return s.get(Order, order_id)


def _finalize(order_id: str, **values) -> Order:
    with SessionLocal() as s:
        # solo se ancora PENDING: due completamenti concorrenti non si sovrascrivono
        s.execute(update(Order).where(Order.id == order_id, Order.status == "PENDING")
                  .values(updated_at=now_utc(), **values))
        s.commit()
        return s.get(Order, order_id)


def complete(order_id: str) -> Order:
    """Porta un ordine PENDING al suo esito finale, se i servizi rispondono.
    Si puo' chiamare piu' volte e in parallelo sullo stesso ordine senza danni."""
    order = get(order_id)
    if order.status != "PENDING":
        return order

    try:
        if order.price_cents is None:
            # Nessuna chiamata a portfolio e' ancora partita: possiamo ancora rifiutare qui.
            if not clients.user_exists(order.user_email):
                return _finalize(order_id, status="REJECTED", reason="USER_NOT_FOUND")
            price = clients.last_close(order.symbol)
            if price is None:
                return _finalize(order_id, status="REJECTED", reason="NO_PRICE")
            with SessionLocal() as s:
                # il prezzo si fissa UNA volta: ogni retry applica lo stesso prezzo
                s.execute(update(Order).where(Order.id == order_id, Order.price_cents.is_(None))
                          .values(price_cents=price[0], price_date=price[1]))
                s.commit()
            order = get(order_id)

        attempts = 0

        def count():
            nonlocal attempts
            attempts += 1

        try:
            resp = clients.apply_order(order.id, order.user_email, order.symbol, order.side, order.quantity,
                                       order.price_cents, order.price_date, on_attempt=count)
        finally:
            with SessionLocal() as s:
                s.execute(update(Order).where(Order.id == order_id)
                          .values(attempts=Order.attempts + attempts))
                s.commit()
    except clients.Unavailable as exc:
        log.warning("order stays PENDING id=%s: %s", order_id, exc)
        return get(order_id)

    outcome = clients.pb.Outcome.Name(resp.outcome)
    values = dict(cash_after_cents=resp.cash_cents, position_after=resp.position)
    if outcome == "APPLIED":
        result = _finalize(order_id, status="EXECUTED", **values)
    else:
        result = _finalize(order_id, status="REJECTED", reason=REASONS.get(outcome, outcome), **values)
    log.info("order completed id=%s status=%s reason=%s duplicate_at_portfolio=%s",
             order_id, result.status, result.reason, resp.duplicate)
    return result


def list_for_user(email: str) -> list[Order]:
    with SessionLocal() as s:
        return list(s.scalars(select(Order).where(Order.user_email == email.lower())
                              .order_by(Order.created_at.desc())))


def reconcile_pending(min_age_seconds: int = 10) -> int:
    """Riprende gli ordini rimasti PENDING (client sparito, portfolio era giu'...)."""
    with SessionLocal() as s:
        ids = list(s.scalars(select(Order.id).where(
            Order.status == "PENDING", Order.updated_at < now_utc() - timedelta(seconds=min_age_seconds))))
    for order_id in ids:
        o = complete(order_id)
        log.info("reconciled id=%s status=%s", order_id, o.status)
    return len(ids)
