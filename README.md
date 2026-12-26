# Stockroom: Agentic E-Commerce Admin & Inventory

Admin-only inventory system for a D2C brand (sample catalog: Nike, 38 products, 90 days of sales), with a prompt interface,
an agent-ready JSON API, agent authentication and an MCP server. No storefront.

**Stack:** FastAPI + SQLite (backend), plain HTML/JS admin UI served by the backend (no build step), MCP Python SDK (FastMCP).

| Part | Where |
|---|---|
| Admin UI | `frontend/` (served at `/`) |
| Backend, DB, auth, Excel, prompt layer, agent JSON | `backend/` |
| MCP server + client config | `mcp-server/` (`mcp.json`) |
| Sample files to upload | `sample-data/` |
| Architecture, auth/RBAC, setup prompt | `docs/` |

## Live links
* Admin app: https://agentic-inventory-einq.onrender.com
* Agentic JSON base URL: https://agentic-inventory-einq.onrender.com/agent/v1
* API docs (Swagger): https://agentic-inventory-einq.onrender.com/docs
* MCP server (Streamable HTTP): https://stockroom-mcp.onrender.com/mcp
  Auth: `Authorization: Bearer <agent API key>`

> Free hosting: after idle, the first request can take ~50s while the services wake up.

### Try the hosted MCP server
```bash
pip install -r mcp-server/requirements.txt
python mcp-server/demo_client.py                            # inventory agent: lists tools, updates stock, delete is refused (403)
python mcp-server/demo_client.py --key agk_demo_reader_key  # read-only agent: update and delete are refused
```

## Run locally (3 commands)
```bash
pip install -r backend/requirements.txt -r mcp-server/requirements.txt
cd backend && uvicorn main:app --port 8000          # first start creates and seeds the database
# open http://localhost:8000
```
MCP server (second terminal, from repo root):
```bash
python mcp-server/server.py                                           # stdio, uses AGENT_API_KEY env
MCP_TRANSPORT=http PORT=8001 python mcp-server/server.py              # remote style: http://localhost:8001/mcp
```
Copy `.env.example` to `.env` for custom settings. Reset demo data: `cd backend && python seed.py --reset`.

## Test credentials (demo data)
| Who | Login | Can do |
|---|---|---|
| Admin | `admin` / `Admin@123` | everything |
| Inventory manager | `manager` / `Manager@123` | create/update products, upload/download, no delete, no user mgmt |
| Analyst | `analyst` / `Analyst@123` | read, dashboards, download |
| Agent (read only) | `agk_demo_reader_key` | read catalog, inventory, sales |
| Agent (inventory) | `agk_demo_inventory_key` | read + update/create products, no delete |

Change or delete these before any real deployment.

## Try it
**Prompt console** (Prompt console page, or `POST /api/prompt`):
* `show low stock products`, `show running shoes under 6000`, `how many apparel products`
* `add product Air Zoom Demo sku NK-RUN-099 price 9999 stock 30 category Running Shoes`
* `set stock of NK-RUN-099 to 50`, `restock NK-RUN-099 by 20`, `set price of NK-RUN-099 to 8999`, `delete sku NK-RUN-099` (asks to confirm)
* `dashboard of sales by category last 30 days`, `top selling products`, `show low stock dashboard`, `daily revenue trend last 14 days`
* `download inventory as xlsx`, `download sales as csv`, `upload inventory`
* Log in as analyst and try `delete sku NK-RUN-001` to see RBAC return 403.

Set `ANTHROPIC_API_KEY` to let an LLM parse prompts; without it the built-in rule parser handles the examples above.

**Excel:** Excel / CSV page. Upload `sample-data/inventory_update_sample.xlsx` (updates 12 SKUs, adds 1) or `sample-data/sales_sample.csv`.

**Agent JSON (curl):**
```bash
curl localhost:8000/agent/v1/                                             # manifest, no auth
curl localhost:8000/agent/v1/catalog?limit=3 -H 'X-API-Key: agk_demo_reader_key'
curl localhost:8000/agent/v1/inventory?low_stock=true -H 'X-API-Key: agk_demo_reader_key'
curl localhost:8000/agent/v1/sales/summary?days=30 -H 'X-API-Key: agk_demo_reader_key'
curl -X PATCH localhost:8000/agent/v1/inventory/NK-RUN-001 -H 'X-API-Key: agk_demo_inventory_key' -H 'content-type: application/json' -d '{"delta":5}'
curl -X PATCH localhost:8000/agent/v1/inventory/NK-RUN-001 -H 'X-API-Key: agk_demo_reader_key' -H 'content-type: application/json' -d '{"delta":5}'   # 403
curl -X POST localhost:8000/agent/v1/login -H 'content-type: application/json' -d '{"api_key":"agk_demo_reader_key"}'                                   # JWT
```
**MCP tools:** `list_products, get_product, low_stock_report, update_stock, sales_summary, dashboard_data, create_product, delete_product (403 by design), run_prompt`.
Add `mcp-server/mcp.json` to Claude Desktop (or any MCP client), then ask "which products are low on stock?"

## Deploy
Any host that runs Python or Docker (Render, Railway, Fly): `Dockerfile` serves UI + API on `$PORT`. Set `JWT_SECRET`, mount a volume at `/data` for SQLite.
Run the MCP server as a second service with `MCP_TRANSPORT=http`, `BACKEND_URL=<backend url>`.

## Notes and limits
* The catalog is an illustrative Nike-style dataset (names modelled on public lines, prices in INR, stock and sales generated by `seed.py`). It is not scraped from nike.com. `backend/scrape_shopify.py` pulls real catalogs from Shopify-based brands.
* No Shopify push is implemented; `docs/setup-prompt.md` describes that step for an agent to run.
* SQLite and an in-process rule parser keep this simple. For production use Postgres, rate limiting, and HTTPS.
