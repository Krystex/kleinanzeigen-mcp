"""MCP server exposing kleinanzeigen.de search and detail tools over HTTP.

Transport: Streamable HTTP (``POST /mcp``), plus ``GET /healthz``.
Run with ``uv run kleinanzeigen-mcp`` (or ``docker compose up``).
"""

from __future__ import annotations

import logging
import os

from fastmcp import FastMCP
from starlette.responses import JSONResponse

from .auth import ApiKeyMiddleware, load_api_keys
from .client import KleinanzeigenClient, KleinanzeigenError
from .models import AdType, Condition, ListingDetail, SearchResult, SellerType, Shipping, Sort

mcp = FastMCP(
    "kleinanzeigen-mcp",
    instructions=(
        "Search and inspect listings on kleinanzeigen.de (German classifieds). "
        "Use search_listings to find ads, then get_listing with the returned "
        "listing_id or URL for the full description. Prices are in EUR; "
        "price_type 'negotiable' means German 'VB' (verhandlungsbar). "
        "Location is a PLZ or city name (e.g. '10115', 'Berlin')."
    ),
)

_client: KleinanzeigenClient | None = None


def _get_client() -> KleinanzeigenClient:
    global _client
    if _client is None:
        _client = KleinanzeigenClient()
    return _client


@mcp.custom_route("/healthz", methods=["GET"])
async def healthz(_request):  # noqa: ANN001
    return JSONResponse({"status": "ok"})


@mcp.tool
async def search_listings(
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
    ad_type: AdType = AdType.OFFER,
    sort: Sort = Sort.RELEVANCE,
    page: int = 1,
) -> SearchResult:
    """Search kleinanzeigen.de for listings.

    Args:
        query: Keywords, e.g. "iPhone 15" or "Fahrrad".
        location: PLZ or city name, e.g. "10115" or "Berlin". Omit for Germany-wide.
        radius_km: Search radius around `location` (ignored without location).
        category_id: Numeric category id, e.g. 173 for Smartphones, 161 for
            Elektronik. Discover ids from category URLs like /s-handy-telekom/c173.
        price_min / price_max: EUR bounds.
        condition: new, new_with_tag, like_new, ok, alright, defect.
        seller_type: private or commercial.
        shipping: shipping_possible or pickup_only.
        buy_now: Only "Direkt kaufen" listings.
        ad_type: offer (Angebote) or wanted (Gesuche).
        sort: relevance, newest, price_asc, price_desc.
        page: 1-based result page (25 listings per page).
    """
    if page < 1:
        raise ValueError("page must be >= 1")
    try:
        return await _get_client().search(
            query=query,
            location=location,
            radius_km=radius_km,
            category_id=category_id,
            price_min=price_min,
            price_max=price_max,
            condition=condition,
            seller_type=seller_type,
            shipping=shipping,
            buy_now=buy_now,
            ad_type=ad_type,
            sort=sort,
            page=page,
        )
    except KleinanzeigenError as exc:
        raise ValueError(str(exc)) from exc


@mcp.tool
async def get_listing(listing_id: str) -> ListingDetail:
    """Fetch full details for one listing.

    Args:
        listing_id: Numeric listing id (e.g. "3598706673") or a full
            listing URL from search_listings.
    """
    try:
        detail = await _get_client().get_listing(listing_id)
    except KleinanzeigenError as exc:
        raise ValueError(str(exc)) from exc
    return detail


def main() -> None:
    host = os.environ.get("MCP_HOST", "0.0.0.0")
    port = int(os.environ.get("MCP_PORT", "8000"))
    api_keys = load_api_keys()
    if not api_keys:
        logging.getLogger(__name__).warning(
            "MCP_API_KEY not set — running without authentication"
        )
    from starlette.middleware import Middleware as StarletteMiddleware

    middleware = (
        [StarletteMiddleware(ApiKeyMiddleware, api_keys=api_keys)] if api_keys else []
    )
    mcp.run(transport="http", host=host, port=port, path="/mcp", middleware=middleware)


if __name__ == "__main__":
    main()
