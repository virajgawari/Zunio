from __future__ import annotations

import pytest

from app.services import safe_fetch
from app.services.safe_fetch import UnsafeUrlError, validate_public_url


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/x",
        "http://127.0.0.1/",
        "http://10.0.0.5/",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://example.com:8080/",
        "http://user:pw@example.com/",
        "javascript:alert(1)",
    ],
)
async def test_rejects_unsafe(url: str) -> None:
    with pytest.raises(UnsafeUrlError):
        await validate_public_url(url)


async def test_hostname_resolving_private_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(safe_fetch, "_resolve", lambda h, p: ["192.168.1.9"])
    with pytest.raises(UnsafeUrlError):
        await validate_public_url("https://evil.example/")


async def test_public_host_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(safe_fetch, "_resolve", lambda h, p: ["93.184.216.34"])
    assert await validate_public_url("https://example.com/a") == "https://example.com/a"
