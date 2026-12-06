from __future__ import annotations

from decimal import Decimal

from app.services.ingestion import normalize_url, parse_page
from app.services.product_extract import extract_products, parse_price, parse_products_csv

HTML = """<html><head><title>Shoe</title>
<script type="application/ld+json">{"@graph":[{"@type":"Product","name":"Red Shoe",
"image":{"url":"/s.jpg"},"offers":{"@type":"Offer","price":"1,299","priceCurrency":"inr"}}]}</script>
</head><body><h1>Red Shoe</h1><a href="/p/2?utm_source=x#top">next</a></body></html>"""


def test_jsonld_product_and_links() -> None:
    page = parse_page(HTML, "https://shop.example/p/1")
    assert page.title == "Shoe"
    items = extract_products(page, "https://shop.example/p/1")
    assert items[0]["name"] == "Red Shoe"
    assert items[0]["price"] == Decimal("1299.00") and items[0]["currency"] == "INR"
    assert items[0]["image_url"] == "https://shop.example/s.jpg"
    assert normalize_url(page.links[0]) == "https://shop.example/p/2"


def test_og_fallback() -> None:
    html = '<meta property="og:title" content="Mug"><meta property="product:price:amount" content="199">'
    items = extract_products(parse_page(html), "https://x.example/mug")
    assert items[0]["name"] == "Mug" and items[0]["price"] == Decimal("199.00")


def test_csv_aliases_prices_errors() -> None:
    csv_text = "Product Name,Cost,Link\nTea,₹1,299,https://x.example/t\nBad,abc,\nEvil,5,javascript:x\n,3,\n"
    items, errors = parse_products_csv(csv_text)
    assert [i["name"] for i in items] == ["Tea", "Evil"]
    assert items[0]["url"] is None or items[0]["url"].startswith("http")
    assert items[1]["url"] is None
    assert len(errors) >= 2


def test_parse_price() -> None:
    assert parse_price("₹1,299") == Decimal("1299.00")
    assert parse_price("12,5") == Decimal("12.50")
    assert parse_price("free") is None


def test_parse_price_currency_prefix_with_dot() -> None:
    from decimal import Decimal

    from app.services.product_extract import parse_price

    assert parse_price("Rs. 499") == Decimal("499.00")
    assert parse_price("Rs.499.50") == Decimal("499.50")
    assert parse_price("₹1,299") == Decimal("1299.00")
