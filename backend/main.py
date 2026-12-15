"""Agentic E-Commerce Admin & Inventory API  (FastAPI + SQLite)
Human auth (JWT + RBAC) | Agent auth (API key -> JWT, RBAC) | Excel/CSV | Prompt CRUD & dashboards | Agent JSON API"""
import os, io, csv, datetime as dt
from pathlib import Path
from typing import Optional
import jwt, openpyxl
from fastapi import FastAPI, Depends, HTTPException, UploadFile, File, Header, Query, APIRouter
from fastapi.responses import StreamingResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from db import q, q1, x, conn, init_db, check_pw, hash_pw, hash_key
import prompt_engine
import secrets

ROOT = Path(__file__).resolve().parent.parent
JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me-please-use-32-bytes-min")
JWT_TTL_MIN = int(os.getenv("JWT_TTL_MIN", "120"))
AGENT_TTL_MIN = int(os.getenv("AGENT_TTL_MIN", "30"))

# ---------------------------------------------------------------- RBAC
PERMS = {
    "admin": {"products:read", "products:write", "products:delete", "sales:read", "upload", "download", "prompt",
              "users:manage", "agents:manage", "audit:read"},
    "inventory_manager": {"products:read", "products:write", "sales:read", "upload", "download", "prompt"},
    "analyst": {"products:read", "sales:read", "download", "prompt"},
    "agent_reader": {"products:read", "sales:read"},
    "agent_inventory": {"products:read", "products:write", "sales:read", "prompt"},
}
HUMAN_ROLES = ["admin", "inventory_manager", "analyst"]
AGENT_ROLES = ["agent_reader", "agent_inventory"]

app = FastAPI(title="Agentic Inventory API", version="1.0.0",
              description="Admin API (/api), agent JSON API (/agent/v1). Authorize with Bearer JWT or X-API-Key.")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "*").split(","), allow_methods=["*"], allow_headers=["*"])


@app.on_event("startup")
def startup():
    init_db()
    if os.getenv("AUTO_SEED", "1") == "1":
        import seed
        seed.run()


def make_token(sub, typ, role, name, minutes):
    now = dt.datetime.now(dt.timezone.utc)
    return jwt.encode({"sub": str(sub), "typ": typ, "role": role, "name": name, "iat": now,
                       "exp": now + dt.timedelta(minutes=minutes)}, JWT_SECRET, algorithm="HS256")


def mk_principal(id_, typ, role, name):
    return {"id": id_, "type": typ, "role": role, "name": name, "perms": PERMS.get(role, set())}


def principal(authorization: Optional[str] = Header(None), x_api_key: Optional[str] = Header(None)):
    if x_api_key:
        a = q1("SELECT * FROM agents WHERE key_hash=? AND active=1", (hash_key(x_api_key),))
        if not a:
            raise HTTPException(401, "Invalid or revoked API key")
        x("UPDATE agents SET last_used=CURRENT_TIMESTAMP WHERE id=?", (a["id"],))
        return mk_principal(a["id"], "agent", a["role"], a["name"])
    if authorization and authorization.lower().startswith("bearer "):
        try:
            d = jwt.decode(authorization[7:], JWT_SECRET, algorithms=["HS256"])
        except jwt.PyJWTError:
            raise HTTPException(401, "Invalid or expired token")
        if d["typ"] == "agent":
            a = q1("SELECT * FROM agents WHERE id=? AND active=1", (int(d["sub"]),))
            if not a: raise HTTPException(401, "Agent disabled")
            return mk_principal(a["id"], "agent", a["role"], a["name"])
        u = q1("SELECT * FROM users WHERE id=?", (int(d["sub"]),))
        if not u: raise HTTPException(401, "User no longer exists")
        return mk_principal(u["id"], "human", u["role"], u["username"])
    raise HTTPException(401, "Authentication required (Bearer token or X-API-Key)")


def require(*perms):
    def dep(p=Depends(principal)):
        for perm in perms:
            if perm not in p["perms"]:
                raise HTTPException(403, f"Forbidden: role '{p['role']}' lacks permission '{perm}'")
        return p
    return dep


def audit(p, action, detail=""):
    x("INSERT INTO audit_log(actor,actor_type,action,detail) VALUES(?,?,?,?)", (p["name"], p["type"], action, str(detail)[:300]))


# ---------------------------------------------------------------- models
class Login(BaseModel):
    username: str
    password: str


class AgentLogin(BaseModel):
    api_key: str


class ProductIn(BaseModel):
    sku: str = Field(min_length=2)
    name: str = Field(min_length=1)
    category: str = "General"
    brand: str = "Nike"
    price: float = Field(ge=0)
    stock: int = Field(0, ge=0)
    reorder_level: int = Field(10, ge=0)


class ProductPatch(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    brand: Optional[str] = None
    price: Optional[float] = Field(None, ge=0)
    stock: Optional[int] = Field(None, ge=0)
    reorder_level: Optional[int] = Field(None, ge=0)
    delta: Optional[int] = None  # relative stock change


class StockPatch(BaseModel):
    stock: Optional[int] = Field(None, ge=0)
    delta: Optional[int] = None


class PromptIn(BaseModel):
    prompt: str
    confirm: bool = False


class AgentIn(BaseModel):
    name: str
    role: str = "agent_reader"


class UserIn(BaseModel):
    username: str
    password: str = Field(min_length=6)
    role: str = "analyst"


# ---------------------------------------------------------------- product logic
def pdict(r):
    r["low_stock"] = r["stock"] <= r["reorder_level"]
    return r


def find_products(category=None, text=None, low=False, max_price=None, min_price=None, limit=500):
    w, a = [], []
    if category: w.append("lower(category)=lower(?)"); a.append(category)
    if text: w.append("(lower(name) LIKE ? OR lower(sku) LIKE ?)"); a += [f"%{text.lower()}%"] * 2
    if low: w.append("stock<=reorder_level")
    if max_price is not None: w.append("price<=?"); a.append(max_price)
    if min_price is not None: w.append("price>=?"); a.append(min_price)
    sql = "SELECT * FROM products" + (" WHERE " + " AND ".join(w) if w else "") + " ORDER BY category, name LIMIT ?"
    return [pdict(r) for r in q(sql, (*a, limit))]


def get_product(sku):
    r = q1("SELECT * FROM products WHERE sku=?", (sku.upper(),))
    if not r: raise HTTPException(404, f"Product {sku.upper()} not found")
    return pdict(r)


def create_product(d: dict, p):
    d["sku"] = d["sku"].upper()
    if q1("SELECT id FROM products WHERE sku=?", (d["sku"],)):
        raise HTTPException(409, f"SKU {d['sku']} already exists")
    x("INSERT INTO products(sku,name,category,brand,price,stock,reorder_level) VALUES(:sku,:name,:category,:brand,:price,:stock,:reorder_level)", d)
    audit(p, "product.create", d["sku"])
    return get_product(d["sku"])


def update_product(sku, fields: dict, delta, p):
    cur = get_product(sku)
    fields = {k: v for k, v in fields.items() if v is not None and k in ("name", "category", "brand", "price", "stock", "reorder_level")}
    if delta is not None:
        fields["stock"] = cur["stock"] + delta
    if fields.get("stock", 0) < 0:
        raise HTTPException(400, f"Stock cannot go below zero (current {cur['stock']})")
    if not fields:
        raise HTTPException(400, "Nothing to update")
    x(f"UPDATE products SET {', '.join(k + '=?' for k in fields)}, updated_at=CURRENT_TIMESTAMP WHERE sku=?", (*fields.values(), cur["sku"]))
    audit(p, "product.update", f"{cur['sku']} {fields}")
    return get_product(cur["sku"])


def delete_product(sku, p):
    get_product(sku)
    x("DELETE FROM products WHERE sku=?", (sku.upper(),))
    audit(p, "product.delete", sku.upper())


# ---------------------------------------------------------------- dashboards
def since(days): return (dt.date.today() - dt.timedelta(days=days)).isoformat()


def chart(kind, title, rows, unit=""):
    return {"type": kind, "title": title, "unit": unit, "labels": [str(r["k"]) for r in rows], "values": [round(r["v"] or 0, 2) for r in rows]}


def build_dashboard(name, days=30):
    s = since(days)
    daily = lambda: chart("line", f"Daily revenue, last {days} days", q("SELECT sale_date k, SUM(revenue) v FROM sales WHERE sale_date>=? GROUP BY k ORDER BY k", (s,)), "₹")
    bycat = lambda: chart("bar", f"Revenue by category, last {days} days", q("SELECT p.category k, SUM(s.revenue) v FROM sales s JOIN products p ON p.sku=s.sku WHERE s.sale_date>=? GROUP BY k ORDER BY v DESC", (s,)), "₹")
    top = lambda: chart("bar", f"Top products by units sold, last {days} days", q("SELECT p.name k, SUM(s.qty) v FROM sales s JOIN products p ON p.sku=s.sku WHERE s.sale_date>=? GROUP BY s.sku ORDER BY v DESC LIMIT 8", (s,)), "units")
    low = lambda: chart("bar", "Lowest stock (at or below reorder level)", q("SELECT name k, stock v FROM products WHERE stock<=reorder_level ORDER BY stock, name LIMIT 10"), "units")
    invv = lambda: chart("bar", "Inventory value by category", q("SELECT category k, SUM(price*stock) v FROM products GROUP BY k ORDER BY v DESC"), "₹")
    if name == "overview":
        k = q1("SELECT COUNT(*) skus, COALESCE(SUM(stock),0) units, COALESCE(SUM(price*stock),0) val, COALESCE(SUM(stock<=reorder_level),0) low FROM products")
        sl = q1("SELECT COALESCE(SUM(revenue),0) rev, COALESCE(SUM(qty),0) qty FROM sales WHERE sale_date>=?", (s,))
        return {"title": "Store overview", "days": days, "kpis": [
            {"label": f"Revenue, {days}d", "value": round(sl["rev"]), "unit": "₹"}, {"label": f"Units sold, {days}d", "value": sl["qty"]},
            {"label": "Inventory value", "value": round(k["val"]), "unit": "₹"}, {"label": "Units in stock", "value": k["units"]},
            {"label": "Products", "value": k["skus"]}, {"label": "Low stock", "value": k["low"], "alert": k["low"] > 0}],
            "charts": [daily(), bycat(), top(), low()]}
    charts = {"daily_revenue": daily, "sales_by_category": bycat, "top_products": top, "low_stock": low, "inventory_value": invv}
    if name not in charts: raise HTTPException(404, f"Unknown dashboard '{name}'. Options: overview, {', '.join(charts)}")
    c = charts[name]()
    return {"title": c["title"], "days": days, "kpis": [], "charts": [c]}


# ---------------------------------------------------------------- files
INV_COLS = ["sku", "name", "category", "brand", "price", "stock", "reorder_level"]
SALE_COLS = ["sku", "qty", "revenue", "sale_date", "channel"]
ALIASES = {"product": "name", "product_name": "name", "title": "name", "mrp": "price", "quantity": "stock", "qty_in_stock": "stock",
           "units": "qty", "quantity_sold": "qty", "date": "sale_date", "order_date": "sale_date", "amount": "revenue", "total": "revenue",
           "reorder": "reorder_level", "item": "name", "sku_id": "sku"}


def table_rows(kind):
    if kind == "inventory": return INV_COLS, q(f"SELECT {','.join(INV_COLS)} FROM products ORDER BY sku")
    if kind == "sales": return SALE_COLS, q(f"SELECT {','.join(SALE_COLS)} FROM sales ORDER BY sale_date DESC, id DESC")
    raise HTTPException(404, "kind must be 'inventory' or 'sales'")


def make_file(kind, fmt):
    cols, rows = table_rows(kind)
    stamp = dt.date.today().isoformat()
    if fmt == "csv":
        b = io.StringIO(); w = csv.writer(b); w.writerow(cols); w.writerows([[r[c] for c in cols] for r in rows])
        return b.getvalue().encode(), "text/csv", f"{kind}_{stamp}.csv"
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = kind; ws.append(cols)
    for r in rows: ws.append([r[c] for c in cols])
    for col in ws.columns: ws.column_dimensions[col[0].column_letter].width = 18
    b = io.BytesIO(); wb.save(b)
    return b.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", f"{kind}_{stamp}.xlsx"


def read_upload(f: UploadFile, raw: bytes):
    name = (f.filename or "").lower()
    if name.endswith(".xlsx"):
        ws = openpyxl.load_workbook(io.BytesIO(raw), data_only=True).active
        data = list(ws.iter_rows(values_only=True))
    elif name.endswith(".csv"):
        data = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    else:
        raise HTTPException(400, "Upload a .xlsx or .csv file")
    if not data: raise HTTPException(400, "File is empty")
    head = [ALIASES.get(str(h).strip().lower().replace(" ", "_"), str(h).strip().lower().replace(" ", "_")) if h is not None else "" for h in data[0]]
    return [dict(zip(head, r)) for r in data[1:] if any(v not in (None, "") for v in r)]


def import_inventory(rows, p):
    c = conn(); ins = upd = 0; errs = []
    try:
        for i, r in enumerate(rows, 2):
            try:
                sku = str(r.get("sku") or "").strip().upper()
                if not sku: raise ValueError("missing sku")
                ex = c.execute("SELECT * FROM products WHERE sku=?", (sku,)).fetchone()
                vals = {"name": r.get("name"), "category": r.get("category"), "brand": r.get("brand"),
                        "price": float(r["price"]) if r.get("price") not in (None, "") else None,
                        "stock": int(float(r["stock"])) if r.get("stock") not in (None, "") else None,
                        "reorder_level": int(float(r["reorder_level"])) if r.get("reorder_level") not in (None, "") else None}
                if (vals["price"] is not None and vals["price"] < 0) or (vals["stock"] is not None and vals["stock"] < 0):
                    raise ValueError("negative price/stock")
                if ex:
                    v = {k: val for k, val in vals.items() if val is not None}
                    if v:
                        c.execute(f"UPDATE products SET {', '.join(k + '=?' for k in v)}, updated_at=CURRENT_TIMESTAMP WHERE sku=?", (*v.values(), sku))
                    upd += 1
                else:
                    if not vals["name"] or vals["price"] is None: raise ValueError("new SKU needs name and price")
                    c.execute("INSERT INTO products(sku,name,category,brand,price,stock,reorder_level) VALUES(?,?,?,?,?,?,?)",
                              (sku, vals["name"], vals["category"] or "General", vals["brand"] or "Nike", vals["price"], vals["stock"] or 0, vals["reorder_level"] if vals["reorder_level"] is not None else 10))
                    ins += 1
            except Exception as e:
                errs.append(f"row {i}: {e}")
        c.commit()
    finally:
        c.close()
    audit(p, "upload.inventory", f"{ins} inserted, {upd} updated, {len(errs)} errors")
    return {"inserted": ins, "updated": upd, "errors": errs[:20], "error_count": len(errs)}


def import_sales(rows, p):
    c = conn(); n = 0; errs = []
    try:
        for i, r in enumerate(rows, 2):
            try:
                sku = str(r.get("sku") or "").strip().upper()
                pr = c.execute("SELECT price FROM products WHERE sku=?", (sku,)).fetchone()
                if not pr: raise ValueError(f"unknown sku '{sku}'")
                qty = int(float(r.get("qty")))
                if qty <= 0: raise ValueError("qty must be > 0")
                d = r.get("sale_date")
                d = d.date().isoformat() if hasattr(d, "date") else str(d)[:10]
                dt.date.fromisoformat(d)
                rev = float(r["revenue"]) if r.get("revenue") not in (None, "") else qty * pr["price"]
                c.execute("INSERT INTO sales(sku,qty,revenue,sale_date,channel) VALUES(?,?,?,?,?)", (sku, qty, rev, d, r.get("channel") or "online"))
                n += 1
            except Exception as e:
                errs.append(f"row {i}: {e}")
        c.commit()
    finally:
        c.close()
    audit(p, "upload.sales", f"{n} rows, {len(errs)} errors")
    return {"inserted": n, "updated": 0, "errors": errs[:20], "error_count": len(errs)}


# ---------------------------------------------------------------- auth + human API
api = APIRouter(prefix="/api")


@api.post("/auth/login")
def login(b: Login):
    u = q1("SELECT * FROM users WHERE username=?", (b.username,))
    if not u or not check_pw(b.password, u["pw_hash"]):
        raise HTTPException(401, "Wrong username or password")
    return {"access_token": make_token(u["id"], "human", u["role"], u["username"], JWT_TTL_MIN), "token_type": "bearer",
            "expires_in": JWT_TTL_MIN * 60, "role": u["role"]}


@api.get("/me")
def me(p=Depends(principal)):
    return {"name": p["name"], "type": p["type"], "role": p["role"], "permissions": sorted(p["perms"])}


@api.get("/products")
def products(category: Optional[str] = None, q: Optional[str] = None, low_stock: bool = False, limit: int = Query(500, le=2000), p=Depends(require("products:read"))):
    data = find_products(category, q, low_stock, limit=limit)
    return {"data": data, "count": len(data), "categories": [r["category"] for r in globals()["q"]("SELECT DISTINCT category FROM products ORDER BY 1")]}


@api.get("/products/{sku}")
def product(sku: str, p=Depends(require("products:read"))): return get_product(sku)


@api.post("/products", status_code=201)
def product_create(b: ProductIn, p=Depends(require("products:write"))): return create_product(b.model_dump(), p)


@api.patch("/products/{sku}")
def product_update(sku: str, b: ProductPatch, p=Depends(require("products:write"))):
    d = b.model_dump(); delta = d.pop("delta")
    return update_product(sku, d, delta, p)


@api.delete("/products/{sku}")
def product_delete(sku: str, p=Depends(require("products:delete"))):
    delete_product(sku, p); return {"deleted": sku.upper()}


@api.get("/sales")
def sales(limit: int = Query(100, le=1000), p=Depends(require("sales:read"))):
    return {"data": globals()["q"]("SELECT * FROM sales ORDER BY sale_date DESC, id DESC LIMIT ?", (limit,))}


@api.post("/upload/{kind}")
async def upload(kind: str, file: UploadFile = File(...), p=Depends(require("upload"))):
    rows = read_upload(file, await file.read())
    if kind == "inventory": return import_inventory(rows, p)
    if kind == "sales": return import_sales(rows, p)
    raise HTTPException(404, "kind must be 'inventory' or 'sales'")


@api.get("/download/{kind}")
def download(kind: str, format: str = "xlsx", p=Depends(require("download"))):
    if format not in ("xlsx", "csv"): raise HTTPException(400, "format must be xlsx or csv")
    body, mime, fname = make_file(kind, format)
    audit(p, "download", fname)
    return Response(body, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@api.get("/dashboard/{name}")
def dashboard(name: str, days: int = Query(30, ge=1, le=365), p=Depends(require("sales:read", "products:read"))):
    return build_dashboard(name, days)


@api.get("/agents")
def agents_list(p=Depends(require("agents:manage"))):
    return {"data": q("SELECT id,name,key_prefix,role,active,created_at,last_used FROM agents ORDER BY id")}


@api.post("/agents", status_code=201)
def agents_create(b: AgentIn, p=Depends(require("agents:manage"))):
    if b.role not in AGENT_ROLES: raise HTTPException(400, f"role must be one of {AGENT_ROLES}")
    key = "agk_" + secrets.token_urlsafe(24)
    x("INSERT INTO agents(name,key_hash,key_prefix,role) VALUES(?,?,?,?)", (b.name, hash_key(key), key[:8], b.role))
    audit(p, "agent.create", f"{b.name} ({b.role})")
    return {"name": b.name, "role": b.role, "api_key": key, "note": "Store this key now. It is not shown again."}


@api.delete("/agents/{agent_id}")
def agents_revoke(agent_id: int, p=Depends(require("agents:manage"))):
    x("UPDATE agents SET active=0 WHERE id=?", (agent_id,)); audit(p, "agent.revoke", agent_id)
    return {"revoked": agent_id}


@api.get("/users")
def users_list(p=Depends(require("users:manage"))):
    return {"data": q("SELECT id,username,role,created_at FROM users ORDER BY id")}


@api.post("/users", status_code=201)
def users_create(b: UserIn, p=Depends(require("users:manage"))):
    if b.role not in HUMAN_ROLES: raise HTTPException(400, f"role must be one of {HUMAN_ROLES}")
    if q1("SELECT id FROM users WHERE username=?", (b.username,)): raise HTTPException(409, "Username taken")
    x("INSERT INTO users(username,pw_hash,role) VALUES(?,?,?)", (b.username, hash_pw(b.password), b.role)); audit(p, "user.create", b.username)
    return {"username": b.username, "role": b.role}


@api.get("/audit")
def audit_list(p=Depends(require("audit:read"))):
    return {"data": q("SELECT * FROM audit_log ORDER BY id DESC LIMIT 100")}


# ---------------------------------------------------------------- prompt layer
def table(cols, rows): return {"columns": cols, "rows": rows}


def need(p, perm):
    if perm not in p["perms"]:
        raise HTTPException(403, f"Forbidden: role '{p['role']}' lacks permission '{perm}' needed for this prompt")


@api.post("/prompt")
def prompt(b: PromptIn, p=Depends(require("prompt"))):
    cats = [r["category"] for r in q("SELECT DISTINCT category FROM products")]
    it = prompt_engine.parse(b.prompt, cats)
    if not it:
        return {"ok": False, "message": "I couldn't map that to an action. Try: \"show low stock products\", \"add product Air Zoom Test sku NK-RUN-099 price 9999 stock 30 category Running Shoes\", "
                "\"set stock of NK-RUN-001 to 50\", \"delete sku NK-RUN-099\", \"dashboard of sales by category last 30 days\", \"download inventory as xlsx\"."}
    k = it["intent"]; audit(p, "prompt", f"{k}: {b.prompt}")
    out = {"ok": True, "intent": k}
    f = it.get("fields") or {}
    if k == "read":
        need(p, "sales:read" if it.get("target") == "sales" else "products:read")
        if it.get("target") == "sales":
            rows = q("SELECT sku,qty,revenue,sale_date,channel FROM sales WHERE sale_date>=? ORDER BY sale_date DESC, id DESC LIMIT 50", (since(it.get("days") or 30),))
            return {**out, "message": f"Latest {len(rows)} sales (last {it.get('days') or 30} days).", "table": table(["sku", "qty", "revenue", "sale_date", "channel"], [list(r.values()) for r in rows])}
        flt = it.get("filters") or {}
        if it.get("sku"):
            rows = [get_product(it["sku"])]
        else:
            rows = find_products(flt.get("category"), flt.get("q"), bool(flt.get("low_stock")), flt.get("max_price"), flt.get("min_price"))
        if it.get("count_only"):
            return {**out, "message": f"{len(rows)} product(s) match."}
        cols = ["sku", "name", "category", "price", "stock", "reorder_level"]
        return {**out, "message": f"{len(rows)} product(s) found.", "table": table(cols, [[r[c] for c in cols] for r in rows])}
    if k == "create":
        need(p, "products:write")
        missing = [m for m in ("name", "price") if f.get(m) in (None, "")]
        if missing:
            return {"ok": False, "message": f"Missing {', '.join(missing)}. Example: add product Air Zoom Test price 9999 stock 30 category Running Shoes"}
        sku = it.get("sku") or "NK-NEW-" + secrets.token_hex(2).upper()
        r = create_product({"sku": sku, "name": f["name"], "category": f.get("category") or "General", "brand": "Nike", "price": float(f["price"]),
                            "stock": int(f.get("stock") or 0), "reorder_level": int(f.get("reorder_level") or 10)}, p)
        cols = ["sku", "name", "category", "price", "stock"]
        return {**out, "message": f"Created {r['sku']}.", "table": table(cols, [[r[c] for c in cols]])}
    if k == "update":
        need(p, "products:write")
        if not it.get("sku"): return {"ok": False, "message": "Which SKU? Example: set stock of NK-RUN-001 to 50"}
        r = update_product(it["sku"], f, it.get("delta"), p)
        cols = ["sku", "name", "price", "stock", "reorder_level"]
        return {**out, "message": f"Updated {r['sku']}.", "table": table(cols, [[r[c] for c in cols]])}
    if k == "delete":
        need(p, "products:delete")
        r = get_product(it["sku"])
        if not b.confirm:
            return {**out, "needs_confirm": True, "message": f"Delete {r['sku']} ({r['name']})? This cannot be undone."}
        delete_product(it["sku"], p)
        return {**out, "message": f"Deleted {r['sku']} ({r['name']})."}
    if k == "dashboard":
        need(p, "sales:read"); need(p, "products:read")
        d = build_dashboard(it.get("dashboard") or "overview", int(it.get("days") or 30))
        return {**out, "message": d["title"], "dashboard": d}
    if k == "download":
        need(p, "download")
        t = "sales" if it.get("target") == "sales" else "inventory"; fm = it.get("format") or "xlsx"
        return {**out, "message": f"Your {t} export ({fm}) is ready.", "download": {"url": f"/api/download/{t}?format={fm}", "filename": f"{t}.{fm}"}}
    if k == "upload":
        need(p, "upload")
        t = "sales" if it.get("target") == "sales" else "inventory"
        return {**out, "message": f"Choose a .xlsx or .csv file to upload {t} data.", "ui": f"upload:{t}"}
    return {"ok": False, "message": "Unsupported action."}


app.include_router(api)

# ---------------------------------------------------------------- agent JSON API
agent = APIRouter(prefix="/agent/v1", tags=["agent"])


def env(data, **meta): return {"data": data, "meta": {"count": len(data) if isinstance(data, list) else 1, "currency": "INR", **meta}}


@agent.get("/")
def manifest():
    return {"name": "Agentic Inventory API", "version": "1.0", "auth": {"login": "POST /agent/v1/login {api_key}", "or_header": "X-API-Key: <key>", "bearer": "Authorization: Bearer <access_token>"},
            "roles": {r: sorted(PERMS[r]) for r in AGENT_ROLES},
            "endpoints": ["GET /agent/v1/catalog?category=&q=&limit=", "GET /agent/v1/products/{sku}", "GET /agent/v1/inventory?low_stock=true",
                          "PATCH /agent/v1/inventory/{sku} {stock|delta}", "GET /agent/v1/sales/summary?days=30", "GET /agent/v1/dashboard/{name}", "POST /api/prompt {prompt}",
                          "POST /api/products", "DELETE /api/products/{sku} (admin only)"]}


@agent.post("/login")
def agent_login(b: AgentLogin):
    a = q1("SELECT * FROM agents WHERE key_hash=? AND active=1", (hash_key(b.api_key),))
    if not a: raise HTTPException(401, "Invalid or revoked API key")
    x("UPDATE agents SET last_used=CURRENT_TIMESTAMP WHERE id=?", (a["id"],))
    return {"access_token": make_token(a["id"], "agent", a["role"], a["name"], AGENT_TTL_MIN), "token_type": "bearer", "expires_in": AGENT_TTL_MIN * 60,
            "role": a["role"], "permissions": sorted(PERMS[a["role"]])}


@agent.get("/catalog")
def a_catalog(category: Optional[str] = None, q: Optional[str] = None, limit: int = Query(100, le=1000), p=Depends(require("products:read"))):
    return env(find_products(category, q, limit=limit))


@agent.get("/products/{sku}")
def a_product(sku: str, p=Depends(require("products:read"))): return env(get_product(sku))


@agent.get("/inventory")
def a_inventory(low_stock: bool = False, p=Depends(require("products:read"))):
    rows = find_products(low=low_stock)
    return env([{k: r[k] for k in ("sku", "name", "stock", "reorder_level", "low_stock")} for r in rows])


@agent.patch("/inventory/{sku}")
def a_inventory_update(sku: str, b: StockPatch, p=Depends(require("products:write"))):
    if b.stock is None and b.delta is None: raise HTTPException(400, "Provide 'stock' (absolute) or 'delta' (relative)")
    return env(update_product(sku, {"stock": b.stock}, b.delta if b.stock is None else None, p))


@agent.get("/sales/summary")
def a_sales(days: int = Query(30, ge=1, le=365), p=Depends(require("sales:read"))):
    s = since(days)
    tot = q1("SELECT COALESCE(SUM(revenue),0) revenue, COALESCE(SUM(qty),0) units, COUNT(*) orders FROM sales WHERE sale_date>=?", (s,))
    return env({"days": days, **tot,
                "by_category": q("SELECT p.category, SUM(s.revenue) revenue, SUM(s.qty) units FROM sales s JOIN products p ON p.sku=s.sku WHERE s.sale_date>=? GROUP BY 1 ORDER BY 2 DESC", (s,)),
                "top_products": q("SELECT s.sku, p.name, SUM(s.qty) units, SUM(s.revenue) revenue FROM sales s JOIN products p ON p.sku=s.sku WHERE s.sale_date>=? GROUP BY s.sku ORDER BY units DESC LIMIT 10", (s,))})


@agent.get("/dashboard/{name}")
def a_dash(name: str, days: int = Query(30, ge=1, le=365), p=Depends(require("sales:read", "products:read"))): return env(build_dashboard(name, days))


app.include_router(agent)


@app.get("/health")
def health(): return {"status": "ok"}


if (ROOT / "frontend").exists():
    app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")
