"""Agent runtime extracted from backend/app/api/chat.py (2026-07-03 split).

The FastAPI router, endpoint handlers, request/response models, and thin
glue remain in app/api/chat.py, which keeps the public imports and loop
wrapper used by existing callers and tests.  Runtime collaborators are
passed explicitly; these modules must not import app.api.chat.
"""
