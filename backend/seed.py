"""Seed script: Nike-style catalog (illustrative INR prices), users, demo agents, 90 days of sales.
Run:  python seed.py [--reset]   (also runs automatically on first start when DB is empty)"""
import os, sys, csv, random, datetime as dt
from pathlib import Path
import openpyxl
from db import init_db, conn, q1, hash_pw, hash_key, DB_PATH

# (name, category, price INR, popularity 1-10)
CATALOG = {
 "RUN": ("Running Shoes", [("Air Zoom Pegasus 41",11995,9),("Invincible 3",15995,5),("Vomero 17",14995,6),("Pegasus Trail 5",12495,4),
          ("Revolution 7",4495,10),("Downshifter 13",5295,8),("Structure 25",11495,3),("Winflo 11",8495,6)]),
 "LIF": ("Lifestyle Shoes", [("Air Force 1 '07",9695,10),("Air Max 270",13995,7),("Dunk Low Retro",9995,9),("Air Max 90",12995,6),
          ("Court Vision Low",5695,8),("Cortez",8495,4),("Blazer Mid '77",8995,5),("Air Jordan 1 Low",9995,7)]),
 "TRN": ("Training Shoes", [("Metcon 9",13495,5),("Free Metcon 6",11995,4),("Legend Essential 3",4795,7),("Air Max Alpha Trainer 5",7495,6),
          ("Flex Control 4",3995,8),("Savaleos",8995,3)]),
 "APP": ("Apparel", [("Dri-FIT Run Division Tee",2995,8),("Dri-FIT Miler Top",2495,9),("Tech Fleece Hoodie",8995,6),("Club Fleece Joggers",4295,8),
          ("Flex Stride 5in Shorts",3295,7),("Pro Dri-FIT Tights",3995,5),("Windrunner Jacket",8495,6),("Sportswear Club Tee",1995,10)]),
 "ACC": ("Accessories", [("Brasilia 9.5 Backpack",3295,7),("Elemental Backpack",2795,6),("Everyday Cushioned Socks 3-Pack",1395,10),
          ("Heritage Crossbody Bag",1995,4),("Dri-FIT Headband",995,5),("Academy Football",2295,6),("Swoosh Cap",1795,7),("Water Bottle 710ml",1295,5)]),
}


def build_products(rng):
    rows, pop = [], {}
    for code, (cat, items) in CATALOG.items():
        for i, (name, price, p) in enumerate(items, 1):
            sku = f"NK-{code}-{i:03d}"
            stock = rng.randint(0, 140)
            if i % 5 == 0:
                stock = rng.randint(0, 6)  # force some low-stock items
            rows.append(dict(sku=sku, name=name, category=cat, brand="Nike", price=price, stock=stock, reorder_level=rng.choice([8, 10, 15, 20])))
            pop[sku] = p
    return rows, pop


def run(reset=False):
    if reset and Path(DB_PATH).exists():
        os.remove(DB_PATH)
    init_db()
    if q1("SELECT id FROM users LIMIT 1"):
        return False
    rng = random.Random(42)
    c = conn()
    for u, pw, role in [("admin", "Admin@123", "admin"), ("manager", "Manager@123", "inventory_manager"), ("analyst", "Analyst@123", "analyst")]:
        c.execute("INSERT INTO users(username,pw_hash,role) VALUES(?,?,?)", (u, hash_pw(pw), role))
    for name, key, role in [("demo-reader-agent", "agk_demo_reader_key", "agent_reader"), ("demo-inventory-agent", "agk_demo_inventory_key", "agent_inventory")]:
        c.execute("INSERT INTO agents(name,key_hash,key_prefix,role) VALUES(?,?,?,?)", (name, hash_key(key), key[:8], role))
    products, pop = build_products(rng)
    for p in products:
        c.execute("INSERT INTO products(sku,name,category,brand,price,stock,reorder_level) VALUES(:sku,:name,:category,:brand,:price,:stock,:reorder_level)", p)
    price = {p["sku"]: p["price"] for p in products}
    skus, weights = list(pop), list(pop.values())
    today, sales = dt.date.today(), []
    for d in range(90):
        day = today - dt.timedelta(days=d)
        for _ in range(rng.randint(10, 24) + (6 if day.weekday() >= 5 else 0)):
            sku = rng.choices(skus, weights)[0]
            qty = rng.choice([1, 1, 1, 2, 2, 3])
            sales.append((sku, qty, round(qty * price[sku] * rng.choice([1, 1, 0.9, 0.85]), 2), day.isoformat(), rng.choice(["online", "online", "app", "store"])))
    c.executemany("INSERT INTO sales(sku,qty,revenue,sale_date,channel) VALUES(?,?,?,?,?)", sales)
    c.commit(); c.close()
    write_samples(products, sales)
    print(f"Seeded {len(products)} products, {len(sales)} sales, 3 users, 2 demo agents")
    return True


def write_samples(products, sales):
    out = Path(__file__).resolve().parent.parent / "sample-data"
    out.mkdir(exist_ok=True)
    cols = ["sku", "name", "category", "brand", "price", "stock", "reorder_level"]
    with open(out / "inventory_sample.csv", "w", newline="") as f:
        w = csv.DictWriter(f, cols); w.writeheader(); w.writerows(products)
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "inventory"; ws.append(cols)
    for p in products[:12]:
        ws.append([p[k] for k in cols])
    ws.append(["NK-ACC-900", "Sample New Product (from xlsx)", "Accessories", "Nike", 1499, 40, 10])
    wb.save(out / "inventory_update_sample.xlsx")
    with open(out / "sales_sample.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["sku", "qty", "revenue", "sale_date", "channel"]); w.writerows(sales[:300])


if __name__ == "__main__":
    print("seeded" if run("--reset" in sys.argv) else "database already has data (use --reset)")
