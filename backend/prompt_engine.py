"""Prompt -> intent parser. Uses an LLM when ANTHROPIC_API_KEY is set, otherwise a deterministic rule parser.
Both produce the same intent dict, which main.py executes with RBAC checks:
 {intent: create|read|update|delete|dashboard|download|upload, target: products|sales|inventory,
  sku, fields{name,category,price,stock,reorder_level}, delta, filters{category,low_stock,max_price,min_price,q},
  dashboard, format, days}"""
import os, re, json
import httpx

SKU_RE = re.compile(r"\b[A-Za-z]{2,5}-[A-Za-z]{2,5}-\d{2,4}\b")
NUM = r"[₹$]?\s*(\d[\d,]*(?:\.\d+)?)"
INTENTS = {"create", "read", "update", "delete", "dashboard", "download", "upload"}


def _num(m):
    return float(m.group(1).replace(",", "")) if m else None


def find_sku(s):
    m = re.search(r"\bsku\s*[:=]?\s*([\w\-]+)", s, re.I) or SKU_RE.search(s)
    return (m.group(1) if m.re.groups else m.group(0)).upper() if m else None


def parse_rules(text, categories):
    s, l = text.strip(), text.lower().strip()
    days = None
    m = re.search(r"(?:last|past)\s+(\d+)\s+days?", l)
    if m: days = int(m.group(1))
    elif "week" in l: days = 7
    elif "month" in l: days = 30
    sku = find_sku(s)
    fmt = "csv" if "csv" in l else "xlsx"
    target = "sales" if "sale" in l or "revenue" in l else "inventory"

    if re.search(r"\b(download|export)\b", l):
        return dict(intent="download", target=target, format=fmt)
    if re.search(r"\b(upload|import)\b", l):
        return dict(intent="upload", target=target)
    if re.search(r"dashboard|chart|graph|visuali[sz]e|breakdown|trend|report|top[- ]selling|best[- ]sell|(sales|revenue) by|over time|overview", l):
        d = "overview"
        if "low" in l and "stock" in l: d = "low_stock"
        elif re.search(r"inventory value|stock value|value of (the )?(stock|inventory)", l): d = "inventory_value"
        elif re.search(r"top|best", l): d = "top_products"
        elif "category" in l or "categories" in l: d = "sales_by_category"
        elif re.search(r"daily|trend|over time|per day", l): d = "daily_revenue"
        return dict(intent="dashboard", dashboard=d, days=days or 30)
    if re.search(r"\b(delete|remove|drop)\b", l) and sku:
        return dict(intent="delete", sku=sku)

    clean = re.sub(r"\bsku\s*[:=]?\s*", " ", s, flags=re.I)
    if sku: clean = clean.replace(sku, " ").replace(sku.lower(), " ")
    f = {}
    m = re.search(r"price\s*(?:of\s+)?(?:to|=|:|is)?\s*" + NUM, clean, re.I) or re.search(r"(?:priced(?: at)?|₹|rs\.?)\s*" + NUM, clean, re.I)
    if m: f["price"] = _num(m)
    m = re.search(r"(?:stock|qty|quantity|inventory)\s*(?:of\s+)?(?:to|=|:|is)?\s*(\d+)", clean, re.I)
    if m: f["stock"] = int(m.group(1))
    m = re.search(r"reorder(?:[ _]level)?\s*(?:to|=|:|is|of)?\s*(\d+)", clean, re.I)
    if m: f["reorder_level"] = int(m.group(1))
    m = re.search(r"category\s*(?:of|to|is|=|:)?\s*\"?([A-Za-z &]+?)\"?(?=\s+(?:sku|price|stock|with|and|priced|at)\b|[,.;]|$)", clean, re.I)
    if m: f["category"] = m.group(1).strip().title()

    if re.search(r"\b(update|set|change|restock|increase|decrease|reduce|deduct|raise|lower|rename)\b|units? (to|of)\b", l) and sku:
        delta = None
        if "stock" not in f:
            m = re.search(r"by\s+(\d+)", l) or re.search(r"(\d+)\s*(?:units?|pcs|pieces)", l) or re.search(r"(?:restock|add)\w*\s+(\d+)", l)
            if m:
                n = int(m.group(1))
                delta = -n if re.search(r"reduce|decrease|deduct|lower|sold", l) else n
        m = re.search(r"(?:rename|name)\s*(?:to|=|:)\s*\"?([^\"]+?)\"?$", clean, re.I)
        if m: f["name"] = m.group(1).strip()
        return dict(intent="update", sku=sku, fields=f, delta=delta)

    if re.search(r"\b(add|create|insert|new)\b", l) and re.search(r"product|item|shoe|sku", l):
        m = re.search(r"(?:product|item)\s*[:\-]?\s*\"?(.+?)\"?(?=\s+(?:sku|price|priced|stock|category|with|at|in|qty|quantity|for|₹|rs)\b|[,;]|$)", clean, re.I)
        if m: f["name"] = m.group(1).strip()
        if "price" not in f:
            m = re.search(r"\b(?:at|for)\s+" + NUM, clean, re.I)
            if m: f["price"] = _num(m)
        m = re.search(r"(\d+)\s*(?:units?|pcs|pieces)", l)
        if m and "stock" not in f: f["stock"] = int(m.group(1))
        return dict(intent="create", sku=sku, fields=f)

    # read
    flt = {}
    if re.search(r"low[- ]stock|running low|below reorder|out of stock|need(s)? restock|reorder", l): flt["low_stock"] = True
    m = re.search(r"(?:under|below|less than|cheaper than|<)\s*" + NUM, l)
    if m: flt["max_price"] = _num(m)
    m = re.search(r"(?:above|over|more than|costlier than|>)\s*" + NUM, l)
    if m: flt["min_price"] = _num(m)
    for c in categories:
        stem = c.lower().rstrip("s")
        if stem in l: flt["category"] = c
    m = re.search(r"(?:named|called|matching|containing|search(?: for)?)\s+\"?([\w' \-]+?)\"?$", l)
    if m: flt["q"] = m.group(1).strip()
    if re.search(r"\b(show|list|find|get|display|view|which|what|how many|search|see|give)\b", l) or flt or sku:
        if "sale" in l and not sku:
            return dict(intent="read", target="sales", filters={}, days=days)
        return dict(intent="read", target="products", sku=sku, filters=flt, count_only=bool(re.search(r"how many|count|number of", l)))
    return None


SYSTEM = """You convert an e-commerce admin's request into ONE JSON object, no prose, no markdown.
Schema: {"intent":"create|read|update|delete|dashboard|download|upload","target":"products|sales|inventory",
"sku":str|null,"fields":{"name","category","price","stock","reorder_level"},"delta":int|null,
"filters":{"category","low_stock":bool,"max_price","min_price","q"},
"dashboard":"overview|daily_revenue|sales_by_category|top_products|low_stock|inventory_value","format":"xlsx|csv","days":int}
delta is a relative stock change (+restock / -reduce). Known categories: %s. If unclear return {"intent":null}."""


def parse_llm(text, categories):
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        return None
    try:
        r = httpx.post("https://api.anthropic.com/v1/messages", timeout=20,
                       headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                       json={"model": os.getenv("LLM_MODEL", "claude-sonnet-4-6"), "max_tokens": 400,
                             "system": SYSTEM % ", ".join(categories), "messages": [{"role": "user", "content": text}]})
        t = r.json()["content"][0]["text"].strip()
        t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
        d = json.loads(t)
        return d if d.get("intent") in INTENTS else None
    except Exception:
        return None


def parse(text, categories):
    return parse_llm(text, categories) or parse_rules(text, categories)
