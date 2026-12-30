"""Parsing of kleinanzeigen.de search-result and detail HTML.

The site is server-rendered, so plain ``httpx`` + ``selectolax`` suffice —
no headless browser. Selectors below are based on the DOM observed in
December 2026 and are intentionally defensive: missing elements yield
``None`` rather than raising.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from selectolax.lexbor import LexborHTMLParser

from .models import ListingDetail, ListingSummary, SearchResult

BASE_URL = "https://www.kleinanzeigen.de"

_PRICE_RE = re.compile(r"([\d.,]+)\s*€")
_TOTAL_RE = re.compile(r"(\d[\d.]*)\s*Ergebnisse")
_DATE_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})")
_TIME_RE = re.compile(r"(\d{1,2}):(\d{2})")


def parse_price(text: str | None) -> tuple[float | None, str | None]:
    """Parse a price cell like ``350 € VB``, ``749 €``, ``VB`` or ``1.000 € VB``.

    Returns ``(price_eur, price_type)`` where price_type is ``"fixed"``,
    ``"negotiable"`` (German "VB" = verhandlungsbar) or ``None`` when no
    amount is shown.
    """
    if not text:
        return None, None
    if "VB" in text.upper():
        price_type = "negotiable"
    else:
        price_type = "fixed"
    m = _PRICE_RE.search(text)
    if not m:
        return None, price_type if "VB" in text.upper() else None
    try:
        value = Decimal(m.group(1).replace(".", "").replace(",", "."))
    except InvalidOperation:
        return None, price_type
    return float(value), price_type


def _clean(node) -> str | None:
    """Text of a node with embedded JSON-LD / SVG removed."""
    if node is None:
        return None
    for child in list(node.css("script, svg, style")):
        child.decompose()
    text = node.text(strip=True)
    return text or None


def _badges(node, text: str) -> tuple[bool, bool, bool]:
    """(buy_now, shipping_possible, is_pro) from page text and DOM."""
    return (
        "Direkt kaufen" in text,
        "Versand möglich" in text,
        bool(node.css("a[href^='/pro/']")),
    )


def parse_posted_raw(raw: str | None) -> datetime | None:
    """Best-effort parse of German date strings: ``Heute, 12:19``,
    ``Gestern, 09:41``, ``12.03.2025``."""
    if not raw:
        return None
    now = datetime.now()
    m = _TIME_RE.search(raw)
    hour, minute = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    if "Heute" in raw:
        return now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if "Gestern" in raw:
        return (now - timedelta(days=1)).replace(
            hour=hour, minute=minute, second=0, microsecond=0
        )
    m = _DATE_RE.match(raw)
    if m:
        try:
            return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


def parse_search_page(html: str, *, page: int = 1, search_url: str = "") -> SearchResult:
    tree = LexborHTMLParser(html)
    total: int | None = None
    heading = tree.css_first("h1")
    if heading:
        m = _TOTAL_RE.search(heading.text())
        if m:
            total = int(m.group(1).replace(".", ""))

    listings: list[ListingSummary] = []
    seen: set[str] = set()
    # Only #srchrslt-adtable holds real results; #srchrslt-adtable-altads
    # is "Weitere Ergebnisse in anderen Orten" (Germany-wide suggestions).
    for article in tree.css("#srchrslt-adtable article[data-adid]"):
        listing_id = article.attributes.get("data-adid")
        href = article.attributes.get("data-href")
        if not listing_id or not href or listing_id in seen:
            continue
        seen.add(listing_id)
        url = href if href.startswith("http") else f"{BASE_URL}{href}"

        title_node = article.css_first("h3 a")
        title = _clean(title_node) or ""
        if not title:
            continue

        # Location is the span following the location icon; date may follow.
        location: str | None = None
        posted_raw: str | None = None
        for span in article.css("div span"):
            text = span.text(strip=True)
            if not text:
                continue
            if re.match(r"^\d{5}\s+\S", text) and location is None:
                location = text
            elif re.match(r"^(Heute|Gestern|\d{1,2}\.)", text) and posted_raw is None:
                posted_raw = text

        # Description: the paragraph after the title, before the price cell.
        snippet: str | None = None
        for para in article.css("p"):
            text = _clean(para)
            if text and "€" not in text and text != "VB":
                snippet = text
                break

        # Price cell: a <p> containing "€" or exactly "VB".
        price_eur, price_type = None, None
        for para in article.css("p"):
            text = _clean(para)
            if text and ("€" in text or text.strip().upper() == "VB"):
                price_eur, price_type = parse_price(text)
                break

        img = article.css_first("img")
        image_url = img.attributes.get("src") if img else None
        image_count = 0
        container = article.css_first("[data-image-container]")
        if container:
            for div in container.css("div"):
                text = div.text(strip=True)
                if text.isdigit():
                    image_count = int(text)
                    break
        buy_now, shipping_possible, is_pro = _badges(article, article.text())
        listings.append(
            ListingSummary(
                listing_id=listing_id,
                title=title,
                url=url,
                price_eur=price_eur,
                price_type=price_type,
                location=location,
                posted_at=parse_posted_raw(posted_raw),
                posted_raw=posted_raw,
                description_snippet=snippet,
                image_url=image_url,
                image_count=image_count,
                buy_now=buy_now,
                shipping_possible=shipping_possible,
                is_pro=is_pro,
            )
        )

    return SearchResult(
        listings=listings,
        total_count=total,
        page=page,
        page_size=len(listings),
        search_url=search_url,
    )


def _detail_images(tree) -> list[str]:
    """Image CDN URLs from JSON-LD ImageObjects (deduplicated, best quality)."""
    seen: list[str] = []
    for script in tree.css('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.text())
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, dict) and data.get("@type") == "ImageObject":
            url = data.get("contentUrl")
            if url and url not in seen:
                seen.append(url)
    if not seen:  # fallback: any img.kleinanzeigen.de image
        for img in tree.css("img"):
            src = img.attributes.get("src", "")
            if "img.kleinanzeigen.de" in src and src not in seen:
                seen.append(src)
    return seen


def parse_detail_page(html: str, *, listing_id: str, url: str) -> ListingDetail:
    tree = LexborHTMLParser(html)

    h1 = tree.css_first("h1")
    title = _clean(h1) or ""

    price_eur, price_type = None, None
    meta_price = tree.css_first('meta[itemprop="price"]')
    if meta_price and meta_price.attributes.get("content"):
        price_eur, price_type = parse_price(meta_price.attributes["content"])
    if price_eur is None:
        # The price is an <h2> on detail pages (e.g. "350 € VB" or "VB").
        for h2 in tree.css("h2"):
            text = _clean(h2)
            if text and ("€" in text or text.strip().upper() == "VB"):
                price_eur, price_type = parse_price(text)
                break

    category_meta = tree.css_first('meta[itemprop="category"]')
    category = category_meta.attributes.get("content") if category_meta else None

    # Description: first div.l-container following the "Beschreibung" heading,
    # else any long text block.
    description: str | None = None
    for h2 in tree.css("h2"):
        if _clean(h2) == "Beschreibung":
            nxt = h2.next
            while nxt is not None and getattr(nxt, "tag", None) in (None, "-text", "script", "svg"):
                nxt = nxt.next
            if nxt is not None:
                description = _clean(nxt)
            break

    attributes: dict[str, str] = {}
    for li in tree.css("li"):
        text = _clean(li)
        if not text or ":" not in text or len(text) > 120:
            continue
        if re.search(r"\d{5}\s", text) or "Heute" in text or "Gestern" in text:
            continue  # location/date fragments, not attributes
        key, _, value = text.partition(":")
        if key.strip() and value.strip() and len(key.strip()) <= 40 and not key[0].isdigit():
            attributes[key.strip()] = value.strip()

    images = _detail_images(tree)
    buy_now, shipping_possible, is_pro = _badges(tree, tree.text())
    # <title> is "<Title> in <Region> - <City> | …"
    location: str | None = None
    title_tag = tree.css_first("title")
    if title_tag:
        m = re.search(r"\bin\s+(.+?)\s+-\s+([A-ZÄÖÜ][\wäöüß.-]+)\s*\|", title_tag.text())
        if m:
            location = f"{m.group(1).strip()} - {m.group(2)}"
    return ListingDetail(
        listing_id=listing_id,
        title=title,
        url=url,
        price_eur=price_eur,
        price_type=price_type,
        location=location,
        category=category,
        description=description,
        attributes=attributes,
        images=images,
        image_count=len(images),
        buy_now=buy_now,
        shipping_possible=shipping_possible,
        is_pro=is_pro,
    )
