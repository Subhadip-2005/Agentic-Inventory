# Setup prompt & workflow: brand URL -> base store + agentic JSON site

Input: a brand URL (e.g. `https://www.allbirds.com`) and optionally an inventory file.
Output: (1) the base e-commerce data in Shopify (or this admin app) and (2) the agentic JSON version served at `/agent/v1`.

## Reusable prompt (give to a coding/ops agent such as Claude Code)
```
You are setting up an admin + agentic inventory stack for the brand at {BRAND_URL}.
Inputs: BRAND_URL, optional INVENTORY_FILE (.xlsx/.csv), SHOPIFY_STORE_DOMAIN + SHOPIFY_ADMIN_TOKEN (optional).

1. EXTRACT: fetch the brand's catalog. If {BRAND_URL}/products.json exists (Shopify), page through it with
   `python backend/scrape_shopify.py {BRAND_URL}`; otherwise read sitemap/product pages and map to the schema
   sku,name,category,brand,price,stock,reorder_level. Write sample-data/{brand}_inventory.csv. Never invent prices;
   leave unknown fields empty and report them.
2. MERGE: if INVENTORY_FILE is given, upload it via POST /api/upload/inventory (existing SKUs update, new SKUs insert).
3. BASE SITE: if Shopify credentials are set, create products with the Admin API (POST /admin/api/2024-10/products.json)
   from the CSV, one variant per SKU with inventory quantity = stock. Otherwise use this admin app as the base store.
4. AGENTIC SITE: confirm the same data is served as JSON: GET /agent/v1/catalog, /agent/v1/inventory, /agent/v1/sales/summary.
   Create one agent key per consumer with the least-privilege role (agent_reader unless it must edit stock).
5. MCP: start `MCP_TRANSPORT=http python mcp-server/server.py` and output a client config (mcp-server/mcp.json).
6. VERIFY: call catalog, low-stock, and one forbidden action (delete) with the agent key. Print product count,
   categories, and the three URLs (admin, agent JSON base, MCP). Stop and report if any step fails.
```

## Scripted version
```bash
python backend/scrape_shopify.py https://www.allbirds.com        # writes sample-data/<brand>_inventory.csv
python backend/seed.py --reset                                   # optional: reset DB to demo data
# then upload the CSV in the UI (Excel / CSV page) or:
TOKEN=$(curl -s localhost:8000/api/auth/login -H 'content-type: application/json' -d '{"username":"admin","password":"Admin@123"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
curl -X POST localhost:8000/api/upload/inventory -H "Authorization: Bearer $TOKEN" -F file=@sample-data/allbirds_inventory.csv
curl localhost:8000/agent/v1/catalog -H 'X-API-Key: agk_demo_reader_key'
```
Note: `scrape_shopify.py` works for stores that expose Shopify's public `/products.json`. Non-Shopify brands (including nike.com) need a custom extractor or a manual export.
