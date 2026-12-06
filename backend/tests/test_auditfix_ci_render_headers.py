"""The Render static site sends the same browser security headers as Vercel.

``render.yaml`` only set ``Cache-Control``, so the hosted frontend had no CSP,
no clickjacking protection and no ``nosniff``; the same headers already exist
for the Vercel and nginx deployments.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]

REQUIRED = (
    "Content-Security-Policy",
    "X-Content-Type-Options",
    "X-Frame-Options",
    "Referrer-Policy",
    "Permissions-Policy",
)


def _render_site_headers() -> dict[str, str]:
    blueprint = yaml.safe_load((ROOT / "render.yaml").read_text(encoding="utf-8"))
    sites = [s for s in blueprint["services"] if s.get("runtime") == "static"]
    assert len(sites) == 1
    return {h["name"]: h["value"] for h in sites[0]["headers"] if h["path"] == "/*"}


def _vercel_headers() -> dict[str, str]:
    config = json.loads((ROOT / "frontend" / "vercel.json").read_text(encoding="utf-8"))
    return {h["key"]: h["value"] for h in config["headers"][0]["headers"]}


def test_render_static_site_sends_every_security_header():
    headers = _render_site_headers()

    assert [name for name in REQUIRED if name not in headers] == []
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert "object-src 'none'" in headers["Content-Security-Policy"]


def test_render_and_vercel_headers_do_not_drift():
    render, vercel = _render_site_headers(), _vercel_headers()

    assert {name: render[name] for name in REQUIRED} == {name: vercel[name] for name in REQUIRED}


def test_render_static_site_keeps_its_cache_rules():
    assert _render_site_headers()["Cache-Control"] == "no-cache"
