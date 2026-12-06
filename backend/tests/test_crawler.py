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
