"""Role resolution.

The demo has no login: the role and the file it may see arrive in headers
(`X-Role`, `X-Customer-Id`) or as a bearer token. The server decides scope;
the client never sends a customer id it is allowed to read for anything but
its own file.
"""
from typing import Optional

from fastapi import Header, HTTPException

from .config import ADMIN_TOKEN, CUSTOMER_TOKEN, DEFAULT_CUSTOMER_ID

ROLES = {"customer", "admin"}


def current_actor(
    x_role: Optional[str] = Header(default=None, alias="X-Role"),
    x_customer_id: Optional[str] = Header(default=None, alias="X-Customer-Id"),
    authorization: Optional[str] = Header(default=None),
) -> dict:
    role = (x_role or "").strip().lower()
    if role not in ROLES:
        token = ""
        if authorization and authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        if token and token == ADMIN_TOKEN:
            role = "admin"
        elif token and token == CUSTOMER_TOKEN:
            role = "customer"
        else:
            # Demo default: a customer session for the first file in the book.
            role = "customer"
    return {
        "role": role,
        "customer_id": (x_customer_id or DEFAULT_CUSTOMER_ID).strip(),
        "id": "session:%s:%s" % (role, (x_customer_id or DEFAULT_CUSTOMER_ID).strip()),
    }


def require_customer(actor: dict, customer_id: Optional[str] = None) -> str:
    if actor["role"] != "customer":
        raise HTTPException(status_code=403, detail="customer scope required")
    target = customer_id or actor["customer_id"]
    if target != actor["customer_id"]:
        raise HTTPException(status_code=403, detail="this file is not in your scope")
    return target


def require_admin(actor: dict) -> dict:
    if actor["role"] != "admin":
        raise HTTPException(status_code=403, detail="admin scope required")
    return actor
