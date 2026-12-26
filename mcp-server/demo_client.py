"""Demo MCP client: connects to the hosted (or local) MCP server with an agent key, lists tools and runs sample calls.
Usage:  python mcp-server/demo_client.py [--url https://stockroom-mcp.onrender.com/mcp] [--key agk_demo_inventory_key]
Try --key agk_demo_reader_key to see read-only RBAC (update_stock is refused)."""
import argparse, asyncio, json
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

p = argparse.ArgumentParser()
p.add_argument("--url", default="https://stockroom-mcp.onrender.com/mcp")
p.add_argument("--key", default="agk_demo_inventory_key")
a = p.parse_args()


def show(title, result):
    text = result.content[0].text if result.content else ""
    try:
        body = json.loads(text)
        text = json.dumps(body, indent=2)
    except Exception:
        pass
    print(f"\n=== {title} ===\n{text[:900]}{' ...' if len(text) > 900 else ''}")


async def main():
    print(f"Connecting to {a.url} as key {a.key[:12]}...")
    async with streamablehttp_client(a.url, headers={"Authorization": f"Bearer {a.key}"}, timeout=90) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = (await s.list_tools()).tools
            print(f"\nConnected. {len(tools)} tools:")
            for t in tools:
                print(f"  - {t.name}: {(t.description or '').splitlines()[0]}")
            show("low_stock_report", await s.call_tool("low_stock_report", {}))
            show("update_stock NK-RUN-001 +5", await s.call_tool("update_stock", {"sku": "NK-RUN-001", "delta": 5}))
            show("delete_product NK-RUN-001 (should be refused)", await s.call_tool("delete_product", {"sku": "NK-RUN-001"}))

asyncio.run(main())
