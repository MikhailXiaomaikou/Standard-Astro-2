"""CORS origin configuration.

Reads allowed origins from the CORS_ORIGINS environment variable (comma-separated).
Defaults include only this independent project's local frontend.
Never falls back to wildcard "*" in production — that would allow any origin.
"""

import os


def get_cors_origins() -> list[str]:
    """Return the list of allowed CORS origins."""
    raw = os.getenv("CORS_ORIGINS", "")
    env = os.getenv("ENV", "dev")

    origins = []
    if raw.strip():
        origins = [origin.strip() for origin in raw.split(",") if origin.strip()]

    # Production trusts only explicit origins. A downloaded file:// admin page
    # sends Origin: null; an operator who still needs that legacy workflow must
    # opt in with CORS_ORIGINS=...,null. Automatically allowing every opaque
    # origin would also expose anonymous/shared-key endpoints to sandboxed
    # documents, where CORS is part of the browser abuse boundary.
    if env.strip().lower() in {"prod", "production"}:
        return origins

    # This project must not grant the original application's origins access.
    defaults = [
        "http://localhost:5220",
        "http://127.0.0.1:5220",
    ]
    for d in defaults:
        if d not in origins:
            origins.append(d)

    return origins
