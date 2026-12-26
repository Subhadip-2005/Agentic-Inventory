"""MCP server for the Stockroom inventory API.
Auth model: every tool call runs as an AGENT, so backend RBAC applies (a read-only agent cannot update stock).
 - stdio (local, e.g. Claude Desktop): the agent key comes from env AGENT_API_KEY.
 - http  (remote): each client sends its own agent key as `Authorization: Bearer <key>` or `X-API-Key`. Keys are verified
   against the backend before the MCP request is handled.
Run:  python server.py                         (stdio)
      MCP_TRANSPORT=http PORT=8001 python server.py   (streamable HTTP at /mcp)"""
import os, time, contextvars
import httpx
from mcp.server.fastmcp import FastMCP

BACKEND = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
ENV_KEY = os.getenv("AGENT_API_KEY", "")
request_key = contextvars.ContextVar("request_key", default="")

from mcp.server.transport_security import TransportSecuritySettings

# stateless_http: sessions survive restarts/sleep on free hosts. DNS-rebinding check off: the public hostname differs from localhost,
# and every request is already authenticated by AuthMiddleware below.
mcp = FastMCP("stockroom-inventory", host=os.getenv("HOST", "0.0.0.0"), port=int(os.getenv("PORT", "8001")), stateless_http=True,
              transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))


def call(method, path, **kw):
    key = request_key.get() or ENV_KEY
    if not key:
        return {"error": "No agent API key configured (set AGENT_API_KEY or send a Bearer key)."}
    try:
        r = httpx.request(method, BACKEND + path, headers={"X-API-Key": key}, timeout=75, **kw)
    except httpx.HTTPError as e:
        return {"error": f"Backend unreachable: {e}"}
    try:
        body = r.json()
    except Exception:
        body = {"raw": r.text}
    if r.status_code >= 400:
        return {"error": body.get("detail", body), "status": r.status_code}
    return body


@mcp.tool()
def list_products(category: str = "", search: str = "", limit: int = 25) -> dict:
    """List catalog products (sku, name, category, price in INR, stock, low_stock flag). Filter by category or text search."""
    return call("GET", "/agent/v1/catalog", params={"category": category or None, "q": search or None, "limit": limit})


@mcp.tool()
def get_product(sku: str) -> dict:
    """Get one product by SKU, e.g. NK-RUN-001."""
    return call("GET", f"/agent/v1/products/{sku}")


@mcp.tool()
def low_stock_report() -> dict:
    """List products at or below their reorder level."""
    return call("GET", "/agent/v1/inventory", params={"low_stock": "true"})


@mcp.tool()
def update_stock(sku: str, stock: int | None = None, delta: int | None = None) -> dict:
    """Set absolute stock (`stock`) or change it relatively (`delta`, negative to reduce). Needs the agent_inventory role."""
    body = {k: v for k, v in {"stock": stock, "delta": delta}.items() if v is not None}
    return call("PATCH", f"/agent/v1/inventory/{sku}", json=body)


@mcp.tool()
def sales_summary(days: int = 30) -> dict:
    """Revenue, units, orders, revenue by category and top products for the last N days."""
    return call("GET", "/agent/v1/sales/summary", params={"days": days})


@mcp.tool()
def dashboard_data(name: str = "overview", days: int = 30) -> dict:
    """Dashboard data as JSON. name: overview | daily_revenue | sales_by_category | top_products | low_stock | inventory_value."""
    return call("GET", f"/agent/v1/dashboard/{name}", params={"days": days})


@mcp.tool()
def create_product(sku: str, name: str, price: float, category: str = "General", stock: int = 0, reorder_level: int = 10) -> dict:
    """Create a product. Needs the agent_inventory role."""
    return call("POST", "/api/products", json={"sku": sku, "name": name, "price": price, "category": category, "stock": stock, "reorder_level": reorder_level})


@mcp.tool()
def delete_product(sku: str) -> dict:
    """Delete a product. Agents cannot do this (admin only), so expect a 403. Included to show RBAC enforcement."""
    return call("DELETE", f"/api/products/{sku}")


@mcp.tool()
def run_prompt(prompt: str) -> dict:
    """Run a natural-language admin prompt (e.g. 'show low stock products', 'set stock of NK-RUN-001 to 40'). Backend RBAC still applies."""
    return call("POST", "/api/prompt", json={"prompt": prompt})


# ---------------- remote HTTP transport with auth middleware ----------------
_cache = {}


async def valid_key(key):
    if _cache.get(key, 0) > time.time():
        return True
    async with httpx.AsyncClient(timeout=75) as c:
        r = await c.post(f"{BACKEND}/agent/v1/login", json={"api_key": key})
    if r.status_code == 200:
        _cache[key] = time.time() + 60
        return True
    return False


class AuthMiddleware:
    def __init__(self, app): self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        h = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        key = h.get("x-api-key") or (h.get("authorization", "")[7:] if h.get("authorization", "").lower().startswith("bearer ") else "")
        if scope["path"] == "/health":
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json"), (b"content-length", b"15")]})
            return await send({"type": "http.response.body", "body": b'{"status":"ok"}\n'[:15]})
        if not key or not await valid_key(key):
            body = b'{"error":"Unauthorized: send a valid agent key as Authorization: Bearer <key>"}'
            await send({"type": "http.response.start", "status": 401, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
            return await send({"type": "http.response.body", "body": body})
        tok = request_key.set(key)
        try:
            await self.app(scope, receive, send)
        finally:
            request_key.reset(tok)


if __name__ == "__main__":
    if os.getenv("MCP_TRANSPORT", "stdio") == "http":
        import uvicorn
        uvicorn.run(AuthMiddleware(mcp.streamable_http_app()), host=os.getenv("HOST", "0.0.0.0"), port=int(os.getenv("PORT", "8001")))
    else:
        mcp.run()
