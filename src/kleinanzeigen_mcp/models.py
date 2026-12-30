"""Pydantic models for the kleinanzeigen.de MCP server."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, HttpUrl


class Condition(StrEnum):
    """Listing condition, mapped to the site's ``global.zustand`` facet."""

    NEW = "new"
    NEW_WITH_TAG = "new_with_tag"
    LIKE_NEW = "like_new"
    OK = "ok"
    ALRIGHT = "alright"
    DEFECT = "defect"


class Sort(StrEnum):
    """Sort order. Applied client-side on the returned page (the site's
    ``sortingField`` parameter does not reliably honour price sorts)."""

    RELEVANCE = "relevance"
    NEWEST = "newest"
    PRICE_ASC = "price_asc"
    PRICE_DESC = "price_desc"


class SellerType(StrEnum):
    PRIVATE = "private"
    COMMERCIAL = "commercial"


class Shipping(StrEnum):
    SHIPPING_POSSIBLE = "shipping_possible"
    PICKUP_ONLY = "pickup_only"


class AdType(StrEnum):
    OFFER = "offer"
    WANTED = "wanted"


class ListingSummary(BaseModel):
    """One result from ``search_listings``."""

    listing_id: str
    title: str
    url: HttpUrl
    price_eur: float | None = None
    price_type: str | None = None  # "fixed" | "negotiable" ("VB") | "unknown"
    location: str | None = None  # e.g. "91327 Gößweinstein"
    posted_at: datetime | None = None  # best-effort; None when not shown
    posted_raw: str | None = None
    description_snippet: str | None = None
    image_url: str | None = None
    image_count: int = 0
    buy_now: bool = False
    shipping_possible: bool = False
    is_pro: bool = False  # commercial seller badge


class SearchResult(BaseModel):
    listings: list[ListingSummary]
    total_count: int | None = None
    page: int = 1
    page_size: int = 25
    search_url: str


class ListingDetail(BaseModel):
    """Full detail from ``get_listing``."""

    listing_id: str
    title: str
    url: HttpUrl
    price_eur: float | None = None
    price_type: str | None = None
    currency: str = "EUR"
    location: str | None = None
    category: str | None = None
    description: str | None = None
    attributes: dict[str, str] = Field(default_factory=dict)
    images: list[str] = Field(default_factory=list)
    image_count: int = 0
    buy_now: bool = False
    shipping_possible: bool = False
    is_pro: bool = False
    seller_name: str | None = None
    posted_at: datetime | None = None
    posted_raw: str | None = None
