from __future__ import annotations

from types import SimpleNamespace
from decimal import Decimal

from app.services.attachments import attachments_as_text, build_attachments


def _p(name: str) -> SimpleNamespace:
    return SimpleNamespace(name=name, url="https://x.example/p", image_url=None,
                           description="d", price=Decimal("10"), currency="INR")


T = SimpleNamespace(products_enabled=True, location_enabled=True, latitude=12.9, longitude=77.6,
                    name="Shop", address="MG Road")


def test_cards_cap_and_threshold() -> None:
    prods = [(_p(str(i)), 0.9 - i * 0.1) for i in range(6)]
    cards = build_attachments(tenant=T, products=prods, asks_product=True)
    assert len(cards) == 3
    assert not build_attachments(tenant=T, products=[(_p("a"), 0.65)], asks_product=False)
    assert not build_attachments(tenant=T, products=[(_p("a"), 0.5)], asks_product=True)


def test_link_only_without_products_and_not_home() -> None:
    urls = [("https://x.example/", "Home"), ("https://x.example/about", "About")]
    cards = build_attachments(tenant=SimpleNamespace(), cited_urls=urls)
    assert [c.url for c in cards] == ["https://x.example/about"]


def test_location_and_text() -> None:
    cards = build_attachments(tenant=T, asks_location=True)
    assert cards[0].type == "location"
    assert "openstreetmap.org" in attachments_as_text(cards)
    assert not build_attachments(tenant=SimpleNamespace(location_enabled=False, latitude=1, longitude=1), asks_location=True)
