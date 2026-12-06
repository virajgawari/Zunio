"""Product extraction (JSON-LD / og tags / CSV), upsert with embeddings, and search."""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import re
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urljoin

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.models import Product
from app.services.embeddings import embed_texts, validate_embedding_dim
from app.services.ingestion import EmbedFn, ParsedPage

MAX_PRODUCTS_PER_PAGE = 50
MAX_CSV_ROWS = 2000
MAX_PRODUCTS_PER_TENANT = 2000

HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "name": ("name", "title", "product", "product name", "item", "item name"),
    "description": ("description", "desc", "details", "about"),
    "price": ("price", "cost", "amount", "mrp", "rate", "selling price"),
    "currency": ("currency", "curr"),
    "url": ("url", "link", "product url", "product link", "page"),
    "image_url": ("image_url", "image", "image url", "photo", "picture", "img"),
    "sku": ("sku", "code", "id", "item code"),
}


def safe_http_url(value: Any, base: str = "") -> str | None:
    """Only absolute http(s) URLs survive (blocks javascript:, data:, etc.)."""
    if not isinstance(value, str) or not value.strip():
        return None
    v = value.strip()
    if base:
        v = urljoin(base, v)
    return v if re.match(r"^https?://[^\s]+$", v, re.I) else None


def parse_price(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        d = Decimal(str(value))
    else:
        text = re.sub(r"[^\d.,]", "", str(value)).strip(".,")
        if not text:
            return None
        if "," in text and "." in text:
            text = text.replace(",", "")
        elif "," in text:
            tail = text.rsplit(",", 1)[1]
            text = text.replace(",", "") if len(tail) == 3 else text.replace(",", ".")
        try:
            d = Decimal(text)
        except InvalidOperation:
            return None
    if d < 0 or d > Decimal("100000000"):
        return None
    return d.quantize(Decimal("0.01"))


def dedup_key(name: str, url: str | None, sku: str | None) -> str:
    base = (sku or "").strip().lower() or (url or "").strip().lower() or " ".join(name.lower().split())
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:32]


def _first(v: Any) -> Any:
    return v[0] if isinstance(v, list) and v else v


def _image(v: Any) -> Any:
    v = _first(v)
    if isinstance(v, dict):
        return v.get("url") or v.get("contentUrl")
    return v


def _types(node: dict[str, Any]) -> list[str]:
    t = node.get("@type")
    return [x for x in (t if isinstance(t, list) else [t]) if isinstance(x, str)]


def _walk(node: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if isinstance(node, list):
        for n in node:
            out.extend(_walk(n))
    elif isinstance(node, dict):
        out.append(node)
        for key in ("@graph", "hasVariant", "itemListElement", "item", "mainEntity"):
            if key in node:
                out.extend(_walk(node[key]))
    return out


def _offer(node: dict[str, Any]) -> tuple[Decimal | None, str | None]:
    offers = _first(node.get("offers"))
    if not isinstance(offers, dict):
        return None, None
    price = offers.get("price")
    if price is None:
        price = offers.get("lowPrice")
    if price is None:
        specs = _first(offers.get("priceSpecification"))
        price = specs.get("price") if isinstance(specs, dict) else None
    cur = offers.get("priceCurrency")
    return parse_price(price), (cur.upper()[:3] if isinstance(cur, str) and cur else None)


def extract_products(page: ParsedPage, page_url: str) -> list[dict[str, Any]]:
    """Products on one page from JSON-LD, falling back to og/product meta tags."""
    found: dict[str, dict[str, Any]] = {}
    for node in _walk(page.json_ld):
        if not {"Product", "ProductGroup"} & set(_types(node)):
            continue
        name = node.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        price, cur = _offer(node)
        url = safe_http_url(node.get("url"), page_url) or safe_http_url(page_url)
        sku = node.get("sku") if isinstance(node.get("sku"), str) else None
        item = {
            "name": name.strip()[:200],
            "description": (str(node.get("description") or "").strip()[:1000] or None),
            "price": price,
            "currency": cur or "INR",
            "url": url,
            "image_url": safe_http_url(_image(node.get("image")), page_url),
            "sku": sku,
        }
        found.setdefault(dedup_key(item["name"], item["url"], sku), item)
        if len(found) >= MAX_PRODUCTS_PER_PAGE:
            break
    if not found:
        m = page.meta
        og_type = (m.get("og:type") or "").lower()
        amount = m.get("product:price:amount") or m.get("og:price:amount")
        name = m.get("og:title")
        if name and (og_type.startswith("product") or amount):
            item = {
                "name": name.strip()[:200],
                "description": (m.get("og:description") or m.get("description") or "").strip()[:1000] or None,
                "price": parse_price(amount),
                "currency": (m.get("product:price:currency") or m.get("og:price:currency") or "INR").upper()[:3],
                "url": safe_http_url(m.get("og:url"), page_url) or safe_http_url(page_url),
                "image_url": safe_http_url(m.get("og:image"), page_url),
                "sku": None,
            }
            found[dedup_key(item["name"], item["url"], None)] = item
    return list(found.values())


def parse_products_csv(data: bytes | str) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse an owner CSV. Returns (products, row_errors)."""
    text = data.decode("utf-8-sig", errors="replace") if isinstance(data, bytes) else data
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration:
        return [], ["The file is empty."]
    cols: dict[str, int] = {}
    for i, h in enumerate(header):
        norm = " ".join(h.strip().lower().replace("_", " ").split())
        for field, aliases in HEADER_ALIASES.items():
            if field not in cols and norm in {a.replace("_", " ") for a in aliases}:
                cols[field] = i
    if "name" not in cols:
        return [], ["Missing a 'name' column."]
    products: list[dict[str, Any]] = []
    errors: list[str] = []
    for line_no, row in enumerate(reader, start=2):
        if not any(c.strip() for c in row):
            continue
        if len(products) >= MAX_CSV_ROWS:
            errors.append(f"Only the first {MAX_CSV_ROWS} rows were read.")
            break

        def cell(field: str, row: list[str] = row) -> str:
            i = cols.get(field)
            return row[i].strip() if i is not None and i < len(row) else ""

        name = cell("name")
        if not name:
            errors.append(f"Row {line_no}: name is empty.")
            continue
        raw_price = cell("price")
        price = parse_price(raw_price) if raw_price else None
        if raw_price and price is None:
            errors.append(f"Row {line_no}: price '{raw_price}' is not a number.")
            continue
        url = safe_http_url(cell("url"))
        if cell("url") and not url:
            errors.append(f"Row {line_no}: link must start with http:// or https://.")
        sku = cell("sku") or None
        products.append(
            {
                "name": name[:200],
                "description": cell("description")[:1000] or None,
                "price": price,
                "currency": (cell("currency") or "INR").upper()[:3],
                "url": url,
                "image_url": safe_http_url(cell("image_url")),
                "sku": sku,
            }
        )
    return products, errors


def product_text(p: dict[str, Any] | Product) -> str:
    get = (lambda k: p.get(k)) if isinstance(p, dict) else (lambda k: getattr(p, k, None))
    parts = [str(get("name") or "")]
    if get("description"):
        parts.append(str(get("description")))
    if get("price") is not None:
        parts.append(f"Price: {get('currency') or 'INR'} {get('price')}")
    return ". ".join(parts)


async def upsert_products(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    items: list[dict[str, Any]],
    source: str,
    source_url: str | None = None,
    embed_fn: EmbedFn | None = None,
    commit: bool = True,
) -> int:
    """Insert or update products (deduped per tenant). Returns the number written."""
    if not items:
        return 0
    existing = int(
        (
            await db.execute(
                select(func.count()).select_from(Product).where(
                    Product.tenant_id == tenant_id, Product.is_active.is_(True)
                )
            )
        ).scalar_one()
        or 0
    )
    room = max(0, MAX_PRODUCTS_PER_TENANT - existing)
    keyed: dict[str, dict[str, Any]] = {}
    for it in items:
        keyed.setdefault(dedup_key(it["name"], it.get("url"), it.get("sku")), it)
    keys = list(keyed)
    if len(keys) > room:
        # updates of known products are always allowed; new ones only while there is room
        known = set(
            (
                await db.execute(
                    select(Product.dedup_key).where(
                        Product.tenant_id == tenant_id, Product.dedup_key.in_(keys)
                    )
                )
            )
            .scalars()
            .all()
        )
        new_keys = [k for k in keys if k not in known][:room]
        keys = [k for k in keys if k in known] + new_keys
    if not keys:
        return 0
    embedder = embed_fn or (lambda t: embed_texts(t, task_type="RETRIEVAL_DOCUMENT"))
    vectors = await embedder([product_text(keyed[k]) for k in keys])
    dim = get_settings().gemini_embedding_dim
    rows = []
    for k, vec in zip(keys, vectors, strict=True):
        validate_embedding_dim(vec, dim)
        it = keyed[k]
        rows.append(
            {
                "tenant_id": tenant_id,
                "dedup_key": k,
                "name": it["name"],
                "description": it.get("description"),
                "price": it.get("price"),
                "currency": it.get("currency") or "INR",
                "url": it.get("url"),
                "image_url": it.get("image_url"),
                "sku": it.get("sku"),
                "source": source,
                "source_url": source_url,
                "embedding": vec,
                "is_active": True,
            }
        )
    stmt = pg_insert(Product).values(rows)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_products_tenant_dedup",
        set_={
            c: stmt.excluded[c]
            for c in (
                "name", "description", "price", "currency", "url", "image_url",
                "sku", "source", "source_url", "embedding", "is_active",
            )
        },
    )
    await db.execute(stmt)
    if commit:
        await db.commit()
    return len(rows)


async def search_products(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    query_embedding: list[float],
    top_k: int = 5,
) -> list[tuple[Product, float]]:
    validate_embedding_dim(query_embedding, get_settings().gemini_embedding_dim)
    dist = Product.embedding.cosine_distance(query_embedding)
    stmt = (
        select(Product, (1.0 - dist).label("similarity"))
        .where(Product.tenant_id == tenant_id, Product.is_active.is_(True))
        .order_by(dist.asc())
        .limit(top_k)
    )
    result = await db.execute(stmt)
    return [(r[0], float(r[1])) for r in result.all()]


def decode_csv_b64(b64: str, max_bytes: int = 1_000_000) -> bytes:
    raw = base64.b64decode(b64, validate=False)
    if len(raw) > max_bytes:
        raise ValueError("CSV is larger than 1 MB.")
    return raw
