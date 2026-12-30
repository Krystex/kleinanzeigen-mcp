"""Live smoke tests against kleinanzeigen.de (skipped by default).

Run with ``KLEINANZEIGEN_LIVE_TESTS=1 uv run pytest -q tests/test_live.py``.
CI runs these once a day so a site redesign breaks loudly instead of silently.
"""

import os

import pytest

from kleinanzeigen_mcp.client import KleinanzeigenClient

pytestmark = pytest.mark.skipif(
    os.environ.get("KLEINANZEIGEN_LIVE_TESTS") != "1",
    reason="live test; set KLEINANZEIGEN_LIVE_TESTS=1",
)


@pytest.mark.asyncio
async def test_live_search_returns_results():
    client = KleinanzeigenClient()
    try:
        result = await client.search(query="iPhone 15", page=1)
    finally:
        await client.aclose()
    assert result.total_count is not None
    assert result.listings
    assert all(listing.listing_id and listing.title for listing in result.listings)


@pytest.mark.asyncio
async def test_live_get_listing_round_trip():
    client = KleinanzeigenClient()
    try:
        result = await client.search(query="iPhone 15", page=1)
        assert result.listings
        detail = await client.get_listing(result.listings[0].listing_id)
    finally:
        await client.aclose()
    assert detail.listing_id == result.listings[0].listing_id
    assert detail.title
