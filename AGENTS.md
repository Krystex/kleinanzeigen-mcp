# AGENTS.md

MCP server for kleinanzeigen.de (German classifieds), exposing
`search_listings` and `get_listing` over Streamable HTTP (`POST /mcp`)
plus `GET /healthz`. Read-only, no login, no browser automation.

## Stack

- **Python 3.12+ with `uv`** — always use `uv run` / `uvx`, never system Python.
- **FastMCP** for the MCP server, `httpx` for HTTP, `selectolax` (lexbor
  backend) for parsing, Pydantic models in `src/kleinanzeigen_mcp/models.py`.
- **No Playwright / no headless browser.** The site is server-rendered;
  fetch plain HTML and parse it. If a selector breaks, re-inspect the live
  HTML first (`curl` with a browser User-Agent) before changing code.

## Architecture

```
src/kleinanzeigen_mcp/
  server.py   FastMCP app, tools, /healthz, entrypoint (kleinanzeigen-mcp)
  client.py   HTTP client: rate-limiting, retries, URL building
  parse.py    HTML parsing for search-result and detail pages
  models.py   Pydantic request/response models
```

Search URL strategy (verified against the live site):

1. `GET /s-suchanfrage.html?keywords=…&locationStr=…&radius=…` resolves
   location/radius server-side and 301-redirects to the canonical
   `/s-…/…/k0l…r…` URL.
2. Path filters are then inserted after `/s-` (e.g. `s-anzeige:angebote`,
   `anbieter:privat`, `versand:ja`, `direktkaufen:aktiv`) and condition
   facets appended to the `k…` segment (`+global.zustand:like_new`).
3. Prices go as `?minPrice=` / `?maxPrice=` on the *resolved* URL — sending
   them via `s-suchanfrage.html` produces a non-filtering `/s-preis::…/`
   segment. Do not "fix" this back.
4. Detail pages: `GET /s-anzeige/<numeric id>` works without a slug.

## Conventions

- Keep parsing defensive: missing elements yield `None`, never raise.
- `price_type: "negotiable"` means German *VB* (verhandlungsbar).
- Requests are rate-limited (~1/s) and retried on 429/5xx — keep this.
- API-key auth (`auth.py`, `MCP_API_KEY` env, Bearer or `X-API-Key` header,
  `/healthz` exempt) — keep it; unset means no auth (local/private use only).
- Tests: `uv run pytest`. Fixtures are minimal HTML modeled on the real
  DOM in `tests/`; mock HTTP with `httpx.MockTransport`, no live network
  in tests.
- Commit messages: Conventional Commits (`feat:`, `fix:`, `docs:`, …).

## Running

```bash
uv run kleinanzeigen-mcp        # http://0.0.0.0:8000/mcp (MCP_PORT/MCP_HOST)
docker compose up --build       # local Docker

# Remote host without compose: use plain docker, optionally over SSH.
docker build -t kleinanzeigen-mcp:0.1.0 .
docker run -d --name kleinanzeigen-mcp --restart unless-stopped \
  -p 127.0.0.1:8000:8000 kleinanzeigen-mcp:0.1.0
```

## Roadmap (not yet implemented)

- `find_deals` / price statistics (median, p25) on top of `search_listings`.
- OAuth if ever exposed publicly beyond API-key clients.
- Watches: persisted searches with dedupe and notifications.
