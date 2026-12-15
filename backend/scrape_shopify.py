"""Pull a product catalog from any Shopify storefront that exposes /products.json and write it in this app's CSV format.
Usage: python scrape_shopify.py https://www.example.com [max_pages]
Prices are as listed by the store (its own currency). Stock is not public, so a placeholder of 25 is used; upload real stock via Excel."""
import sys, csv, re
from pathlib import Path
from urllib.parse import urlparse
import httpx


def main(url, pages=8):
    base = url.rstrip("/")
    host = re.sub(r"^www\.", "", urlparse(base).netloc).split(".")[0]
    rows, seen = [], set()
    for page in range(1, pages + 1):
        r = httpx.get(f"{base}/products.json?limit=250&page={page}", timeout=30, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        items = r.json().get("products", [])
        if not items:
            break
        for p in items:
            for v in p.get("variants", [])[:1]:  # one row per product (first variant)
                sku = (v.get("sku") or f"{host[:3].upper()}-{p['id']}").upper()
                if sku in seen:
                    continue
                seen.add(sku)
                rows.append(dict(sku=sku, name=p["title"], category=p.get("product_type") or "General", brand=p.get("vendor") or host.title(),
                                 price=float(v.get("price") or 0), stock=25, reorder_level=10))
    out = Path(__file__).resolve().parent.parent / "sample-data" / f"{host}_inventory.csv"
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, ["sku", "name", "category", "brand", "price", "stock", "reorder_level"]); w.writeheader(); w.writerows(rows)
    print(f"Wrote {len(rows)} products to {out}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 8)
