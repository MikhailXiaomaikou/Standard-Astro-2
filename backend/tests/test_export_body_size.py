"""PART AE — chat-export endpoints exempted from the 1 MB body-size middleware.

Bug reproducer:

  Frontend POST /api/export/report/from-chat with a long-session payload
  (transcript + actions + embedded figure metadata) → middleware
  intercepts at 1 MB and returns 413 Payload Too Large → axios in the
  frontend translates this to a generic "Network error" toast.

The 1 MB cap is appropriate for /api/chat / /api/adql / etc. (those
should never carry MB of input). But the chat-export family
(markdown / notebook / latex / bibtex / paper / research / workspace
bulk uploads / FITS uploads) legitimately accept multi-MB bodies.

Locks the contract: export endpoints accept >= 2 MB bodies, chat
endpoints still 413.

2026-12 security audit: the larger export cap is granted to signed-in callers
only.  An anonymous request to the same paths keeps the 1 MiB default, so an
unauthenticated client cannot make the server buffer a large body; that half
of the contract lives in test_auditfix_auth_body_limits.py.  The tests below
therefore sign in before sending a multi-MB export.
"""

from __future__ import annotations

from fastapi.testclient import TestClient


def _client() -> TestClient:
    import app.main as main_mod
    return TestClient(main_mod.app)


def _signed_in(test_user) -> dict[str, str]:
    _user, token = test_user
    return {"Authorization": f"Bearer {token}"}


async def test_export_chat_markdown_accepts_2mb_body(app_client, test_user) -> None:
    """The user-visible bug: long chat → export 413 → 'network error'."""
    big = "x" * (2 * 1024 * 1024)  # 2 MB single-message transcript
    resp = await app_client.post(
        "/api/export/report/from-chat",
        json={"messages": [{"role": "user", "content": big}], "title": "test"},
        headers=_signed_in(test_user),
    )
    assert resp.status_code == 200, (
        f"export must accept 2 MB body, got {resp.status_code}: {resp.text[:200]}"
    )
    assert resp.headers.get("content-type", "").startswith("text/markdown")


async def test_export_chat_notebook_accepts_2mb_body(app_client, test_user) -> None:
    big = "x" * (2 * 1024 * 1024)
    resp = await app_client.post(
        "/api/export/notebook/from-chat",
        json={"messages": [{"role": "user", "content": big}], "title": "test"},
        headers=_signed_in(test_user),
    )
    assert resp.status_code == 200


def test_chat_message_still_413s_above_1mb() -> None:
    """Sanity: the size gate still works for non-export endpoints —
    we don't want this fix to regress the protection on the chat /
    ADQL / etc. payload paths."""
    client = _client()
    big = "x" * (2 * 1024 * 1024)
    resp = client.post(
        "/api/chat/message",
        json={"messages": [{"role": "user", "content": big}]},
    )
    assert resp.status_code == 413


async def test_export_workflow_python_accepts_large_body(app_client, test_user) -> None:
    """The Python workflow export bundles tool_call results which can be
    several MB on a long session; must not 413 either."""
    big_input = "y" * (1500 * 1024)  # 1.5 MB
    resp = await app_client.post(
        "/api/export/workflow/python",
        json={
            "tool_calls": [
                {"tool": "run_python", "input": {"code": big_input}},
            ],
            "title": "test",
        },
        headers=_signed_in(test_user),
    )
    # Endpoint must reach its handler — could 200 / 422 / etc. but NOT 413
    assert resp.status_code != 413, (
        f"workflow export must not 413 on 1.5 MB, got {resp.status_code}: {resp.text[:200]}"
    )
