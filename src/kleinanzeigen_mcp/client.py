"""HTTP client for kleinanzeigen.de.

Strategy (verified against the live site, Dec 2025):

* Search: ``GET /s-suchanfrage.html`` with query parameters. The site
  resolves location (PLZ/city) and radius server-side and 301-redirects to
  the canonical ``/s-…/…/k0l…r…`` URL; we follow the redirect and parse the
  final page.
* Path filters (ad type, seller type, shipping, buy-now, condition) are
  then applied by inserting ``/s-<prefix>`` segments into the resolved URL
  and appending ``+global.zustand:<value>`` facets to the ``k…`` segment.
* Detail: ``GET /s-anzeige/<id>`` (numeric id alone works).

No browser automation. Requests are rate-limited and retried on 429/5xx.
"""

from __future__ import annotations

import asyncio
import os
import re
from datetime import datetime
from urllib.parse import urlencode, urlparse, urlunparse

import httpx

from .models import (
    AdType,
    Condition,
    ListingDetail,
    ListingSummary,
    SearchResult,
    SellerType,
    Shipping,
    Sort,
)
from .parse import BASE_URL, parse_detail_page, parse_search_page

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)

# Path-segment prefixes, as used in the site's filter links.
_PREFIXES = {
    "ad_type": {AdType.OFFER: "anzeige:angebote", AdType.WANTED: "anzeige:gesuche"},
    "seller_type": {SellerType.PRIVATE: "anbieter:privat", SellerType.COMMERCIAL: "anbieter:gewerblich"},
    "shipping": {Shipping.SHIPPING_POSSIBLE: "versand:ja", Shipping.PICKUP_ONLY: "versand:nein"},
    "buy_now": {True: "direktkaufen:aktiv"},
}


class KleinanzeigenError(Exception):
    """Raised when kleinanzeigen.de cannot be reached or returns an error page."""


def build_search_url(
    *,
    query: str,
    location: str | None = None,
    radius_km: int | None = None,
    category_id: int | None = None,
    page: int = 1,
) -> str:
    """Build the ``s-suchanfrage.html`` URL that resolves location/radius.

    Prices are deliberately *not* sent here: the site encodes them as a
    ``/s-preis::…/`` segment that does not filter, whereas ``?minPrice=`` /
    ``?maxPrice=`` on the resolved canonical URL does.
    """
    params: dict[str, str] = {"keywords": query, "pageNum": str(page)}
    if location:
        params["locationStr"] = location
    if radius_km is not None:
        params["radius"] = str(radius_km)
    if category_id is not None:
        params["categoryId"] = str(category_id)
    return f"{BASE_URL}/s-suchanfrage.html?{urlencode(params)}"


def _fmt_price(value: float) -> str:
    return str(int(value)) if value == int(value) else str(value)


def _with_price_params(url: str, price_min: float | None, price_max: float | None) -> str:
    """Append ``?minPrice=`` / ``?maxPrice=`` to a resolved canonical URL."""
    if price_min is None and price_max is None:
        return url
    parsed = urlparse(url)
    params: dict[str, str] = {}
    if price_min is not None:
        params["minPrice"] = _fmt_price(price_min)
    if price_max is not None:
        params["maxPrice"] = _fmt_price(price_max)
    return urlunparse(parsed._replace(query=urlencode(params)))


def apply_path_filters(
    url: str,
    *,
    ad_type: AdType | None = None,
    seller_type: SellerType | None = None,
    shipping: Shipping | None = None,
    buy_now: bool = False,
    condition: Condition | None = None,
) -> str:
    """Insert filter prefixes after ``/s-`` and append condition facets."""
    parsed = urlparse(url)
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2 or not parts[0].startswith("s-"):
        return url  # unexpected shape — leave as resolved
    # parts[0] is e.g. "s-10115" or "s-iphone-15"; prefixes go before it.
    prefixes = []
    for key, value in (
        ("ad_type", ad_type),
        ("seller_type", seller_type),
        ("shipping", shipping),
        ("buy_now", buy_now),
    ):
        if value is None or value is False:
            continue
        prefix = _PREFIXES[key].get(value)
        if prefix:
            prefixes.append(prefix)
    # Only the first segment carries the "s-" marker, e.g.
    # /s-anzeige:angebote/anbieter:privat/s-10115/iphone-15/k0l9668r25
    new_parts = ([f"s-{prefixes[0]}"] + prefixes[1:] + parts) if prefixes else parts
    if condition is not None:
        # Append facet to the final "k…" segment.
        new_parts[-1] = f"{new_parts[-1]}+global.zustand:{condition.value}"
    return urlunparse(parsed._replace(path="/" + "/".join(new_parts)))


def sort_listings(listings: list[ListingSummary], sort: Sort) -> list[ListingSummary]:
    if sort == Sort.PRICE_ASC:
        return sorted(listings, key=lambda l: (l.price_eur is None, l.price_eur or 0))
    if sort == Sort.PRICE_DESC:
        return sorted(
            listings,
            key=lambda l: (l.price_eur is None, -(l.price_eur or 0)),
        )
    if sort == Sort.NEWEST:
        return sorted(
            listings,
            key=lambda l: (l.posted_at is None, l.posted_at or _MIN_DT),
            reverse=True,
        )
    return listings


_MIN_DT = datetime.min


class KleinanzeigenClient:
    def __init__(
        self,
        *,
        min_interval_s: float = 0.5,
        timeout_s: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._min_interval = min_interval_s
        self._last_request_at = 0.0
        self._lock = asyncio.Lock()
        self._http = httpx.AsyncClient(
            timeout=timeout_s,
            follow_redirects=True,
            headers={"User-Agent": os.environ.get("KLEINANZEIGEN_USER_AGENT", DEFAULT_USER_AGENT)},
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _get(self, url: str) -> httpx.Response:
        async with self._lock:
            wait = self._min_interval - (asyncio.get_running_loop().time() - self._last_request_at)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request_at = asyncio.get_running_loop().time()
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                resp = await self._http.get(url)
            except httpx.TransportError as exc:  # connection errors etc.
                last_exc = exc
            else:
                if resp.status_code == 429 or resp.status_code >= 500:
                    last_exc = KleinanzeigenError(f"HTTP {resp.status_code} for {url}")
                else:
                    if resp.status_code != 200:
                        raise KleinanzeigenError(f"HTTP {resp.status_code} for {url}")
                    return resp
            await asyncio.sleep(2**attempt)
        raise KleinanzeigenError(f"Request failed after retries: {url}") from last_exc

    async def search(
        self,
        *,
        query: str,
        location: str | None = None,
        radius_km: int | None = None,
        category_id: int | None = None,
        price_min: float | None = None,
        price_max: float | None = None,
        condition: Condition | None = None,
        seller_type: SellerType | None = None,
        shipping: Shipping | None = None,
        buy_now: bool = False,
        ad_type: AdType | None = None,
        sort: Sort = Sort.RELEVANCE,
        page: int = 1,
    ) -> SearchResult:
        resolve_url = build_search_url(
            query=query,
            location=location,
            radius_km=radius_km,
            category_id=category_id,
            page=page,
        )
        resp = await self._get(resolve_url)
        final_url = str(resp.url)
        filtered_url = apply_path_filters(
            final_url,
            ad_type=ad_type,
            seller_type=seller_type,
            shipping=shipping,
            buy_now=buy_now,
            condition=condition,
        )
        filtered_url = _with_price_params(filtered_url, price_min, price_max)
        if filtered_url != final_url:
            resp = await self._get(filtered_url)
            final_url = str(resp.url)
        if "Fehler" in resp.text[:2000] and "404" in resp.text[:2000]:
            raise KleinanzeigenError(f"Search returned an error page: {final_url}")
        result = parse_search_page(resp.text, page=page, search_url=final_url)
        result.listings = sort_listings(result.listings, sort)
        return result

    async def get_listing(self, listing_id_or_url: str) -> ListingDetail:
        listing_id, url = _resolve_detail_target(listing_id_or_url)
        resp = await self._get(url)
        if "<h1" not in resp.text:
            raise KleinanzeigenError(f"Listing not found: {url}")
        return parse_detail_page(resp.text, listing_id=listing_id, url=url)


def _resolve_detail_target(value: str) -> tuple[str, str]:
    """Accept a numeric id or a full listing URL; return (id, canonical URL)."""
    value = value.strip()
    if value.startswith("http"):
        m = re.search(r"/s-anzeige/[^/]+/(\d+)", value)
        if not m:
            raise KleinanzeigenError(f"Could not extract listing id from URL: {value}")
        return m.group(1), value
    if value.isdigit():
        return value, f"{BASE_URL}/s-anzeige/{value}"
    raise KleinanzeigenError(f"Expected a numeric listing id or URL, got: {value!r}")
