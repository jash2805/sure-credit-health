"""Runtime configuration. Everything has a working default for a local demo."""
import os

_DEFAULT_DB = "postgresql://sure:sure@127.0.0.1:5432/sure"


def _normalise_db_url(raw: str) -> str:
    """psycopg2 only accepts the postgresql:// scheme.

    Render, Heroku and others hand out postgres://... URLs, so rewrite the
    scheme and strip stray quotes before the driver ever sees it.
    """
    url = (raw or "").strip().strip('"').strip("'")
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url or _DEFAULT_DB


DATABASE_URL = _normalise_db_url(os.environ.get("DATABASE_URL", _DEFAULT_DB))

# Demo identities. A real deployment replaces this with the bureau session
# or the auth service; the shape (role + customer id) stays the same.
ADMIN_TOKEN = os.environ.get("SURE_ADMIN_TOKEN", "admin-demo-token")
CUSTOMER_TOKEN = os.environ.get("SURE_CUSTOMER_TOKEN", "customer-demo-token")
DEFAULT_CUSTOMER_ID = os.environ.get("SURE_DEMO_CUSTOMER", "SF-1043")

CORS_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "SURE_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if o.strip()
]
