from __future__ import annotations

from app.services.crawler import (
    candidate_ok,
    is_junk_url,
    parse_robots,
    parse_sitemap,
    same_domain,
    score_url,
)
from app.services.ingestion import normalize_url


def test_normalize_url_strips_tracking_fragment_slash() -> None:
    assert (
        normalize_url("https://x.com/a/?utm_source=f&gclid=1&q=2#frag") == "https://x.com/a?q=2"
    )


def test_same_domain_treats_www_as_same() -> None:
    assert same_domain("https://www.shop.com/a", "https://shop.com/")
    assert not same_domain("https://evil.com/", "https://shop.com/")


def test_junk_filter() -> None:
    assert is_junk_url("https://shop.com/cart")
    assert is_junk_url("https://shop.com/wp-admin/x")
    assert is_junk_url("https://shop.com/img/logo.png")
    assert not is_junk_url("https://shop.com/products/shirt")


def test_candidate_ok_requires_same_domain_and_http() -> None:
    root = "https://shop.com/"
    assert candidate_ok("https://shop.com/about", root)
    assert not candidate_ok("https://other.com/about", root)
    assert not candidate_ok("javascript:alert(1)", root)
    assert not candidate_ok("https://shop.com/login", root)


def test_priority_order() -> None:
    assert score_url("https://shop.com/products") > score_url("https://shop.com/blog/2020/x/y")
    assert score_url("https://shop.com/pricing") > score_url("https://shop.com/misc")


def test_parse_sitemap_pages_and_index() -> None:
    pages, kids = parse_sitemap(
        "<urlset><url><loc>https://a.com/1</loc></url>"
        "<url><loc><![CDATA[https://a.com/2]]></loc></url></urlset>"
    )
    assert pages == ["https://a.com/1", "https://a.com/2"] and kids == []
    pages, kids = parse_sitemap("<sitemapindex><sitemap><loc>https://a.com/s1.xml</loc></sitemap></sitemapindex>")
    assert pages == [] and kids == ["https://a.com/s1.xml"]


def test_parse_robots_rules_and_sitemaps() -> None:
    rp, sitemaps = parse_robots(
        "User-agent: *\nDisallow: /private\nSitemap: https://a.com/sitemap.xml\n"
    )
    assert not rp.can_fetch("bot", "https://a.com/private/x")
    assert rp.can_fetch("bot", "https://a.com/open")
    assert sitemaps == ["https://a.com/sitemap.xml"]


def test_classify_url_table() -> None:
    from app.services.crawler import classify_url

    cases = {
        "https://s.com/products/rose-candle": "product",
        "https://s.com/collections/all/products/rose-candle": "product",
        "https://s.com/shop/rose-candle": "product",
        "https://s.com/shop": "listing",
        "https://s.com/collections/candles": "listing",
        "https://s.com/pages/shipping-policy": "info",
        "https://s.com/contact": "info",
        "https://s.com/about-us": "info",
        "https://s.com/blogs/news/about-our-wax": "other",
        "https://s.com/": "other",
    }
    for url, want in cases.items():
        assert classify_url(url) == want, url


def test_plan_budget_spends_on_info_then_products_no_listings() -> None:
    from app.services.crawler import classify_url, plan_budget

    info = [f"https://s.com/{p}" for p in ("contact", "about", "faq", "shipping")]
    products = [f"https://s.com/products/p{i}" for i in range(40)]
    listings = [f"https://s.com/collections/c{i}" for i in range(10)]
    chosen, available = plan_budget(info[:3] + listings + products, room=9, limit=10)
    assert available == 40
    kinds = [classify_url(u) for u in chosen]
    assert kinds.count("info") == 3 and kinds.count("product") == 6 and "listing" not in kinds
    assert chosen[3:] == products[:6]  # sitemap order, not random


def test_plan_budget_uses_listings_only_without_products() -> None:
    from app.services.crawler import plan_budget

    listings = [f"https://s.com/collections/c{i}" for i in range(5)]
    chosen, available = plan_budget(listings, room=3, limit=10)
    assert available == 0 and chosen == listings[:3]


def test_rank_links_drops_listings_when_products_plentiful() -> None:
    from app.services.crawler import rank_links

    urls = {
        "https://s.com/collections/x": (1, 20),
        "https://s.com/products/a": (1, 20),
        "https://s.com/contact": (1, 20),
    }
    out = [u for u, _, _ in rank_links(urls, products_scarce=False)]
    assert out == ["https://s.com/contact", "https://s.com/products/a"]
    assert rank_links(urls, products_scarce=True)[-1][0] == "https://s.com/collections/x"


def test_crawl_start_request_requires_permission() -> None:
    import asyncio
    import uuid
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    import pytest
    from fastapi import BackgroundTasks, HTTPException

    from app.api.catalog import CrawlStartRequest, start_website_crawl
    from app.core.models import PlanStatus

    req = CrawlStartRequest(url="https://shop.com")
    assert req.permission_confirmed is False

    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalar_one_or_none.return_value = SimpleNamespace(
        id=uuid.uuid4(),
        is_suspended=False,
        plan_status=PlanStatus.ACTIVE,
        trial_ends_at=None,
    )
    mock_db.execute.return_value = mock_result

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            start_website_crawl(
                tenant_id=uuid.uuid4(),
                payload=req,
                background=BackgroundTasks(),
                db=mock_db,
                runner=AsyncMock(),
                _auth=None,
            )
        )
    assert exc_info.value.status_code == 400
    assert "permission" in exc_info.value.detail.lower()


def test_job_item_pages_not_crawled() -> None:
    import uuid
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from app.api.catalog import _job_item

    now = datetime.now(timezone.utc)
    running = SimpleNamespace(
        id=uuid.uuid4(),
        root_url="https://clinic.com",
        status="running",
        page_limit=50,
        pages_found=50,
        pages_done=12,
        pages_failed=0,
        pages_available=120,
        products_available=0,
        products_planned=0,
        error=None,
        started_at=now,
        finished_at=None,
    )
    assert _job_item(running).pages_not_crawled == 70

    done = SimpleNamespace(
        **{**running.__dict__, "status": "done", "pages_done": 48, "pages_failed": 2}
    )
    assert _job_item(done).pages_not_crawled == 72

    legacy = SimpleNamespace(
        **{**running.__dict__, "status": "done", "pages_done": 50, "pages_available": 0}
    )
    assert _job_item(legacy).pages_not_crawled == 0


def test_get_website_crawl_products_enabled_flag() -> None:
    import asyncio
    import uuid
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from app.api.catalog import get_website_crawl
    from app.core.models import PlanStatus

    now = datetime.now(timezone.utc)

    def _run(business_type: str, products_enabled: bool):
        tenant_id = uuid.uuid4()
        tenant = SimpleNamespace(
            id=tenant_id,
            plan_tier="starter",
            plan_status=PlanStatus.ACTIVE,
            billing_subscription_id="sub_test",
            business_type=business_type,
            products_enabled=products_enabled,
        )
        job = SimpleNamespace(
            id=uuid.uuid4(),
            root_url="https://example.com",
            status="done",
            page_limit=50,
            pages_found=50,
            pages_done=50,
            pages_failed=0,
            pages_available=110,
            products_available=0,
            products_planned=0,
            error=None,
            started_at=now,
            finished_at=now,
        )

        r_tenant = MagicMock()
        r_tenant.scalar_one_or_none.return_value = tenant
        r_job = MagicMock()
        r_job.scalar_one_or_none.return_value = job
        r_pages = MagicMock()
        r_pages.scalars.return_value.all.return_value = []
        r_prod = MagicMock()
        r_prod.scalar_one.return_value = 0

        mock_db = AsyncMock()
        mock_db.execute.side_effect = [r_tenant, r_job, r_pages, r_prod]
        return asyncio.run(get_website_crawl(tenant_id=tenant_id, db=mock_db, _auth=None))

    service_res = _run("service", False)
    assert service_res.products_enabled is False
    assert service_res.job is not None
    assert service_res.job.pages_available == 110
    assert service_res.job.pages_not_crawled == 60

    store_res = _run("online_store", True)
    assert store_res.products_enabled is True
    assert store_res.job is not None
    assert store_res.job.pages_not_crawled == 60


def test_start_crawl_clears_previous_crawl_data(monkeypatch) -> None:
    import asyncio
    import uuid
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from app.core.models import CrawlJob, CrawlPage
    from app.services import crawler

    tenant_id = uuid.uuid4()
    tenant = SimpleNamespace(id=tenant_id, plan_tier="starter", plan_status="active")

    mock_db = AsyncMock()
    added: list[object] = []

    def _add(obj: object) -> None:
        if getattr(obj, "id", None) is None:
            setattr(obj, "id", uuid.uuid4())
        added.append(obj)

    mock_db.add = MagicMock(side_effect=_add)

    invalidated: list[uuid.UUID] = []
    monkeypatch.setattr(crawler, "invalidate_tenant", lambda tid: invalidated.append(tid))

    job = asyncio.run(crawler.start_crawl(mock_db, tenant, "https://shop.com/"))

    # Expect 1 update (cancel running jobs) + 3 deletes (crawl_pages, url chunks, crawl products).
    assert mock_db.execute.call_count == 4
    stmts = [call.args[0] for call in mock_db.execute.call_args_list]
    sqls = [str(s) for s in stmts]
    assert "UPDATE crawl_jobs" in sqls[0]
    assert "DELETE FROM crawl_pages" in sqls[1] and "tenant_id" in sqls[1]
    assert "DELETE FROM knowledge_chunks" in sqls[2] and "source_type" in sqls[2] and "tenant_id" in sqls[2]
    assert "DELETE FROM products" in sqls[3] and "source" in sqls[3] and "tenant_id" in sqls[3]

    jobs_added = [o for o in added if isinstance(o, CrawlJob)]
    pages_added = [o for o in added if isinstance(o, CrawlPage)]
    assert len(jobs_added) == 1
    assert len(pages_added) == 1
    assert pages_added[0].url == "https://shop.com/"
    assert pages_added[0].depth == 0
    assert job.pages_found == 1
    assert job.pages_available == 1
    assert invalidated == [tenant_id]
    mock_db.commit.assert_awaited_once()
    mock_db.refresh.assert_awaited_once_with(job)
