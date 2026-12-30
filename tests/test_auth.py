from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from kleinanzeigen_mcp.auth import ApiKeyMiddleware, load_api_keys


def _make_client(keys=("secret123",)):
    async def ok(_request):
        return PlainTextResponse("ok")

    from starlette.middleware import Middleware

    app = Starlette(
        routes=[Route("/mcp", ok), Route("/healthz", ok)],
        middleware=[Middleware(ApiKeyMiddleware, api_keys=keys)],
    )
    return TestClient(app, raise_server_exceptions=False)


def test_load_api_keys():
    assert load_api_keys({"MCP_API_KEY": " a, b ,c "}) == ["a", "b", "c"]
    assert load_api_keys({}) == []


def test_no_key_is_rejected():
    assert _make_client().get("/mcp").status_code == 401


def test_wrong_key_is_rejected():
    assert _make_client().get("/mcp", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert _make_client().get("/mcp", headers={"X-API-Key": "wrong"}).status_code == 401


def test_bearer_key_accepted():
    assert _make_client().get("/mcp", headers={"Authorization": "Bearer secret123"}).status_code == 200


def test_x_api_key_accepted():
    assert _make_client().get("/mcp", headers={"X-API-Key": "secret123"}).status_code == 200


def test_healthz_exempt():
    assert _make_client().get("/healthz").status_code == 200


def test_multiple_keys():
    client = _make_client(keys=("first", "second"))
    assert client.get("/mcp", headers={"X-API-Key": "second"}).status_code == 200
