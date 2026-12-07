"""Website crawler: a queue worker that keeps the business knowledge base fresh.

Never runs on the reply path. `start_crawl` queues the root page; discovery (robots.txt and
sitemap) and page processing happen in `run_crawl_for_job` (background task) or
`run_crawl_batch` (cron). Pages are claimed with FOR UPDATE SKIP LOCKED so both can run safely
at the same time.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.db import get_session_factory
from app.core.models import CrawlJob, CrawlPage, KnowledgeChunk, Product, Tenant
from app.core.state_machine import BillingInactiveError, assert_billing_active
from app.services.answer_cache import invalidate_tenant
from app.services.billing import crawl_page_limit_for
from app.services.business_profile import products_on
from app.services.ingestion import (
    IngestDoc,
    deactivate_url_chunks,
    ingest_documents,
    normalize_url,
    parse_page,
)
from app.services.product_extract import extract_products, upsert_products
from app.services.safe_fetch import fetch_page, validate_public_url

logger = logging.getLogger(__name__)

MAX_DEPTH = 3
_SEEN_PRODUCTS: dict[uuid.UUID, set[str]] = {}
_SEEN_PAGES: dict[uuid.UUID, set[str]] = {}
BATCH_SIZE = 5
STALE_CLAIM = timedelta(minutes=5)
REQUEST_DELAY = 1.0
MIN_TEXT_CHARS = 40
SITEMAP_URL_CAP = 2000

JUNK_SEGMENTS = {
    "login", "signin", "sign-in", "signup", "sign-up", "register", "account", "my-account",
    "cart", "basket", "checkout", "wp-admin", "wp-login.php", "wp-json", "cdn-cgi", "assets",
    "static", "tag", "tags", "feed", "search", "privacy", "privacy-policy", "terms", "cookie",
    "cookies", "wishlist", "logout", "admin", "xmlrpc.php", "author", "comments",
}
JUNK_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico", ".css", ".js", ".json", ".pdf",
    ".zip", ".mp4", ".mp3", ".avi", ".mov", ".woff", ".woff2", ".ttf", ".xml", ".rss", ".doc",
    ".docx", ".xls", ".xlsx", ".csv",
}
PRIORITY_KEYWORDS = (
    "product", "shop", "store", "service", "pricing", "price", "menu", "about", "contact",
    "collection", "catalog", "rates", "book", "faq",
)


def _host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def same_domain(a: str, b: str) -> bool:
    ha, hb = _host(a), _host(b)
    return bool(ha) and ha == hb


def is_junk_url(url: str) -> bool:
    parts = urlsplit(url)
    path = parts.path.lower()
    if any(path.endswith(ext) for ext in JUNK_EXTENSIONS):
        return True
    segments = [s for s in path.split("/") if s]
    return any(s in JUNK_SEGMENTS for s in segments)


def score_url(url: str) -> int:
    """Higher = crawl sooner: product/service/contact pages first, shallow paths before deep."""
    path = urlsplit(url).path.lower()
    depth = len([s for s in path.split("/") if s])
    score = 20 - min(depth, 10) * 2
    if any(k in path for k in PRIORITY_KEYWORDS):
        score += 15
    if urlsplit(url).query:
        score -= 5
    return score


_PRODUCT_SEGMENTS = {"products", "product", "p", "item", "items", "dp"}
_LISTING_SEGMENTS = {
    "collections", "collection", "categories", "category", "catalog", "catalogue", "shop",
    "store", "new-arrivals", "best-sellers", "bestsellers", "all",
}
_NOISE_SEGMENTS = {"blog", "blogs", "news", "journal", "articles", "article", "press", "posts"}
# Highest-value business facts first: this order decides which info pages get the budget.
_INFO_KEYWORDS = (
    "contact", "about", "faq", "shipping", "delivery", "return", "refund", "menu", "pricing",
    "price", "service", "hours", "location", "visit", "book", "policy",
)
MAX_INFO_PAGES = 4
PRODUCTS_AVAILABLE_CAP = 5000
PAGES_AVAILABLE_CAP = 5000


def classify_url(url: str) -> str:
    """'product' | 'info' | 'listing' | 'other': decides how the page budget is spent."""
    segments = [s for s in urlsplit(url).path.lower().split("/") if s]
    if not segments:
        return "other"
    if any(s in _NOISE_SEGMENTS for s in segments[:-1]) or segments[0] in _NOISE_SEGMENTS:
        return "other"
    for i, seg in enumerate(segments[:-1]):
        if seg in _PRODUCT_SEGMENTS:
            return "product"
        if seg in ("shop", "store") and i == 0 and segments[-1] not in _LISTING_SEGMENTS:
            return "product" if len(segments) == 2 else "listing"
    if any(k in seg for seg in segments for k in _INFO_KEYWORDS):
        return "info"
    if segments[-1] in _LISTING_SEGMENTS or segments[0] in _LISTING_SEGMENTS:
        return "listing"
    return "other"


def _info_rank(url: str) -> int:
    path = urlsplit(url).path.lower()
    for i, k in enumerate(_INFO_KEYWORDS):
        if k in path:
            return i
    return len(_INFO_KEYWORDS)


def info_budget(limit: int) -> int:
    return min(MAX_INFO_PAGES, max(1, limit // 3))


def plan_budget(
    found: list[str], room: int, limit: int, *, queued_info: int = 0
) -> tuple[list[str], int]:
    """Choose which discovered URLs to queue. `found` is in sitemap order.

    Returns (urls_to_queue, products_available). Info pages first (capped), then products in
    sitemap order, then listings only when the site shows no product URLs, then anything else.
    """
    classes = {u: classify_url(u) for u in found}
    products = [u for u in found if classes[u] == "product"]
    info = sorted((u for u in found if classes[u] == "info"), key=lambda u: (_info_rank(u), -score_url(u)))
    listings = [u for u in found if classes[u] == "listing"]
    other = sorted((u for u in found if classes[u] == "other"), key=lambda u: -score_url(u))

    chosen: list[str] = []
    take_info = max(0, min(info_budget(limit) - queued_info, room))
    chosen += info[:take_info]
    chosen += products[: max(0, room - len(chosen))]
    if not products:
        chosen += listings[: max(0, room - len(chosen))]
    chosen += [u for u in info[take_info:] + other if u not in chosen][: max(0, room - len(chosen))]
    return chosen[:room], min(len(products), PRODUCTS_AVAILABLE_CAP)


def rank_links(urls: dict[str, tuple[int, int]], *, products_scarce: bool) -> list[tuple[str, int, int]]:
    """Order followed links: info, then products, then listings (only while products are scarce)."""
    order = {"info": 0, "product": 1, "listing": 2, "other": 3}
    rows = []
    for u, (depth, score) in urls.items():
        cls = classify_url(u)
        if cls == "listing" and not products_scarce:
            continue
        rows.append((order[cls], _info_rank(u) if cls == "info" else 0, -score, depth, u))
    rows.sort()
    return [(u, d, -ns) for _, _, ns, d, u in rows]


def candidate_ok(url: str, root: str) -> bool:
    return (
        url.startswith(("http://", "https://"))
        and same_domain(url, root)
        and not is_junk_url(url)
    )


_LOC_RE = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*(.*?)\s*(?:\]\]>)?\s*</loc>", re.I | re.S)


def parse_sitemap(xml: str) -> tuple[list[str], list[str]]:
    """Return (page_urls, child_sitemap_urls). Regex only: never hand untrusted XML to a parser."""
    locs = [m.strip() for m in _LOC_RE.findall(xml or "")]
    if re.search(r"<sitemapindex", xml or "", re.I):
        return [], locs
    return locs, []


def parse_robots(text: str) -> tuple[RobotFileParser, list[str]]:
    rp = RobotFileParser()
    rp.parse((text or "").splitlines())
    sitemaps = [
        line.split(":", 1)[1].strip()
        for line in (text or "").splitlines()
        if line.lower().startswith("sitemap:") and line.split(":", 1)[1].strip()
    ]
    return rp, sitemaps


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _agent() -> str:
    return get_settings().crawler_user_agent


@dataclass
class _Ctx:
    """Per-run state: one HTTP client, robots cache, politeness clock."""

    client: httpx.AsyncClient
    robots: dict[str, RobotFileParser | None] = field(default_factory=dict)
    last_fetch: float = 0.0

    async def wait_turn(self) -> None:
        gap = REQUEST_DELAY - (time.monotonic() - self.last_fetch)
        if gap > 0:
            await asyncio.sleep(gap)
        self.last_fetch = time.monotonic()


async def _robots_for(ctx: _Ctx, url: str) -> RobotFileParser | None:
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    if origin not in ctx.robots:
        rp: RobotFileParser | None = None
        try:
            await ctx.wait_turn()
            _, _, text = await fetch_page(origin + "/robots.txt", client=ctx.client)
            rp, _ = parse_robots(text)
        except Exception:  # noqa: BLE001 - missing/unreadable robots.txt means allowed
            rp = None
        ctx.robots[origin] = rp
    return ctx.robots[origin]


async def _allowed(ctx: _Ctx, url: str) -> bool:
    rp = await _robots_for(ctx, url)
    return True if rp is None else rp.can_fetch(_agent(), url)


# ---------------------------------------------------------------- queue helpers


async def _insert_pages(
    db: AsyncSession,
    *,
    tenant_id: uuid.UUID,
    job_id: uuid.UUID,
    items: list[tuple[str, int, int]],
) -> int:
    """Insert (url, depth, priority) rows as queued; existing URLs are left untouched."""
    if not items:
        return 0
    stmt = pg_insert(CrawlPage).values(
        [
            {
                "tenant_id": tenant_id,
                "job_id": job_id,
                "url": url,
                "depth": depth,
                "priority": prio,
                "status": "queued",
            }
            for url, depth, prio in items
        ]
    )
    stmt = stmt.on_conflict_do_nothing(constraint="uq_crawl_pages_tenant_url")
    result = await db.execute(stmt)
    return int(result.rowcount or 0)


async def _room(db: AsyncSession, job: CrawlJob) -> int:
    used = int(
        (
            await db.execute(
                select(func.count())
                .select_from(CrawlPage)
                .where(CrawlPage.job_id == job.id, CrawlPage.status != "excluded")
            )
        ).scalar_one()
        or 0
    )
    return max(0, job.page_limit - used)


async def start_crawl(db: AsyncSession, tenant: Tenant, root_url: str) -> CrawlJob:
    """Cancel any running job, clear previous crawl data, and queue the root page. Commits."""
    root = normalize_url(root_url)
    await db.execute(
        update(CrawlJob)
        .where(CrawlJob.tenant_id == tenant.id, CrawlJob.status == "running")
        .values(status="cancelled", finished_at=_utcnow())
    )
    # Remove previously scanned pages and website-crawled data; manual rate cards/uploads/products stay.
    await db.execute(delete(CrawlPage).where(CrawlPage.tenant_id == tenant.id))
    await db.execute(
        delete(KnowledgeChunk).where(
            KnowledgeChunk.tenant_id == tenant.id,
            KnowledgeChunk.source_type == "url",
        )
    )
    await db.execute(
        delete(Product).where(
            Product.tenant_id == tenant.id,
            Product.source == "crawl",
        )
    )

    limit = crawl_page_limit_for(tenant)
    job = CrawlJob(
        tenant_id=tenant.id,
        root_url=root,
        status="running",
        page_limit=limit,
        pages_found=1,
        pages_available=1,
    )
    db.add(job)
    await db.flush()

    db.add(
        CrawlPage(
            tenant_id=tenant.id,
            job_id=job.id,
            url=root,
            depth=0,
            priority=1000,
            status="queued",
        )
    )
    await db.commit()
    await db.refresh(job)
    invalidate_tenant(tenant.id)
    return job


async def claim_pages(db: AsyncSession, job_id: uuid.UUID, n: int = BATCH_SIZE) -> list[CrawlPage]:
    """Atomically take up to n queued pages (or pages stuck in 'fetching'). Commits."""
    now = _utcnow()
    ids = (
        select(CrawlPage.id)
        .where(
            CrawlPage.job_id == job_id,
            or_(
                CrawlPage.status == "queued",
                and_(CrawlPage.status == "fetching", CrawlPage.claimed_at < now - STALE_CLAIM),
            ),
        )
        .order_by(CrawlPage.priority.desc(), CrawlPage.depth.asc(), CrawlPage.created_at.asc())
        .limit(n)
        .with_for_update(skip_locked=True)
    )
    result = await db.execute(
        update(CrawlPage)
        .where(CrawlPage.id.in_(ids))
        .values(status="fetching", claimed_at=now)
        .returning(CrawlPage)
        .execution_options(synchronize_session=False)
    )
    pages = list(result.scalars().all())
    await db.commit()
    pages.sort(key=lambda p: (-p.priority, p.depth))
    return pages


# ---------------------------------------------------------------- discovery


async def discover(db: AsyncSession, job: CrawlJob, ctx: _Ctx) -> int:
    """Read robots.txt and the sitemap(s); queue the best pages up to the plan's cap."""
    root = job.root_url
    origin = f"{urlsplit(root).scheme}://{urlsplit(root).netloc}"
    sitemaps: list[str] = []
    try:
        await ctx.wait_turn()
        _, _, robots_text = await fetch_page(origin + "/robots.txt", client=ctx.client)
        rp, sitemaps = parse_robots(robots_text)
        ctx.robots[origin] = rp
    except Exception:  # noqa: BLE001
        ctx.robots.setdefault(origin, None)
    if not sitemaps:
        sitemaps = [origin + "/sitemap.xml"]

    found: dict[str, int] = {}  # insertion order = sitemap order
    queue = [(s, 0) for s in sitemaps[:3]]
    fetched = 0
    while queue and fetched < 6 and len(found) < SITEMAP_URL_CAP:
        sm_url, level = queue.pop(0)
        if not same_domain(sm_url, root):
            continue
        fetched += 1
        try:
            await ctx.wait_turn()
            _, _, xml = await fetch_page(sm_url, client=ctx.client)
        except Exception:  # noqa: BLE001
            continue
        pages, children = parse_sitemap(xml)
        if level == 0:
            queue.extend((c, 1) for c in children[:5])
        for u in pages:
            n = normalize_url(u)
            if candidate_ok(n, root) and n != root:
                found.setdefault(n, 0)

    queued = list(
        (await db.execute(select(CrawlPage.url).where(CrawlPage.job_id == job.id))).scalars().all()
    )
    queued_set = set(queued)
    fresh = [u for u in found if u not in queued_set]
    room = await _room(db, job)
    queued_info = sum(1 for u in queued if classify_url(u) == "info")
    top, available = plan_budget(fresh, room, job.page_limit, queued_info=queued_info)
    # Prefer ranking info pages above products in the claim order too.
    prio = {"info": 60, "product": 40, "listing": 30, "other": 10}
    await _insert_pages(
        db,
        tenant_id=job.tenant_id,
        job_id=job.id,
        items=[(u, 1, prio[classify_url(u)] + score_url(u) // 4) for u in top],
    )
    already = sum(1 for u in queued if classify_url(u) == "product")
    seen_pages = _SEEN_PAGES.setdefault(job.id, set())
    if len(_SEEN_PAGES) > 50:
        _SEEN_PAGES.pop(next(iter(_SEEN_PAGES)))
    for u in queued_set:
        if len(seen_pages) < PAGES_AVAILABLE_CAP:
            seen_pages.add(u)
    for u in found:
        if len(seen_pages) >= PAGES_AVAILABLE_CAP:
            break
        seen_pages.add(u)
    job.pages_available = min(PAGES_AVAILABLE_CAP, max(job.pages_available, len(seen_pages)))
    job.products_available = min(PRODUCTS_AVAILABLE_CAP, available + already)
    job.products_planned = already + sum(1 for u in top if classify_url(u) == "product")
    job.sitemap_checked = True
    await db.commit()
    return len(top)


# ---------------------------------------------------------------- processing


@dataclass
class _PageResult:
    page_id: uuid.UUID
    url: str
    status: str
    title: str | None = None
    content_hash: str | None = None
    text: str = ""
    changed: bool = False
    products: list[dict[str, Any]] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    depth: int = 0
    error: str | None = None


async def _fetch_one(ctx: _Ctx, page: CrawlPage, want_products: bool) -> _PageResult:
    res = _PageResult(page_id=page.id, url=page.url, status="done", depth=page.depth)
    prev_hash = page.content_hash
    try:
        if not await _allowed(ctx, page.url):
            res.status, res.error = "skipped", "Blocked by robots.txt"
            return res
        await ctx.wait_turn()
        final_url, _ctype, html = await fetch_page(page.url, client=ctx.client)
        parsed = parse_page(html, final_url)
        res.title = parsed.title[:300] or None
        res.text = parsed.text
        res.content_hash = hashlib.sha256(parsed.text.encode("utf-8")).hexdigest()
        res.links = parsed.links
        res.changed = res.content_hash != prev_hash
        if want_products and res.changed:
            res.products = extract_products(parsed, page.url)
    except Exception as exc:  # noqa: BLE001
        res.status, res.error = "failed", str(exc)[:300] or exc.__class__.__name__
    return res


async def _apply_results(
    db: AsyncSession, job: CrawlJob, results: list[_PageResult], want_products: bool
) -> None:
    """Write one batch in a single transaction (one embedding pass for all changed pages)."""
    docs: list[IngestDoc] = []
    now = _utcnow()
    for r in results:
        if r.status != "done" or not r.changed:
            continue
        await deactivate_url_chunks(db, job.tenant_id, r.url)
        if len(r.text) >= MIN_TEXT_CHARS:
            docs.append(
                IngestDoc(
                    r.text,
                    "url",
                    r.title or r.url,
                    {"url": r.url, "title": r.title or "", "crawl": True},
                )
            )
    chunks = await ingest_documents(db, tenant_id=job.tenant_id, docs=docs, commit=False)
    per_url: dict[str, int] = {}
    for c in chunks:
        u = (c.metadata_ or {}).get("url", "")
        per_url[u] = per_url.get(u, 0) + 1

    for r in results:
        values: dict[str, Any] = {
            "status": r.status,
            "title": r.title,
            "error": r.error,
            "fetched_at": now,
            "claimed_at": None,
        }
        if r.status == "done":
            values["content_hash"] = r.content_hash
            if r.changed:
                values["chunks_count"] = per_url.get(r.url, 0)
                if want_products:
                    values["products_count"] = len(r.products)
        if r.products:
            await upsert_products(
                db,
                tenant_id=job.tenant_id,
                items=r.products,
                source="crawl",
                source_url=r.url,
                commit=False,
            )
        await db.execute(
            update(CrawlPage).where(CrawlPage.id == r.page_id).values(**values)
        )

    # follow links breadth-first within depth and page cap
    room = await _room(db, job)
    new_items: dict[str, tuple[int, int]] = {}
    for r in results:
        if r.status != "done" or r.depth >= MAX_DEPTH:
            continue
        for link in r.links:
            n = normalize_url(link)
            if n in new_items or not candidate_ok(n, job.root_url):
                continue
            new_items[n] = (r.depth + 1, score_url(n))
    # Count every product link seen (read or not) so the owner can be told what the plan left out.
    seen = _SEEN_PRODUCTS.setdefault(job.id, set())
    if len(_SEEN_PRODUCTS) > 50:
        _SEEN_PRODUCTS.pop(next(iter(_SEEN_PRODUCTS)))
    seen_pages = _SEEN_PAGES.setdefault(job.id, set())
    if len(_SEEN_PAGES) > 50:
        _SEEN_PAGES.pop(next(iter(_SEEN_PAGES)))
    job_urls = list(
        (await db.execute(select(CrawlPage.url).where(CrawlPage.job_id == job.id))).scalars()
    )
    for u in job_urls:
        if len(seen_pages) < PAGES_AVAILABLE_CAP:
            seen_pages.add(u)
    for u in new_items:
        if len(seen_pages) < PAGES_AVAILABLE_CAP:
            seen_pages.add(u)
        if classify_url(u) == "product" and len(seen) < PRODUCTS_AVAILABLE_CAP:
            seen.add(u)
    product_pages = sum(1 for u in job_urls if classify_url(u) == "product")
    seen_total = len(seen)
    job.pages_available = min(
        PAGES_AVAILABLE_CAP, max(job.pages_available, len(seen_pages), len(job_urls))
    )
    job.products_available = min(
        PRODUCTS_AVAILABLE_CAP, max(job.products_available, seen_total, product_pages)
    )
    ranked = rank_links(new_items, products_scarce=job.products_available < job.page_limit)
    if room > 0 and ranked:
        existing = set(
            (
                await db.execute(
                    select(CrawlPage.url).where(
                        CrawlPage.tenant_id == job.tenant_id,
                        CrawlPage.url.in_([u for u, _, _ in ranked]),
                    )
                )
            )
            .scalars()
            .all()
        )
        fresh = [(u, d, s) for u, d, s in ranked if u not in existing][:room]
        prio = {"info": 60, "product": 40, "listing": 30, "other": 10}
        await _insert_pages(
            db,
            tenant_id=job.tenant_id,
            job_id=job.id,
            items=[(u, d, prio[classify_url(u)] + s // 4) for u, d, s in fresh],
        )
    job.products_planned = max(
        job.products_planned,
        sum(
            1
            for u in (
                await db.execute(select(CrawlPage.url).where(CrawlPage.job_id == job.id))
            ).scalars()
            if classify_url(u) == "product"
        ),
    )
    await _refresh_counts(db, job)
    await db.commit()


async def _refresh_counts(db: AsyncSession, job: CrawlJob) -> None:
    rows = (
        await db.execute(
            select(CrawlPage.status, func.count())
            .where(CrawlPage.job_id == job.id)
            .group_by(CrawlPage.status)
        )
    ).all()
    counts = {s: int(c) for s, c in rows}
    job.pages_found = sum(c for s, c in counts.items() if s != "excluded")
    job.pages_available = max(job.pages_available, job.pages_found)
    job.pages_done = counts.get("done", 0) + counts.get("skipped", 0)
    job.pages_failed = counts.get("failed", 0)


async def process_page_batch(
    db: AsyncSession, job: CrawlJob, tenant: Tenant, ctx: _Ctx, pages: list[CrawlPage]
) -> None:
    want_products = products_on(tenant)
    results = [await _fetch_one(ctx, p, want_products) for p in pages]
    try:
        await _apply_results(db, job, results, want_products)
        return
    except Exception as exc:  # noqa: BLE001
        logger.warning("crawl batch failed (%r); retrying page by page", exc, exc_info=True)
        await db.rollback()
    for r in results:
        try:
            # rollback expires ORM attributes; reload so they are not lazy-loaded outside async IO
            await db.refresh(job)
            await _apply_results(db, job, [r], want_products)
        except Exception as exc:  # noqa: BLE001
            logger.warning("crawl page %s failed: %r", r.url, exc, exc_info=True)
            await db.rollback()
            await db.execute(
                update(CrawlPage)
                .where(CrawlPage.id == r.page_id)
                .values(status="failed", error=str(exc)[:300], claimed_at=None)
            )
            await db.commit()


async def _finalize_if_idle(db: AsyncSession, job: CrawlJob) -> bool:
    """Close the job when no page is waiting. Returns True when finished."""
    pending = int(
        (
            await db.execute(
                select(func.count())
                .select_from(CrawlPage)
                .where(CrawlPage.job_id == job.id, CrawlPage.status.in_(("queued", "fetching")))
            )
        ).scalar_one()
        or 0
    )
    if pending:
        return False
    await _refresh_counts(db, job)
    if job.pages_done == 0 and job.pages_failed > 0:
        job.status = "failed"
        err = (
            await db.execute(
                select(CrawlPage.error).where(CrawlPage.job_id == job.id, CrawlPage.status == "failed").limit(1)
            )
        ).scalar_one_or_none()
        job.error = (err or "Could not read the website.")[:300]
    else:
        job.status = "done"
    job.finished_at = _utcnow()
    await db.commit()
    return True


async def _work_job(
    db: AsyncSession, job_id: uuid.UUID, ctx: _Ctx, deadline: float
) -> bool:
    """Process one job until finished or out of time. Returns True when the job ended."""
    while time.monotonic() < deadline:
        job = await db.get(CrawlJob, job_id, populate_existing=True)
        if job is None or job.status != "running":
            return True
        tenant = await db.get(Tenant, job.tenant_id)
        if tenant is None:
            job.status, job.error, job.finished_at = "failed", "Tenant missing.", _utcnow()
            await db.commit()
            return True
        if tenant.is_suspended:
            job.status, job.error, job.finished_at = "failed", "Tenant suspended.", _utcnow()
            await db.commit()
            return True
        try:
            assert_billing_active(tenant)
        except BillingInactiveError as exc:
            job.status, job.error, job.finished_at = "failed", str(exc), _utcnow()
            await db.commit()
            return True
        if not job.sitemap_checked:
            try:
                await discover(db, job, ctx)
            except Exception as exc:  # noqa: BLE001
                logger.warning("crawl discovery failed: %s", exc)
                await db.rollback()
                job = await db.get(CrawlJob, job_id, populate_existing=True)
                if job is not None:
                    job.sitemap_checked = True
                    await db.commit()
            continue
        pages = await claim_pages(db, job_id, BATCH_SIZE)
        if not pages:
            return await _finalize_if_idle(db, job)
        await process_page_batch(db, job, tenant, ctx, pages)
    return False


def _new_ctx() -> _Ctx:
    return _Ctx(client=httpx.AsyncClient(timeout=10.0, follow_redirects=False))


_CRAWL_SEMAPHORE = asyncio.Semaphore(4)


async def run_crawl_for_job(
    job_id: uuid.UUID,
    *,
    session_factory: Callable[[], Any] | None = None,
    budget: float = 240.0,
) -> None:
    """Background task started by the API: own session, own time budget."""
    factory = session_factory or get_session_factory()
    async with _CRAWL_SEMAPHORE:
        ctx = _new_ctx()
        try:
            async with factory() as db:
                await _work_job(db, job_id, ctx, time.monotonic() + budget)
        except Exception:  # noqa: BLE001
            logger.exception("crawl job %s crashed", job_id)
        finally:
            await ctx.client.aclose()


async def run_crawl_batch(
    *,
    session_factory: Callable[[], Any] | None = None,
    budget: float = 45.0,
    max_jobs: int = 5,
) -> dict[str, int]:
    """Cron entry: advance running jobs (resumes work lost to restarts/cold starts)."""
    factory = session_factory or get_session_factory()
    deadline = time.monotonic() + budget
    ctx = _new_ctx()
    finished = 0
    worked = 0
    try:
        async with factory() as db:
            job_ids = list(
                (
                    await db.execute(
                        select(CrawlJob.id)
                        .where(CrawlJob.status == "running")
                        .order_by(CrawlJob.updated_at.asc())
                        .limit(max_jobs)
                    )
                )
                .scalars()
                .all()
            )
            for jid in job_ids:
                if time.monotonic() >= deadline:
                    break
                worked += 1
                if await _work_job(db, jid, ctx, deadline):
                    finished += 1
    except Exception:  # noqa: BLE001
        logger.exception("crawl batch crashed")
    finally:
        await ctx.client.aclose()
    return {"jobs_seen": worked, "jobs_finished": finished}


# ---------------------------------------------------------------- owner controls


async def exclude_page(
    db: AsyncSession, tenant_id: uuid.UUID, page_id: uuid.UUID, excluded: bool
) -> CrawlPage | None:
    """Exclude: drop the page's chunks and products. Include: queue it again. Commits."""
    page = (
        await db.execute(
            select(CrawlPage).where(CrawlPage.id == page_id, CrawlPage.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if page is None:
        return None
    if excluded:
        await deactivate_url_chunks(db, tenant_id, page.url)
        await db.execute(
            update(Product)
            .where(
                Product.tenant_id == tenant_id,
                Product.source == "crawl",
                Product.source_url == page.url,
            )
            .values(is_active=False)
        )
        page.status, page.chunks_count, page.products_count = "excluded", 0, 0
        page.content_hash = None
    else:
        latest = (
            await db.execute(
                select(CrawlJob)
                .where(CrawlJob.tenant_id == tenant_id)
                .order_by(CrawlJob.created_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if latest is not None:
            page.job_id = latest.id
            if latest.status != "running":
                latest.status, latest.finished_at, latest.sitemap_checked = "running", None, True
        page.status, page.error, page.claimed_at = "queued", None, None
    await db.commit()
    await db.refresh(page)
    return page


async def validate_root(url: str) -> str:
    """Normalize and check a crawl root. Raises UnsafeUrlError."""
    root = normalize_url(url)
    await validate_public_url(root)
    return root
