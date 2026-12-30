import httpx
import pytest

from kleinanzeigen_mcp.client import (
    KleinanzeigenClient,
    _resolve_detail_target,
    _with_price_params,
    apply_path_filters,
    build_search_url,
)
from kleinanzeigen_mcp.models import AdType, Condition, SellerType, Shipping


def test_build_search_url():
    url = build_search_url(
        query="iPhone 15",
        location="10115 Mitte",
        radius_km=25,
        category_id=173,
        page=2,
    )
    assert "keywords=iPhone+15" in url
    assert "locationStr=10115+Mitte" in url
    assert "radius=25" in url
    assert "categoryId=173" in url
    assert "pageNum=2" in url
    # Prices go on the resolved URL, not here (see client._with_price_params).
    assert "minPrice" not in url and "maxPrice" not in url


def test_with_price_params():
    base = "https://www.kleinanzeigen.de/s-10115/iphone-15/k0l9668r25"
    assert _with_price_params(base, 300, 400) == base + "?minPrice=300&maxPrice=400"
    assert _with_price_params(base, None, 100) == base + "?maxPrice=100"
    assert _with_price_params(base, None, None) == base


def test_apply_path_filters():
    base = "https://www.kleinanzeigen.de/s-10115/iphone-15/k0l9668r25"
    filtered = apply_path_filters(
        base,
        ad_type=AdType.OFFER,
        seller_type=SellerType.PRIVATE,
        shipping=Shipping.SHIPPING_POSSIBLE,
        buy_now=True,
        condition=Condition.LIKE_NEW,
    )
    assert filtered == (
        "https://www.kleinanzeigen.de/s-anzeige:angebote/anbieter:privat/"
        "versand:ja/direktkaufen:aktiv/s-10115/iphone-15/"
        "k0l9668r25+global.zustand:like_new"
    )
    assert apply_path_filters(base) == base


def test_resolve_detail_target():
    assert _resolve_detail_target("3598706673") == (
        "3598706673",
        "https://www.kleinanzeigen.de/s-anzeige/3598706673",
    )
    lid, url = _resolve_detail_target(
        "https://www.kleinanzeigen.de/s-anzeige/iphone-15/3598706673-173-6292"
    )
    assert lid == "3598706673"
    assert url.startswith("https://www.kleinanzeigen.de/s-anzeige/")
    with pytest.raises(Exception):
        _resolve_detail_target("abc")


@pytest.mark.asyncio
async def test_search_follows_redirect_and_applies_filters():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "s-suchanfrage.html" in str(request.url):
            # Simulate the site's 301 to the canonical URL.
            return httpx.Response(
                301,
                headers={"Location": "https://www.kleinanzeigen.de/s-10115/iphone-15/k0l9668r25"},
            )
        return httpx.Response(200, text="<h1>1 - 25 von 42 Ergebnisse</h1>")

    client = KleinanzeigenClient(min_interval_s=0, transport=httpx.MockTransport(handler))
    try:
        result = await client.search(
            query="iPhone 15",
            location="10115",
            condition=Condition.LIKE_NEW,
        )
    finally:
        await client.aclose()

    assert result.total_count == 42
    assert result.search_url.endswith("k0l9668r25+global.zustand:like_new")
    assert len(calls) == 3  # resolve, redirect target, filtered fetch


@pytest.mark.asyncio
async def test_get_listing_numeric_id():
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://www.kleinanzeigen.de/s-anzeige/42"
        return httpx.Response(200, text="<h1>Test</h1><h2>100 €</h2>")

    client = KleinanzeigenClient(min_interval_s=0, transport=httpx.MockTransport(handler))
    try:
        detail = await client.get_listing("42")
    finally:
        await client.aclose()
    assert detail.listing_id == "42"
    assert detail.price_eur == 100.0
