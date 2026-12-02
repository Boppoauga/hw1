"""Livello dati: l'unico codice del servizio che sa che c'e' un database."""
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import User


class UserAlreadyExists(Exception):
    pass


class UserRepository:
    def __init__(self, session: Session):
        self.session = session

    def get(self, email: str) -> User | None:
        return self.session.get(User, email)

    def add(self, email: str) -> User:
        user = User(email=email)
        self.session.add(user)
        try:
            self.session.commit()  # INSERT: la chiave primaria decide tra due richieste concorrenti
        except IntegrityError:
            self.session.rollback()
            raise UserAlreadyExists()
        return user

    def delete(self, email: str) -> bool:
        user = self.session.get(User, email)
        if user is None:
            return False
        self.session.delete(user)
        self.session.commit()
        return True
