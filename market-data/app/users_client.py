"""Client del servizio users: chiede se un utente esiste."""
import logging
import os
import time

import httpx

from .request_id import request_id_var

log = logging.getLogger("market-data")

USERS_URL = os.environ.get("USERS_URL", "http://127.0.0.1:8001")
TIMEOUT = float(os.environ.get("USERS_TIMEOUT", "2"))
ATTEMPTS = int(os.environ.get("USERS_ATTEMPTS", "3"))
PAUSE = float(os.environ.get("USERS_PAUSE", "0.2"))


class UsersUnavailable(Exception):
    pass


def user_exists(email: str) -> bool:
    """GET /users/{email}: idempotente, quindi si puo' ripetere dopo un timeout."""
    headers = {"X-Request-ID": request_id_var.get()}  # lo stesso id nei log di entrambi i servizi
    for attempt in range(1, ATTEMPTS + 1):
        try:
            response = httpx.get(f"{USERS_URL}/users/{email}", headers=headers, timeout=TIMEOUT)
        except httpx.TransportError as exc:
            log.warning("users call failed attempt=%d/%d err=%r", attempt, ATTEMPTS, exc)
            if attempt == ATTEMPTS:
                raise UsersUnavailable()
            time.sleep(PAUSE * attempt)
            continue
        if response.status_code == 404:
            return False
        if response.status_code >= 500:
            if attempt == ATTEMPTS:
                raise UsersUnavailable()
            time.sleep(PAUSE * attempt)
            continue
        response.raise_for_status()
        return True
    raise UsersUnavailable()
