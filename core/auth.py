"""
JWT auth shared by every entry point (FastAPI now, MCP server later).
Roles are read ONLY from a verified token: never from a request body or tool argument.
"""
import os
import time
from pathlib import Path

import jwt  # PyJWT
from dotenv import load_dotenv
from pydantic import BaseModel

from core.vector_store import validate_roles

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

JWT_SECRET = os.getenv("JWT_SECRET", "")
JWT_ALG = "HS256"
ISSUER = "clearance-api"
AUDIENCE = "clearance"
TOKEN_TTL_S = 60 * 60  # 1 hour

if len(JWT_SECRET) < 32:
    raise RuntimeError("Set JWT_SECRET (32+ random characters) in .env")

# Demo identities. In production these come from Microsoft Entra ID.
DEMO_USERS = {
    "alice": {"name": "Alice", "roles": ["employee"]},
    "bob":   {"name": "Bob",   "roles": ["employee", "manager"]},
    "carol": {"name": "Carol", "roles": ["employee", "hr"]},
    "dave":  {"name": "Dave",  "roles": ["employee", "engineering"]},
}


class User(BaseModel):
    sub: str
    name: str
    roles: list[str]


class AuthError(Exception):
    def __init__(self, message: str, status: int = 401):
        super().__init__(message)
        self.status = status


def create_token(username: str) -> str:
    user = DEMO_USERS.get(username)
    if user is None:
        raise AuthError("Unknown user", 404)
    now = int(time.time())
    claims = {
        "sub": username, "name": user["name"], "roles": user["roles"],
        "iss": ISSUER, "aud": AUDIENCE, "iat": now, "exp": now + TOKEN_TTL_S,
    }
    return jwt.encode(claims, JWT_SECRET, algorithm=JWT_ALG)


def verify_token(token: str) -> User:
    try:
        claims = jwt.decode(
            token, JWT_SECRET,
            algorithms=[JWT_ALG],              # pinned: blocks "alg: none" tricks
            audience=AUDIENCE, issuer=ISSUER,
            options={"require": ["exp", "iat", "sub", "roles"]},
        )
    except jwt.ExpiredSignatureError:
        raise AuthError("Token expired")
    except jwt.InvalidTokenError:
        raise AuthError("Invalid token")

    try:
        roles = validate_roles(claims["roles"])
    except (ValueError, PermissionError):
        raise AuthError("Token has no valid roles", 403)
    return User(sub=claims["sub"], name=claims.get("name", claims["sub"]), roles=roles)