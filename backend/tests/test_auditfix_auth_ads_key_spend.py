"""Anonymous callers cannot spend the server's NASA ADS key.

The key has a small daily quota that every literature tool shares.  Before
the fix the citation routes, the BibTeX export and the object-detail route
used it for callers with no login, without a per-request bound, so one client
could exhaust it for everyone.

The last section pins what ``TRUSTED_PROXY_MODE=none`` does to per-IP limits
behind a reverse proxy, which is why anonymous limits alone are not enough.
"""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from app.config import settings

ADS_ENTRY = "@ARTICLE{2020ApJ...900....1A,\n  title = {From ADS}\n}"


@pytest.fixture(autouse=True)
def hosted_auth_mode(monkeypatch):
    monkeypatch.delenv("LOCAL_DEV_NO_AUTH", raising=False)


def _bearer(test_user) -> dict[str, str]:
    _user, token = test_user
    return {"Authorization": f"Bearer {token}"}


# ── citation routes ─────────────────────────────────────────────────────────


@pytest.fixture
def ads_calls(monkeypatch):
    """Replace every outbound ADS helper of the citation routes with a recorder."""

    from app.api import citation_graph, citations

    calls: list[str] = []

    def search_ads(object_name):
        calls.append(f"ads:{object_name}")
        return [{"bibcode": "2020ApJ...900....1A", "title": "T", "authors": [], "year": "2020", "doi": None}]

    def search_literature(query, max_results=20):
        calls.append(f"search:{query}")
        return [{"bibcode": "2020ApJ...900....1A", "title": "T"}]

    def get_bibtex(bibcode):
        calls.append(f"bibtex:{bibcode}")
        return ADS_ENTRY

    async def build_graph(bibcodes, depth=1):
        calls.append(f"graph:{len(bibcodes)}")
        return {"nodes": [], "edges": []}

    monkeypatch.setattr(citations, "_search_ads_sync", search_ads)
    monkeypatch.setattr(citations, "_search_literature_ads", search_literature)
    monkeypatch.setattr(citations, "_get_bibtex_sync", get_bibtex)
    monkeypatch.setattr(citation_graph, "build_citation_graph", build_graph)
    return calls


async def _call_citation_routes(app_client, headers: dict[str, str]) -> list[int]:
    responses = [
        await app_client.get(
            "/api/citations/ads", params={"object_name": "M31"}, headers=headers
        ),
        await app_client.get(
            "/api/citations/search", params={"q": "dark energy"}, headers=headers
        ),
        await app_client.get(
            "/api/citations/bibtex",
            params={"bibcode": "2020ApJ...900....1A"},
            headers=headers,
        ),
        await app_client.post(
            "/api/literature/citation-graph",
            json={"bibcodes": ["2020ApJ...900....1A"]},
            headers=headers,
        ),
    ]
    return [response.status_code for response in responses]


async def test_citation_routes_refuse_anonymous_callers(app_client, ads_calls):
    statuses = await _call_citation_routes(app_client, {})

    assert statuses == [401, 401, 401, 401]
    assert ads_calls == []


async def test_citation_routes_work_for_signed_in_callers(
    app_client, test_user, ads_calls
):
    statuses = await _call_citation_routes(app_client, _bearer(test_user))

    assert statuses == [200, 200, 200, 200]
    assert ads_calls == [
        "ads:M31",
        "search:dark energy",
        "bibtex:2020ApJ...900....1A",
        "graph:1",
    ]


async def test_citation_routes_work_in_local_no_auth_mode(
    app_client, ads_calls, monkeypatch
):
    monkeypatch.setenv("ENV", "dev")
    monkeypatch.setenv("LOCAL_DEV_NO_AUTH", "1")

    statuses = await _call_citation_routes(app_client, {"Host": "127.0.0.1:8020"})

    assert statuses == [200, 200, 200, 200]
    assert len(ads_calls) == 4


# ── BibTeX export ───────────────────────────────────────────────────────────


@pytest.fixture
def ads_export_client(monkeypatch):
    """Record requests the BibTeX export would send to the ADS export API."""

    requested: list[str] = []

    class FakeADSClient:
        def __init__(self, *args, **kwargs):
            pass

        async def get(self, url, headers=None):
            assert headers == {"Authorization": "Bearer server-ads-key"}
            requested.append(url)
            return SimpleNamespace(status_code=200, json=lambda: {"export": ADS_ENTRY})

        async def aclose(self):
            pass

    monkeypatch.setenv("ADS_API_KEY", "server-ads-key")
    monkeypatch.setattr(httpx, "AsyncClient", FakeADSClient)
    return requested


def _messages(bibcodes: list[str]) -> dict:
    return {
        "messages": [
            {
                "role": "assistant",
                "content": "",
                "actions": [{"tool_result": [{"bibcode": b} for b in bibcodes]}],
            }
        ]
    }


async def test_anonymous_bibtex_export_spends_no_ads_requests(
    app_client, ads_export_client
):
    response = await app_client.post(
        "/api/export/report/bibtex", json=_messages(["2020ApJ...900....1A"])
    )

    assert response.status_code == 200, response.text
    assert ads_export_client == []
    # The export still works: the offline stub entry is returned.
    assert "@ARTICLE{2020ApJ___900____1A," in response.text
    assert "From ADS" not in response.text


async def test_signed_in_bibtex_export_uses_ads(
    app_client, test_user, ads_export_client
):
    response = await app_client.post(
        "/api/export/report/bibtex",
        json=_messages(["2020ApJ...900....1A", "2021MNRAS.500....2B"]),
        headers=_bearer(test_user),
    )

    assert response.status_code == 200, response.text
    assert len(ads_export_client) == 2
    assert "From ADS" in response.text


async def test_one_bibtex_export_spends_a_bounded_number_of_ads_requests(
    app_client, test_user, ads_export_client
):
    from app.api import export as export_api

    bibcodes = [f"2020ApJ...900.{index:04d}A" for index in range(80)]

    response = await app_client.post(
        "/api/export/report/bibtex",
        json=_messages(bibcodes),
        headers=_bearer(test_user),
    )

    assert response.status_code == 200, response.text
    assert len(ads_export_client) == export_api._MAX_ADS_BIBTEX_LOOKUPS == 50
    # Entries past the bound fall back to the stub instead of being dropped.
    assert response.text.count("@ARTICLE{") == 80


async def test_bibtex_export_keeps_the_identifier_inside_one_path_segment(
    app_client, test_user, ads_export_client
):
    response = await app_client.post(
        "/api/export/report/bibtex",
        json=_messages(["../../search/query?q=star&rows=2000"]),
        headers=_bearer(test_user),
    )

    assert response.status_code == 200, response.text
    assert len(ads_export_client) == 1
    path = ads_export_client[0].removeprefix(
        "https://api.adsabs.harvard.edu/v1/export/bibtex/"
    )
    assert path != ads_export_client[0]
    assert "/" not in path and "?" not in path and "&" not in path


# ── object detail ───────────────────────────────────────────────────────────


@pytest.fixture
def object_detail_backends(monkeypatch):
    from app.api import citations
    from app.api import data as data_api
    from app.connectors import simbad

    ads_calls: list[str] = []

    class FakeSimbad:
        async def get_object_detail(self, name):
            return {"name": name, "ra": 10.68, "dec": 41.27, "object_type": "G"}

        async def get_identifiers(self, name):
            return [{"name": "NGC 224"}]

    def no_connector(_source):
        raise RuntimeError("no survey access in this test")

    def search_ads(object_name):
        ads_calls.append(object_name)
        return [{"bibcode": "2020ApJ...900....1A", "title": "T", "authors": ["A"], "year": "2020"}]

    monkeypatch.setattr(simbad, "SIMBADConnector", FakeSimbad)
    monkeypatch.setattr(data_api, "get_connector", no_connector)
    monkeypatch.setattr(citations, "_search_ads_sync", search_ads)
    return ads_calls


async def test_anonymous_object_detail_spends_no_ads_requests(
    app_client, object_detail_backends
):
    response = await app_client.get("/api/data/object-detail", params={"name": "M31"})

    assert response.status_code == 200, response.text
    assert object_detail_backends == []
    body = response.json()
    assert body["references"] == []
    # Everything that does not use the key is still returned.
    assert body["name"] == "M31"
    assert [item["name"] for item in body["cross_ids"]] == ["NGC 224"]


async def test_signed_in_object_detail_includes_ads_references(
    app_client, test_user, object_detail_backends
):
    response = await app_client.get(
        "/api/data/object-detail", params={"name": "M31"}, headers=_bearer(test_user)
    )

    assert response.status_code == 200, response.text
    assert object_detail_backends == ["M31"]
    assert [ref["bibcode"] for ref in response.json()["references"]] == [
        "2020ApJ...900....1A"
    ]


# ── per-IP limits behind a proxy (S11) ──────────────────────────────────────


def _request(peer: str, forwarded_for: str | None = None):
    from starlette.requests import Request

    headers = []
    if forwarded_for is not None:
        headers.append((b"x-forwarded-for", forwarded_for.encode("ascii")))
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/auth/login",
            "headers": headers,
            "client": (peer, 40000),
            "query_string": b"",
        }
    )


def test_proxy_mode_none_puts_every_anonymous_client_in_one_bucket(monkeypatch):
    """Characterisation of the documented default, not a fix.

    With the default mode the limiter keys anonymous requests by the TCP
    peer.  Behind a reverse proxy that is the proxy, so two different
    visitors share one rate-limit bucket.
    """
    from app.rate_limit import get_rate_limit_key

    proxy = "10.0.0.7"
    monkeypatch.setattr(settings, "trusted_proxy_mode", "none")
    alice = get_rate_limit_key(_request(proxy, "198.51.100.1"))
    bob = get_rate_limit_key(_request(proxy, "203.0.113.50"))
    assert alice == bob == f"ip:{proxy}"

    # An explicit, verified proxy mode separates them again.
    for mode in ("render", "1"):
        monkeypatch.setattr(settings, "trusted_proxy_mode", mode)
        alice = get_rate_limit_key(_request(proxy, "198.51.100.1"))
        bob = get_rate_limit_key(_request(proxy, "203.0.113.50"))
        assert alice == "ip:198.51.100.1"
        assert bob == "ip:203.0.113.50"


def test_proxy_mode_none_ignores_client_supplied_forwarding_headers(monkeypatch):
    from app.rate_limit import get_rate_limit_key

    monkeypatch.setattr(settings, "trusted_proxy_mode", "none")

    # The reason "none" is the default: a direct client cannot pick its bucket.
    assert (
        get_rate_limit_key(_request("198.51.100.1", "1.2.3.4"))
        == get_rate_limit_key(_request("198.51.100.1", "5.6.7.8"))
        == "ip:198.51.100.1"
    )


def test_env_example_states_the_shared_bucket_consequence():
    from pathlib import Path

    text = (Path(__file__).resolve().parents[1] / ".env.example").read_text(
        encoding="utf-8"
    )

    assert "TRUSTED_PROXY_MODE=none" in text
    assert "shares ONE bucket" in text
    assert "forged-header check" in text
