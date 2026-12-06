"""query_sia must reach the SIA v2 client instead of failing on a missing attribute."""

import pyvo.dal

from app.services import vo_services


class _Record:
    title = "image"
    access_url = "https://images.example.org/a.fits"
    access_format = "image/fits"
    instrument_name = "cam"
    ra = 10.5
    dec = -3.25


class _Service:
    created: list[str] = []

    def __init__(self, url, session=None):
        self.created.append(url)

    def search(self, pos):
        return [_Record()]


def test_query_sia_uses_the_sia2_client(monkeypatch):
    monkeypatch.setattr(vo_services, "_refuse_unsafe_service_url", lambda _url: None)
    monkeypatch.setattr(pyvo.dal, "SIA2Service", _Service)

    result = vo_services.query_sia("https://sia.example.org/sia2", 10.5, -3.25, 0.1)

    assert "error" not in result, result
    assert _Service.created == ["https://sia.example.org/sia2"]
    assert result["total"] == 1
    assert result["records"][0]["access_url"] == "https://images.example.org/a.fits"
