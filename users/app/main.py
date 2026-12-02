import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import service
from .db import Base, engine, get_session
from .repository import UserRepository
from .request_id import request_id_middleware, setup_logging
from .schemas import UserIn, UserOut

SERVICE = "users"
setup_logging(SERVICE)
log = logging.getLogger(SERVICE)


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)  # crea la tabella users se manca
    log.info("started")
    yield


app = FastAPI(title=SERVICE, lifespan=lifespan)
app.middleware("http")(request_id_middleware)


def get_users(session: Session = Depends(get_session)) -> UserRepository:
    return UserRepository(session)


@app.post("/users", response_model=UserOut, status_code=201,
          responses={200: {"description": "utente gia' registrato"}})
def register_user(data: UserIn, response: Response, users: UserRepository = Depends(get_users)):
    user, created = service.register(data.email, users)
    if not created:
        response.status_code = 200  # gia' esistente: stesso stato, risposta che non inganna il client
    return user


@app.get("/users/{email}", response_model=UserOut)
def get_user(email: str, users: UserRepository = Depends(get_users)):
    user = users.get(service.normalize(email))
    if user is None:
        raise HTTPException(status_code=404, detail="user not found")
    return user


@app.delete("/users/{email}", status_code=204)
def delete_user(email: str, users: UserRepository = Depends(get_users)):
    if not service.unregister(email, users):
        raise HTTPException(status_code=404, detail="user not found")


@app.get("/health")
def health():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        log.exception("database unreachable")
        raise HTTPException(status_code=503, detail="database unreachable")
    return {"service": SERVICE, "status": "ok"}
