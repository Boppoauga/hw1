"""Livello service: le regole di users, senza HTTP e senza SQL."""
import logging

from .models import User
from .repository import UserAlreadyExists, UserRepository

log = logging.getLogger("users")


def normalize(email: str) -> str:
    # Ada@Example.org e ada@example.org sono lo stesso utente
    return email.strip().lower()


def register(email: str, users: UserRepository) -> tuple[User, bool]:
    """Registra un utente. Restituisce (utente, creato_ora).

    Idempotente: se l'utente esiste gia' (per esempio il client ripete la
    richiesta dopo un timeout) non e' un errore, si restituisce l'utente esistente.
    """
    email = normalize(email)
    existing = users.get(email)
    if existing is not None:
        log.info("user already registered email=%s", email)
        return existing, False
    try:
        user = users.add(email)
    except UserAlreadyExists:
        # due registrazioni concorrenti: ha vinto l'altra, il risultato e' lo stesso
        log.info("concurrent registration, user already exists email=%s", email)
        return users.get(email), False
    log.info("user registered email=%s", email)
    return user, True


def unregister(email: str, users: UserRepository) -> bool:
    deleted = users.delete(normalize(email))
    log.info("user delete email=%s deleted=%s", email, deleted)
    return deleted
