"""
Clearance REST API.

Run (from project root):
  uvicorn api.main:app --reload --port 8000
Docs:
  http://localhost:8000/docs

"""


import os
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from core.auth import DEMO_USERS, AuthError, User, create_token, verify_token
from core.embeddings import embed_query
from core.rag_graph import ask
from core.vector_store import get_store

DEV_LOGIN = os.getenv("ENABLE_DEV_LOGIN", "false").lower() == "true"

app = FastAPI(title="Clearance API", version="0.1.0",
              description="Permission-aware knowledge assistant")
bearer = HTTPBearer(auto_error=False)


# ---------------------------------------------------------------------------
# Auth dependency: the ONLY place roles come from
# ---------------------------------------------------------------------------
def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> User:
    if creds is None:
        raise HTTPException(401, "Missing bearer token", headers={"WWW-Authenticate": "Bearer"})
    try:
        return verify_token(creds.credentials)
    except AuthError as e:
        raise HTTPException(e.status, str(e), headers={"WWW-Authenticate": "Bearer"})


# ---------------------------------------------------------------------------
# Schemas: extra="forbid" -> sending {"role": "hr"} is rejected with 422
# ---------------------------------------------------------------------------
class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TokenRequest(Strict):
    username: str


class Message(Strict):
    role: Literal["user", "assistant"]
    content: str


class AskRequest(Strict):
    question: str = Field(min_length=1, max_length=2000)
    history: list[Message] = Field(default_factory=list, max_length=20)


class SearchRequest(Strict):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(5, ge=1, le=20)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/auth/users")
def list_demo_users():
    if not DEV_LOGIN:
        raise HTTPException(404, "Not found")
    return [{"username": u, **info} for u, info in DEMO_USERS.items()]


@app.post("/auth/token")
def issue_token(req: TokenRequest):
    """DEV ONLY: issue a token for a demo user. Disabled in production."""
    if not DEV_LOGIN:
        raise HTTPException(404, "Not found")
    try:
        return {"access_token": create_token(req.username), "token_type": "bearer"}
    except AuthError as e:
        raise HTTPException(e.status, str(e))


@app.get("/me")
def me(user: User = Depends(current_user)):
    return user


@app.post("/ask")
def ask_endpoint(req: AskRequest, user: User = Depends(current_user)):
    # sync def -> FastAPI runs it in a worker thread, so slow LLM calls don't block others
    result = ask(req.question, user.roles, [m.model_dump() for m in req.history],
                 user_id=user.sub, entry="api")
    return {"user": user.sub, **result}

@app.post("/search")
def search_endpoint(req: SearchRequest, user: User = Depends(current_user)):
    hits = get_store().search(embed_query(req.query), user.roles, k=req.top_k)
    return {"user": user.sub, "results": hits}