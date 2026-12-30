# kleinanzeigen-mcp

MCP server for [kleinanzeigen.de](https://www.kleinanzeigen.de) — search
listings and fetch full ad details, exposed over HTTP (Streamable HTTP) so
any coding agent can use it.

No browser automation: the site is server-rendered, so the server fetches
plain HTML with `httpx` and parses it with `selectolax`.

## Tools

### `search_listings`

```json
{
  "query": "iPhone 15",
  "location": "10115",        // PLZ or city, omit for Germany-wide
  "radius_km": 25,
  "category_id": 173,         // e.g. 173 Smartphones, 161 Elektronik
  "price_min": 300,
  "price_max": 500,
  "condition": "like_new",    // new | new_with_tag | like_new | ok | alright | defect
  "seller_type": "private",   // private | commercial
  "shipping": "shipping_possible", // shipping_possible | pickup_only
  "buy_now": false,
  "ad_type": "offer",         // offer | wanted
  "sort": "relevance",        // relevance | newest | price_asc | price_desc
  "page": 1
}
```

Returns structured JSON: `listings[]` (id, title, url, price, location,
posted date, snippet, image, badges), `total_count`, `page`, and the
canonical `search_url`. Prices are EUR; `price_type: "negotiable"` means
German *VB* (verhandlungsbar).

### `get_listing`

Accepts a numeric listing id (`"3598706673"`) or a full listing URL.
Returns title, price, location, category, full description, attributes,
all image URLs, and badges.

## Run

```bash
# Local (Python 3.12+, uv)
uv run kleinanzeigen-mcp          # listens on http://0.0.0.0:8000/mcp
curl http://localhost:8000/healthz

# Docker
docker compose up --build
```

On a remote host without Docker Compose, use plain `docker build` / `docker run`
(and `DOCKER_HOST=ssh://<user>@<host>` if driving it over SSH), e.g. publishing
the port on loopback only:

```bash
docker build -t kleinanzeigen-mcp:0.1.0 .
docker run -d --name kleinanzeigen-mcp --restart unless-stopped \
  -p 127.0.0.1:8000:8000 kleinanzeigen-mcp:0.1.0
curl http://127.0.0.1:8000/healthz
```

Environment variables: `MCP_HOST` (default `0.0.0.0`), `MCP_PORT`
(default `8000`), `KLEINANZEIGEN_USER_AGENT` (default browser UA),
`MCP_API_KEY` (optional, see Authentication).

## Authentication

Set `MCP_API_KEY` to require an API key on all MCP requests (comma-separated
values allowed for multiple keys). Clients send it as
`Authorization: Bearer <key>` or `X-API-Key: <key>`; unauthenticated requests
get a `401`. `/healthz` is exempt. Without `MCP_API_KEY` the server runs
unauthenticated — only use that on localhost or a private network.

```bash
MCP_API_KEY=$(openssl rand -hex 32) uv run kleinanzeigen-mcp
```

## Connect a client

Streamable HTTP endpoint: `http://localhost:8000/mcp`

Example (Claude Code / pi / any MCP client):

```json
{
  "mcpServers": {
    "kleinanzeigen": {
      "type": "http",
      "url": "http://localhost:8000/mcp"
    }
  }
}
```

## Development

```bash
uv run pytest
```

## Notes / limitations (v1)

- Read-only: no login, no messaging sellers.
- Polite scraping: requests are rate-limited (~1/s) and retried on
  429/5xx. Selectors are based on the site's DOM as of Dec 2025 and may
  need updating if the site redesigns.
- `sort` price orders are applied client-side to the returned page only.
- Planned: `find_deals` / price statistics, watches.

## License

MIT — see [LICENSE](LICENSE).
