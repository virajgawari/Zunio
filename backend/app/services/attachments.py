"""Chat cards (products, links, location) built from database rows, never from model text."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote, urlsplit

from app.agents.schemas import ChatAttachment
from app.core.models import Product
from app.services.business_profile import location_point, products_on

PRODUCT_MIN_SIMILARITY = 0.65
PRODUCT_ASKED_SIMILARITY = 0.72
MAX_PRODUCT_CARDS = 3


def osm_link(lat: float, lon: float) -> str:
    return f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=17/{lat:.6f}/{lon:.6f}"


def _is_home(url: str) -> bool:
    return urlsplit(url).path.strip("/") == ""


def build_attachments(
    *,
    tenant: Any,
    products: list[tuple[Product, float]] | None = None,
    cited_urls: list[tuple[str, str]] | None = None,
    asks_product: bool = False,
    asks_location: bool = False,
) -> list[ChatAttachment]:
    """products: (row, similarity) best first. cited_urls: (url, title) of cited website pages."""
    cards: list[ChatAttachment] = []

    if products_on(tenant) and products:
        top = products[0][1]
        if asks_product or top >= PRODUCT_ASKED_SIMILARITY:
            for prod, sim in products:
                if sim < PRODUCT_MIN_SIMILARITY or len(cards) >= MAX_PRODUCT_CARDS:
                    continue
                cards.append(
                    ChatAttachment(
                        type="product",
                        title=prod.name,
                        url=prod.url,
                        image_url=prod.image_url,
                        description=(prod.description or "")[:160] or None,
                        price=float(prod.price) if prod.price is not None else None,
                        currency=prod.currency,
                    )
                )

    if not cards:
        for url, title in cited_urls or []:
            if url and not _is_home(url):
                cards.append(ChatAttachment(type="link", title=title or url, url=url))
                break

    pt = location_point(tenant)
    if asks_location and pt:
        cards.append(
            ChatAttachment(
                type="location",
                title=getattr(tenant, "business_name", "") or "Our location",
                address=getattr(tenant, "address", None),
                latitude=pt[0],
                longitude=pt[1],
                url=osm_link(*pt),
            )
        )
    return cards


def attachments_as_text(attachments: list[ChatAttachment | dict[str, Any]]) -> str:
    """Plain-text version for WhatsApp: names, prices and plain URLs."""
    lines: list[str] = []
    for a in attachments:
        card = a if isinstance(a, ChatAttachment) else ChatAttachment.model_validate(a)
        if card.type == "product":
            price = f" - {card.currency or ''} {card.price:g}".replace("  ", " ") if card.price is not None else ""
            lines.append(f"{card.title}{price}" + (f"\n{card.url}" if card.url else ""))
        elif card.type == "link":
            lines.append(f"{card.title}\n{card.url}" if card.url else card.title)
        elif card.type == "location":
            where = f"{card.address}\n" if card.address else ""
            if card.latitude is not None and card.longitude is not None:
                lines.append(f"{where}{osm_link(card.latitude, card.longitude)}")
            elif where:
                lines.append(where.strip())
        elif card.type == "token":
            num = f"Token #{card.token_number}" if card.token_number is not None else "Token Request (Pending Approval)"
            header = f"{num} - {card.title}" if card.title else num
            info = f"\n{card.appointment_info}" if card.appointment_info else ""
            url = f"\nTrack your token live: {card.url}" if card.url else ""
            lines.append(f"{header}{info}{url}")
    return "\n\n".join(lines)


def directions_link(lat: float, lon: float) -> str:
    return f"https://www.openstreetmap.org/directions?to={quote(f'{lat:.6f},{lon:.6f}')}"


def parse_attachments(raw: Any) -> list[ChatAttachment]:
    """Stored JSON -> cards; invalid entries are skipped, javascript: style URLs dropped."""
    out: list[ChatAttachment] = []
    for item in raw or []:
        try:
            card = ChatAttachment.model_validate(item)
        except Exception:
            continue
        for field in ("url", "image_url"):
            val = getattr(card, field)
            if val and not val.lower().startswith(("http://", "https://")):
                card = card.model_copy(update={field: None})
        out.append(card)
    return out
