import pytest

from kleinanzeigen_mcp.parse import (
    parse_detail_page,
    parse_posted_raw,
    parse_price,
    parse_search_page,
)

SEARCH_HTML = """
<html><body>
<h1>1 - 25 von 1.234 Ergebnissen für „iphone 15“ in Deutschland</h1>
<ul id="srchrslt-adtable">
<article data-adid="111" data-href="/s-anzeige/iphone-15/111-173-6292">
  <div data-image-container=""><img src="https://img.kleinanzeigen.de/x.jpg" alt="iPhone 15"><div>3</div></div>
  <div><span>91327 Gößweinstein</span></div>
  <h3><a href="/s-anzeige/iphone-15/111-173-6292">iPhone 15 (128gb)</a></h3>
  <p>Gut gepflegtes iPhone.</p>
  <p>350 € VB</p>
  <span>Versand möglich</span>
</article>
<article data-adid="222" data-href="/s-anzeige/iphone-15-pro/222-173-6292">
  <div data-image-container=""><img src="https://img.kleinanzeigen.de/y.jpg" alt="iPhone 15 Pro"><div>1</div></div>
  <div><span>85757 Karlsfeld</span><span>Heute, 12:19</span></div>
  <h3><a href="/s-anzeige/iphone-15-pro/222-173-6292">iPhone 15 Pro</a></h3>
  <p>Neuwertig.</p>
  <p>749 €</p>
  <span>Direkt kaufen</span><a href="/pro/some-seller">PRO</a>
</article>
<article data-adid="333" data-href="/s-anzeige/iphone-15-vb/333-173-6292">
  <div data-image-container=""><img src="https://img.kleinanzeigen.de/z.jpg" alt="VB only"></div>
  <div><span>10115 Berlin</span></div>
  <h3><a href="/s-anzeige/iphone-15-vb/333-173-6292">iPhone 15 VB only</a></h3>
  <p>Preis verhandelbar.</p>
  <p>VB</p>
</article>
<article data-adid="111" data-href="/s-anzeige/iphone-15/111-173-6292">
  <div><span>91327 Gößweinstein</span></div>
  <h3><a href="/s-anzeige/iphone-15/111-173-6292">iPhone 15 (128gb)</a></h3>
  <p>Gut gepflegtes iPhone.</p>
  <p>350 € VB</p>
</article>
</ul>
<ul id="srchrslt-adtable-altads">
<article data-adid="999" data-href="/s-anzeige/iphone-15/999-173-6292">
  <div><span>82319 Starnberg</span></div>
  <h3><a href="/s-anzeige/iphone-15/999-173-6292">iPhone 15, other location</a></h3>
  <p>Far away.</p>
  <p>100 €</p>
</article>
</ul>
</body></html>
"""

DETAIL_HTML = """
<html><head>
<meta itemprop="price" content="">
<meta itemprop="category" content="Smartphones">
<script type="application/ld+json">{"@type": "ImageObject", "contentUrl": "https://img.kleinanzeigen.de/a.jpg?rule=$_59.JPG", "title": "T"}</script>
<script type="application/ld+json">{"@type": "ImageObject", "contentUrl": "https://img.kleinanzeigen.de/b.jpg?rule=$_59.JPG", "title": "T"}</script>
</head><body>
<h1>Apple iPhone 15pro Top Zustand OVP</h1>
<h2>VB</h2>
<h2>Beschreibung</h2>
<div class="l-container">Verkaufe Apple iPhone 15 pro, top Zustand.</div>
<ul><li>Zustand: Wie neu</li><li>Speicher: 128 GB</li></ul>
<span>Versand möglich</span>
</body></html>
"""


def test_parse_price():
    assert parse_price("350 € VB") == (350.0, "negotiable")
    assert parse_price("749 €") == (749.0, "fixed")
    assert parse_price("1.000 € VB") == (1000.0, "negotiable")
    assert parse_price("VB") == (None, "negotiable")
    assert parse_price(None) == (None, None)


def test_parse_posted_raw():
    assert parse_posted_raw("Heute, 12:19").hour == 12
    assert parse_posted_raw("Gestern, 09:41").day != parse_posted_raw("Heute, 09:41").day
    assert parse_posted_raw("12.03.2025").isoformat().startswith("2025-03-12")
    assert parse_posted_raw(None) is None


def test_parse_search_page():
    result = parse_search_page(SEARCH_HTML, page=1, search_url="https://example.test/s")
    assert result.total_count == 1234
    assert len(result.listings) == 3

    first = result.listings[0]
    assert first.listing_id == "111"
    assert first.title == "iPhone 15 (128gb)"
    assert first.price_eur == 350.0 and first.price_type == "negotiable"
    assert first.location == "91327 Gößweinstein"
    assert first.image_count == 3
    assert first.shipping_possible and not first.buy_now

    second = result.listings[1]
    assert second.price_eur == 749.0 and second.price_type == "fixed"
    assert second.buy_now and second.is_pro
    assert second.posted_at is not None

    third = result.listings[2]
    assert third.price_eur is None and third.price_type == "negotiable"


def test_parse_search_ignores_altads_and_duplicates():
    result = parse_search_page(SEARCH_HTML, page=1, search_url="https://example.test/s")
    assert [listing.listing_id for listing in result.listings] == ["111", "222", "333"]


def test_parse_detail_page():
    detail = parse_detail_page(DETAIL_HTML, listing_id="359", url="https://example.test/x")
    assert detail.title == "Apple iPhone 15pro Top Zustand OVP"
    assert detail.price_eur is None and detail.price_type == "negotiable"
    assert detail.category == "Smartphones"
    assert "top Zustand" in detail.description
    assert detail.attributes == {"Zustand": "Wie neu", "Speicher": "128 GB"}
    assert detail.images == [
        "https://img.kleinanzeigen.de/a.jpg?rule=$_59.JPG",
        "https://img.kleinanzeigen.de/b.jpg?rule=$_59.JPG",
    ]
    assert detail.image_count == 2
    assert detail.shipping_possible


@pytest.mark.parametrize("bad", ["", "not-a-listing", "https://example.test/nope"])
def test_parse_search_empty(bad):
    assert parse_search_page(bad).listings == []
