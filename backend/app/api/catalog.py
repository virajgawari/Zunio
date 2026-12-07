"""Owner endpoints for the website crawl and the product catalog."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.onboarding import _enforce_tenant_action_rate, _get_tenant_or_404, get_embed_fn
from app.core.auth import AuthClaims, require_tenant_owner
from app.core.db import get_db
from app.core.models import CrawlJob, CrawlPage, Product, Tenant
from app.core.state_machine import BillingInactiveError, assert_billing_active
from app.services.billing import crawl_page_limit_for, is_unpaid_trial, next_tier_info
from app.services.business_profile import products_on
from app.services.crawler import exclude_page, run_crawl_for_job, start_crawl, validate_root
from app.services.ingestion import EmbedFn
from app.services.product_extract import (
    MAX_PRODUCTS_PER_TENANT,
    decode_csv_b64,
    parse_price,
    parse_products_csv,
    product_text,
    safe_http_url,
    upsert_products,
)
from app.services.safe_fetch import UnsafeUrlError

router = APIRouter(prefix="/api/onboarding", tags=["catalog"])

CrawlRunner = Callable[[uuid.UUID], Awaitable[None]]
RECENT_JOB_WINDOW = timedelta(minutes=2)


def get_crawl_runner() -> CrawlRunner:
    """Overridden in tests so no network crawl runs."""
    return run_crawl_for_job


# ----------------------------------------------------------------- schemas


class CrawlStartRequest(BaseModel):
    url: str = Field(min_length=4, max_length=2048)
    permission_confirmed: bool = False


class CrawlPageItem(BaseModel):
    id: uuid.UUID
    url: str
    title: str | None = None
    status: str
    depth: int
    chunks_count: int
    products_count: int
    error: str | None = None


class CrawlJobItem(BaseModel):
    id: uuid.UUID
    root_url: str
    status: str
    page_limit: int
    pages_found: int
    pages_done: int
    pages_failed: int
    pages_available: int = 0
    pages_not_crawled: int = 0
    products_available: int = 0
    products_planned: int = 0
    error: str | None = None
    started_at: datetime
    finished_at: datetime | None = None


class CrawlStatusResponse(BaseModel):
    page_limit: int
    is_trial_preview: bool = False
    plan_tier: str = "starter"
    next_tier: str | None = None
    next_tier_label: str | None = None
    next_tier_page_limit: int | None = None
    products_read: int = 0
    products_enabled: bool = False
    job: CrawlJobItem | None = None
    pages: list[CrawlPageItem] = Field(default_factory=list)


class CrawlPagePatch(BaseModel):
    excluded: bool


class ProductItem(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None = None
    price: Decimal | None = None
    currency: str
    url: str | None = None
    image_url: str | None = None
    sku: str | None = None
    source: str
    is_active: bool


class ProductListResponse(BaseModel):
    products: list[ProductItem]
    total: int
    limit: int = MAX_PRODUCTS_PER_TENANT


class ProductCsvRequest(BaseModel):
    csv_base64: str = Field(min_length=1, max_length=1_400_000)


class ProductCsvResponse(BaseModel):
    imported: int
    errors: list[str]


class ProductPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    price: str | None = None
    url: str | None = None
    image_url: str | None = None
    is_active: bool | None = None


def _product_item(p: Product) -> ProductItem:
    return ProductItem(
        id=p.id,
        name=p.name,
        description=p.description,
        price=p.price,
        currency=p.currency,
        url=p.url,
        image_url=p.image_url,
        sku=p.sku,
        source=p.source,
        is_active=p.is_active,
    )


def _job_item(j: CrawlJob) -> CrawlJobItem:
    total_available = max(j.pages_available, j.pages_found)
    pages_not_crawled = (
        max(0, total_available - j.pages_done)
        if j.status == "done"
        else max(0, total_available - j.pages_found)
    )
    return CrawlJobItem(
        id=j.id,
        root_url=j.root_url,
        status=j.status,
        page_limit=j.page_limit,
        pages_found=j.pages_found,
        pages_done=j.pages_done,
        pages_failed=j.pages_failed,
        pages_available=j.pages_available,
        pages_not_crawled=pages_not_crawled,
        products_available=j.products_available,
        products_planned=j.products_planned,
        error=j.error,
        started_at=j.started_at,
        finished_at=j.finished_at,
    )


# ----------------------------------------------------------------- crawl


@router.post("/tenants/{tenant_id}/website/crawl", response_model=CrawlStatusResponse)
async def start_website_crawl(
    tenant_id: uuid.UUID,
    payload: CrawlStartRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    runner: CrawlRunner = Depends(get_crawl_runner),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> CrawlStatusResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    if tenant.is_suspended:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="Account is suspended; website scan is disabled.",
        )
    try:
        assert_billing_active(tenant)
    except BillingInactiveError as exc:
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, detail=str(exc)) from exc

    if not payload.permission_confirmed:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="Please confirm that you own or have permission to crawl this website.",
        )
    url = payload.url.strip()
    if "://" not in url:
        url = "https://" + url
    try:
        root = await validate_root(url)
    except (UnsafeUrlError, ValueError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=f"Unsafe or invalid URL: {exc}") from exc

    now = datetime.now(timezone.utc)
    recent = (
        await db.execute(
            select(CrawlJob.id).where(
                CrawlJob.tenant_id == tenant_id,
                CrawlJob.status == "running",
                CrawlJob.started_at > now - RECENT_JOB_WINDOW,
            )
        )
    ).first()
    if recent is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="A website scan is already running.")

    daily_scans = int(
        (
            await db.execute(
                select(func.count())
                .select_from(CrawlJob)
                .where(
                    CrawlJob.tenant_id == tenant_id,
                    CrawlJob.started_at >= now - timedelta(hours=24),
                )
            )
        ).scalar_one()
        or 0
    )
    if daily_scans >= 2:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Website scan limit reached (max 2 scans per 24 hours). Please try again tomorrow.",
        )

    if is_unpaid_trial(tenant):
        total_trial_scans = int(
            (
                await db.execute(
                    select(func.count())
                    .select_from(CrawlJob)
                    .where(CrawlJob.tenant_id == tenant_id)
                )
            ).scalar_one()
            or 0
        )
        if total_trial_scans >= 2:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Trial preview scan limit reached (max 2 scans during trial). Activate a plan for full site sync.",
            )

    tenant.website_url = root
    job = await start_crawl(db, tenant, root)
    background.add_task(runner, job.id)
    return CrawlStatusResponse(
        page_limit=job.page_limit,
        is_trial_preview=is_unpaid_trial(tenant),
        products_enabled=products_on(tenant),
        **next_tier_info(tenant),
        job=_job_item(job),
        pages=[],
    )


@router.get("/tenants/{tenant_id}/website/crawl", response_model=CrawlStatusResponse)
async def get_website_crawl(
    tenant_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> CrawlStatusResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    job = (
        await db.execute(
            select(CrawlJob)
            .where(CrawlJob.tenant_id == tenant_id)
            .order_by(CrawlJob.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    pages: list[CrawlPage] = []
    if job is not None:
        pages = list(
            (
                await db.execute(
                    select(CrawlPage)
                    .where(CrawlPage.tenant_id == tenant_id)
                    .order_by(CrawlPage.depth.asc(), CrawlPage.priority.desc(), CrawlPage.url.asc())
                    .limit(200)
                )
            )
            .scalars()
            .all()
        )
    products_read = int(
        (
            await db.execute(
                select(func.count())
                .select_from(Product)
                .where(
                    Product.tenant_id == tenant_id,
                    Product.source == "crawl",
                    Product.is_active.is_(True),
                )
            )
        ).scalar_one()
        or 0
    )
    return CrawlStatusResponse(
        page_limit=crawl_page_limit_for(tenant),
        is_trial_preview=is_unpaid_trial(tenant),
        products_read=products_read,
        products_enabled=products_on(tenant),
        **next_tier_info(tenant),
        job=_job_item(job) if job else None,
        pages=[
            CrawlPageItem(
                id=p.id,
                url=p.url,
                title=p.title,
                status=p.status,
                depth=p.depth,
                chunks_count=p.chunks_count,
                products_count=p.products_count,
                error=p.error,
            )
            for p in pages
        ],
    )


def _require_active_billing_and_unsuspended(tenant: Tenant) -> None:
    if tenant.is_suspended:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="Account is suspended.",
        )
    try:
        assert_billing_active(tenant)
    except BillingInactiveError as exc:
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, detail=str(exc)) from exc


@router.patch("/tenants/{tenant_id}/website/pages/{page_id}", response_model=CrawlPageItem)
async def set_crawl_page_excluded(
    tenant_id: uuid.UUID,
    page_id: uuid.UUID,
    payload: CrawlPagePatch,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    runner: CrawlRunner = Depends(get_crawl_runner),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> CrawlPageItem:
    tenant = await _get_tenant_or_404(db, tenant_id)
    if not payload.excluded:
        _require_active_billing_and_unsuspended(tenant)
        _enforce_tenant_action_rate(tenant.id, "crawl-page-reinclude", limit=30)
    page = await exclude_page(db, tenant_id, page_id, payload.excluded)
    if page is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Page not found.")
    if not payload.excluded:
        background.add_task(runner, page.job_id)
    return CrawlPageItem(
        id=page.id,
        url=page.url,
        title=page.title,
        status=page.status,
        depth=page.depth,
        chunks_count=page.chunks_count,
        products_count=page.products_count,
        error=page.error,
    )


# ----------------------------------------------------------------- products


@router.get("/tenants/{tenant_id}/products", response_model=ProductListResponse)
async def list_products(
    tenant_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> ProductListResponse:
    await _get_tenant_or_404(db, tenant_id)
    rows = list(
        (
            await db.execute(
                select(Product)
                .where(Product.tenant_id == tenant_id, Product.is_active.is_(True))
                .order_by(Product.created_at.desc())
                .limit(500)
            )
        )
        .scalars()
        .all()
    )
    total = int(
        (
            await db.execute(
                select(func.count())
                .select_from(Product)
                .where(Product.tenant_id == tenant_id, Product.is_active.is_(True))
            )
        ).scalar_one()
        or 0
    )
    return ProductListResponse(products=[_product_item(p) for p in rows], total=total)


@router.post("/tenants/{tenant_id}/products/csv", response_model=ProductCsvResponse)
async def upload_products_csv(
    tenant_id: uuid.UUID,
    payload: ProductCsvRequest,
    db: AsyncSession = Depends(get_db),
    embed_fn: EmbedFn | None = Depends(get_embed_fn),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> ProductCsvResponse:
    tenant = await _get_tenant_or_404(db, tenant_id)
    _require_active_billing_and_unsuspended(tenant)
    _enforce_tenant_action_rate(tenant.id, "products-csv", limit=10)
    try:
        data = decode_csv_b64(payload.csv_base64)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc) or "Invalid CSV upload.") from exc
    items, errors = parse_products_csv(data)
    imported = await upsert_products(
        db, tenant_id=tenant_id, items=items, source="csv", embed_fn=embed_fn
    )
    return ProductCsvResponse(imported=imported, errors=errors[:50])


async def _get_product_or_404(db: AsyncSession, tenant_id: uuid.UUID, product_id: uuid.UUID) -> Product:
    p = (
        await db.execute(
            select(Product).where(Product.id == product_id, Product.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Product not found.")
    return p


@router.patch("/tenants/{tenant_id}/products/{product_id}", response_model=ProductItem)
async def update_product(
    tenant_id: uuid.UUID,
    product_id: uuid.UUID,
    payload: ProductPatch,
    db: AsyncSession = Depends(get_db),
    embed_fn: EmbedFn | None = Depends(get_embed_fn),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> ProductItem:
    tenant = await _get_tenant_or_404(db, tenant_id)
    _require_active_billing_and_unsuspended(tenant)
    _enforce_tenant_action_rate(tenant.id, "products-patch", limit=60)
    p = await _get_product_or_404(db, tenant_id, product_id)
    sent = payload.model_fields_set
    reembed = False
    if "name" in sent and payload.name is not None and payload.name.strip() != p.name:
        p.name, reembed = payload.name.strip(), True
    if "description" in sent and (payload.description or None) != p.description:
        p.description, reembed = (payload.description or None), True
    if "price" in sent:
        price = parse_price(payload.price) if payload.price else None
        if payload.price and price is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid price.")
        if price != p.price:
            p.price, reembed = price, True
    for field_name in ("url", "image_url"):
        if field_name in sent:
            raw = getattr(payload, field_name)
            safe = safe_http_url(raw) if raw else None
            if raw and safe is None:
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"{field_name} must be an http(s) link."
                )
            setattr(p, field_name, safe)
    if "is_active" in sent and payload.is_active is not None:
        p.is_active = payload.is_active
    if reembed:
        from app.services.embeddings import embed_texts

        embedder: Any = embed_fn or (lambda t: embed_texts(t, task_type="RETRIEVAL_DOCUMENT"))
        vectors = await embedder([product_text(p)])
        p.embedding = vectors[0]
    await db.commit()
    await db.refresh(p)
    return _product_item(p)


@router.delete("/tenants/{tenant_id}/products/{product_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def delete_product(
    tenant_id: uuid.UUID,
    product_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _auth: AuthClaims | None = Depends(require_tenant_owner),
) -> Response:
    await _get_tenant_or_404(db, tenant_id)
    p = await _get_product_or_404(db, tenant_id, product_id)
    p.is_active = False
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
