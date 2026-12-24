"""Tests for security headers, rate limiting and upload checks."""

from __future__ import annotations

import io

import pytest
from PIL import Image

import app as app_module
import security


@pytest.fixture()
def client():
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as c:
        yield c
    app_module.app.config["RATE_LIMIT_IN_TESTS"] = False
    app_module._limiter.reset()


def test_security_headers_on_page_and_api(client):
    for path in ("/", "/api/current", "/health"):
        res = client.get(path)
        assert res.headers["X-Content-Type-Options"] == "nosniff"
        assert res.headers["X-Frame-Options"] == "DENY"
        assert "frame-ancestors 'none'" in res.headers["Content-Security-Policy"]
        assert "camera=(self)" in res.headers["Permissions-Policy"]
    assert client.get("/api/current").headers["Cache-Control"] == "no-store"


def test_csp_allows_what_the_page_loads(client):
    html = client.get("/").get_data(as_text=True)
    csp = client.get("/").headers["Content-Security-Policy"]
    assert "<script>" not in html  # no inline scripts, so script-src needs no 'unsafe-inline'
    assert "https://cdn.socket.io" in csp and "https://fonts.googleapis.com" in csp


def test_rate_limiter_window():
    now = [0.0]
    lim = security.RateLimiter(clock=lambda: now[0])
    assert all(lim.hit("b", "ip", 3, 60) is None for _ in range(3))
    wait = lim.hit("b", "ip", 3, 60)
    assert wait is not None and 1 <= wait <= 61
    assert lim.hit("b", "other-ip", 3, 60) is None  # per client
    now[0] = 61.0
    assert lim.hit("b", "ip", 3, 60) is None  # window slid


def test_client_id_prefers_proxy_headers():
    assert security.client_id("10.0.0.1", "1.2.3.4, 10.0.0.1", None) == "1.2.3.4"
    assert security.client_id("10.0.0.1", "1.2.3.4", "5.6.7.8") == "5.6.7.8"
    assert security.client_id("10.0.0.1", None, None) == "10.0.0.1"


def test_rate_limit_returns_429_with_retry_after(client, monkeypatch):
    app_module.app.config["RATE_LIMIT_IN_TESTS"] = True
    app_module._limiter.reset()
    monkeypatch.setitem(security.LIMITS, "cuisine", (2, 60))
    body = {"ingredients": ["paneer"]}
    codes = [client.post("/api/cuisine", json=body).status_code for _ in range(3)]
    assert codes[:2] != [429, 429] and codes[2] == 429
    res = client.post("/api/cuisine", json=body)
    assert res.headers["Retry-After"].isdigit()
    assert "Too many requests" in res.get_json()["error"]
    # Reads are never limited.
    assert client.get("/api/current").status_code == 200


def test_rate_limit_can_be_switched_off(client, monkeypatch):
    app_module.app.config["RATE_LIMIT_IN_TESTS"] = True
    app_module._limiter.reset()
    monkeypatch.setitem(security.LIMITS, "cuisine", (1, 60))
    monkeypatch.setenv("RATE_LIMITS", "off")
    codes = {client.post("/api/cuisine", json={"ingredients": ["x"]}).status_code for _ in range(3)}
    assert 429 not in codes


def _img(fmt: str, size=(20, 20)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (10, 20, 30)).save(buf, format=fmt)
    return buf.getvalue()


def test_prepare_image_accepts_photos():
    for fmt in ("JPEG", "PNG", "WEBP"):
        out = app_module._prepare_image(_img(fmt))
        assert out[:3] == b"\xff\xd8\xff"  # always re-encoded to JPEG


def test_prepare_image_rejects_other_formats():
    with pytest.raises(app_module.ImageInputError, match="JPEG, PNG or WebP"):
        app_module._prepare_image(_img("TIFF"))


def test_prepare_image_rejects_pixel_bombs(monkeypatch):
    monkeypatch.setattr(app_module, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(app_module.ImageInputError, match="too many pixels"):
        app_module._prepare_image(_img("PNG", (20, 20)))
