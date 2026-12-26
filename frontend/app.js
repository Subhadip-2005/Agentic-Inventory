/* Stockroom admin UI: plain JS, no build step. Talks to the FastAPI backend (same origin by default). */
const API = window.API_BASE || "";
let token = localStorage.getItem("token"), me = null, thread = [];
const $ = (s, r = document) => r.querySelector(s);
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const inr = n => new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 }).format(n);
const can = p => me && me.permissions.includes(p);

function toast(msg, bad) { const t = $("#toast"); t.textContent = msg; t.className = "show" + (bad ? " bad" : ""); clearTimeout(t._h); t._h = setTimeout(() => t.className = "", 3500); }

async function api(path, opts = {}) {
  const h = { ...(opts.headers || {}) };
  if (token) h.Authorization = "Bearer " + token;
  if (opts.json !== undefined) { h["Content-Type"] = "application/json"; opts.body = JSON.stringify(opts.json); }
  const r = await fetch(API + path, { ...opts, headers: h });
  if (r.status === 401 && token && !path.includes("/auth/login")) { logout(); throw new Error("Session expired. Sign in again."); }
  if (!r.ok) { let d = r.statusText; try { const j = await r.json(); d = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch {} throw new Error(d); }
  return opts.raw ? r : r.json();
}
async function download(url, name) {
  try { const r = await api(url, { raw: true }); const a = document.createElement("a"); a.href = URL.createObjectURL(await r.blob()); a.download = name; a.click(); URL.revokeObjectURL(a.href); }
  catch (e) { toast(e.message, true); }
}
function logout() { token = null; me = null; localStorage.removeItem("token"); render(); }

/* ---------- charts ---------- */
function fmt(v, u) { return (u === "₹" ? "₹" : "") + inr(v) + (u && u !== "₹" ? " " + u : ""); }
function chartHTML(c) {
  if (!c.labels.length) return `<div class="panel"><h3>${esc(c.title)}</h3><div class="empty">No data for this period.</div></div>`;
  let body;
  if (c.type === "line") {
    const W = 600, H = 190, p = 26, max = Math.max(...c.values, 1), n = c.values.length;
    const pts = c.values.map((v, i) => `${p + (n > 1 ? i * (W - 2 * p) / (n - 1) : 0)},${H - p - v / max * (H - 2 * p)}`).join(" ");
    body = `<svg class="line" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(c.title)}"><line x1="${p}" y1="${H - p}" x2="${W - p}" y2="${H - p}" stroke="#d5dce3"/><polyline fill="none" stroke="#2447f5" stroke-width="2.5" points="${pts}"/>
      <text x="${p}" y="14" font-size="11" fill="#5d6b7a">peak ${fmt(max, c.unit)}</text><text x="${p}" y="${H - 6}" font-size="11" fill="#5d6b7a">${esc(c.labels[0])}</text><text x="${W - p}" y="${H - 6}" font-size="11" text-anchor="end" fill="#5d6b7a">${esc(c.labels[n - 1])}</text></svg>`;
  } else {
    const max = Math.max(...c.values, 1);
    body = `<div class="bars">${c.labels.map((l, i) => `<div class="bar"><span title="${esc(l)}">${esc(l)}</span><i style="width:${Math.max(c.values[i] / max * 100, 1)}%"></i><em>${fmt(c.values[i], c.unit)}</em></div>`).join("")}</div>`;
  }
  return `<div class="panel"><h3>${esc(c.title)}</h3>${body}</div>`;
}
function dashHTML(d) {
  const k = (d.kpis || []).map(x => `<div class="kpi${x.alert ? " alert" : ""}"><span>${esc(x.label)}</span><b>${x.unit === "₹" ? "₹" : ""}${inr(x.value)}</b></div>`).join("");
  return (k ? `<div class="kpis">${k}</div>` : "") + `<div class="grid2">${d.charts.map(chartHTML).join("")}</div>`;
}
function tableHTML(t) {
  if (!t.rows.length) return `<div class="empty">No rows.</div>`;
  const numeric = c => ["price", "stock", "qty", "revenue", "reorder_level"].includes(c);
  return `<div class="tablewrap"><table><thead><tr>${t.columns.map(c => `<th class="${numeric(c) ? "num" : ""}">${esc(c)}</th>`).join("")}</tr></thead><tbody>${t.rows.map(r => `<tr>${r.map((v, i) => `<td class="${numeric(t.columns[i]) ? "num" : ""}">${t.columns[i] === "price" || t.columns[i] === "revenue" ? "₹" + inr(v) : esc(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

/* ---------- shell ---------- */
const VIEWS = [
  { id: "dashboard", label: "Dashboard", perm: "sales:read" }, { id: "console", label: "Prompt console", perm: "prompt" },
  { id: "products", label: "Products", perm: "products:read" }, { id: "files", label: "Excel / CSV", perm: "download" },
  { id: "agentapi", label: "Agent API", perm: null }, { id: "access", label: "Users & agents", perm: "users:manage" },
];
async function render() {
  const app = $("#app");
  if (!token) return loginView(app);
  if (!me) { try { me = await api("/api/me"); } catch { return loginView(app); } }
  const views = VIEWS.filter(v => !v.perm || can(v.perm));
  let cur = location.hash.slice(1); if (!views.find(v => v.id === cur)) cur = views[0].id;
  app.innerHTML = `<div class="shell"><aside class="side"><div class="brand">Stockroom<small>Nike catalog · admin</small></div>
    <nav>${views.map(v => `<a href="#${v.id}" class="${v.id === cur ? "on" : ""}">${v.label}</a>`).join("")}</nav>
    <div class="who"><b>${esc(me.name)}</b>${esc(me.role.replace("_", " "))}<button id="out">Sign out</button></div></aside><main id="view"></main></div>`;
  $("#out").onclick = logout;
  const fn = { dashboard, console: consoleView, products, files, agentapi, access }[cur];
  try { await fn($("#view")); } catch (e) { $("#view").innerHTML = `<div class="panel err-text">${esc(e.message)}</div>`; }
}
window.addEventListener("hashchange", () => token && render());

function loginView(app) {
  app.innerHTML = `<div class="login"><div class="panel"><h1>Stockroom</h1><p class="muted">Admin and inventory for the Nike catalog. Sign in with a role below to test what each one can do.</p>
    <form id="lf"><label for="u">Username</label><input id="u" autocomplete="username" required><div style="height:10px"></div><label for="p">Password</label><input id="p" type="password" autocomplete="current-password" required>
    <div style="height:14px"></div><button class="primary" style="width:100%">Sign in</button><div class="err-text" id="le"></div></form>
    <div class="demo"><button data-u="admin" data-p="Admin@123">Admin</button><button data-u="manager" data-p="Manager@123">Inventory manager</button><button data-u="analyst" data-p="Analyst@123">Analyst</button></div></div></div>`;
  app.querySelectorAll(".demo button").forEach(b => b.onclick = () => { $("#u").value = b.dataset.u; $("#p").value = b.dataset.p; });
  $("#lf").onsubmit = async e => {
    e.preventDefault();
    try { const r = await api("/api/auth/login", { method: "POST", json: { username: $("#u").value, password: $("#p").value } }); token = r.access_token; localStorage.setItem("token", token); me = null; location.hash = ""; render(); }
    catch (err) { $("#le").textContent = err.message; }
  };
}

/* ---------- views ---------- */
async function dashboard(el) {
  el.innerHTML = `<div class="head"><div><h1>Dashboard</h1><p>Sales and stock at a glance.</p></div><div style="width:150px"><label for="dd">Period</label><select id="dd"><option value="7">Last 7 days</option><option value="30" selected>Last 30 days</option><option value="90">Last 90 days</option></select></div></div><div id="dbody"></div>`;
  const load = async () => { $("#dbody").innerHTML = dashHTML(await api("/api/dashboard/overview?days=" + $("#dd").value)); };
  $("#dd").onchange = () => load().catch(e => toast(e.message, true)); await load();
}

const EXAMPLES = ["show low stock products", "dashboard of sales by category last 30 days", "top selling products last 14 days", "add product Air Zoom Demo sku NK-RUN-099 price 9999 stock 30 category Running Shoes",
  "set stock of NK-RUN-099 to 50", "restock NK-RUN-099 by 20", "show running shoes under 6000", "delete sku NK-RUN-099", "download inventory as xlsx", "upload sales"];
async function consoleView(el) {
  el.innerHTML = `<div class="head"><div><h1>Prompt console</h1><p>Type what you want in plain English: read, add, update or delete products, build dashboards, export or upload files.</p></div></div>
    <form class="promptbox" id="pf"><input id="pi" placeholder="e.g. show low stock products" aria-label="Prompt" autocomplete="off" autofocus><button class="primary">Run</button></form>
    <div class="chips">${EXAMPLES.map(e => `<button type="button">${esc(e)}</button>`).join("")}</div><div id="thread"></div>`;
  const draw = () => {
    $("#thread").innerHTML = thread.map((t, i) => `<div class="msg ${t.err ? "err" : ""}"><div class="you">${esc(t.prompt)}</div><div>${esc(t.message)}</div>
      ${t.needs_confirm ? `<div style="margin-top:8px"><button class="danger" data-confirm="${i}">Yes, delete</button></div>` : ""}
      ${t.download ? `<div style="margin-top:8px"><button class="primary" data-dl="${i}">Download ${esc(t.download.filename)}</button></div>` : ""}
      ${t.ui ? `<div style="margin-top:8px"><a href="#files">Open the upload panel</a></div>` : ""}</div>
      ${t.table ? tableHTML(t.table) : ""}${t.dashboard ? dashHTML(t.dashboard) : ""}`).reverse().join("") || `<div class="empty">Results appear here.</div>`;
  };
  const run = async (prompt, confirm = false, replace = -1) => {
    let entry;
    try { entry = { prompt, ...(await api("/api/prompt", { method: "POST", json: { prompt, confirm } })) }; if (!entry.ok) entry.err = true; }
    catch (e) { entry = { prompt, message: e.message, err: true }; }
    if (replace >= 0) thread[replace] = entry; else thread.push(entry);
    draw();
  };
  $("#pf").onsubmit = e => { e.preventDefault(); const v = $("#pi").value.trim(); if (v) { run(v); $("#pi").value = ""; } };
  el.querySelectorAll(".chips button").forEach(b => b.onclick = () => { $("#pi").value = b.textContent; $("#pi").focus(); });
  $("#thread").onclick = e => {
    const c = e.target.dataset.confirm, d = e.target.dataset.dl;
    if (c !== undefined) run(thread[c].prompt, true, +c);
    if (d !== undefined) download(thread[d].download.url, thread[d].download.filename);
  };
  draw();
}

async function products(el) {
  const first = await api("/api/products");
  const cats = first.categories;
  el.innerHTML = `<div class="head"><div><h1>Products</h1><p id="pc"></p></div>${can("products:write") ? `<button class="primary" id="add">Add product</button>` : ""}</div>
    <div class="panel row"><div><label for="fq">Search</label><input id="fq" placeholder="Name or SKU"></div><div><label for="fc">Category</label><select id="fc"><option value="">All</option>${cats.map(c => `<option>${esc(c)}</option>`).join("")}</select></div>
    <div style="flex:0 0 auto"><label><input type="checkbox" id="fl" style="width:auto"> Low stock only</label></div></div><div id="ptable"></div>
    <dialog id="dlg"><form method="dialog" id="pform"><h2 id="dt">Add product</h2><div class="form" style="margin-top:14px">
      <div><label for="f_sku">SKU</label><input id="f_sku" required></div><div><label for="f_cat">Category</label><input id="f_cat" list="cl" value="General"><datalist id="cl">${cats.map(c => `<option>${esc(c)}`).join("")}</datalist></div>
      <div class="full"><label for="f_name">Name</label><input id="f_name" required></div><div><label for="f_price">Price (₹)</label><input id="f_price" type="number" min="0" step="any" required></div>
      <div><label for="f_stock">Stock</label><input id="f_stock" type="number" min="0" value="0"></div><div><label for="f_ro">Reorder level</label><input id="f_ro" type="number" min="0" value="10"></div></div>
      <div class="err-text" id="pe"></div><div class="actions"><button type="button" id="pcancel">Cancel</button><button class="primary" id="psave" value="x">Save</button></div></form></dialog>`;
  let data = first.data, editing = null;
  const draw = () => {
    $("#pc").textContent = `${data.length} products`;
    $("#ptable").innerHTML = data.length ? `<div class="tablewrap"><table><thead><tr><th>SKU</th><th>Name</th><th>Category</th><th class="num">Price</th><th class="num">Stock</th><th>Status</th><th></th></tr></thead><tbody>${data.map(r =>
      `<tr><td>${esc(r.sku)}</td><td>${esc(r.name)}</td><td>${esc(r.category)}</td><td class="num">₹${inr(r.price)}</td><td class="num">${r.stock}</td><td>${r.low_stock ? `<span class="tag">Low · reorder at ${r.reorder_level}</span>` : `<span class="tag ok">In stock</span>`}</td>
      <td>${can("products:write") ? `<button class="link" data-e="${esc(r.sku)}">Edit</button>` : ""}${can("products:delete") ? `<button class="link danger" data-d="${esc(r.sku)}">Delete</button>` : ""}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">No products match these filters.</div>`;
  };
  const load = async () => { const p = new URLSearchParams({ q: $("#fq").value, category: $("#fc").value, low_stock: $("#fl").checked }); data = (await api("/api/products?" + p)).data; draw(); };
  let tm; $("#fq").oninput = () => { clearTimeout(tm); tm = setTimeout(() => load().catch(e => toast(e.message, true)), 250); };
  $("#fc").onchange = $("#fl").onchange = () => load().catch(e => toast(e.message, true));
  const open = r => { editing = r; $("#dt").textContent = r ? "Edit " + r.sku : "Add product"; $("#pe").textContent = ""; $("#f_sku").disabled = !!r;
    $("#f_sku").value = r?.sku || ""; $("#f_cat").value = r?.category || "General"; $("#f_name").value = r?.name || ""; $("#f_price").value = r?.price ?? ""; $("#f_stock").value = r?.stock ?? 0; $("#f_ro").value = r?.reorder_level ?? 10; $("#dlg").showModal(); };
  if ($("#add")) $("#add").onclick = () => open(null);
  $("#pcancel").onclick = () => $("#dlg").close();
  $("#pform").onsubmit = async e => {
    e.preventDefault();
    const b = { name: $("#f_name").value, category: $("#f_cat").value, price: +$("#f_price").value, stock: +$("#f_stock").value, reorder_level: +$("#f_ro").value };
    try {
      if (editing) await api("/api/products/" + encodeURIComponent(editing.sku), { method: "PATCH", json: b });
      else await api("/api/products", { method: "POST", json: { sku: $("#f_sku").value, ...b } });
      $("#dlg").close(); toast(editing ? "Product updated" : "Product added"); await load();
    } catch (err) { $("#pe").textContent = err.message; }
  };
  $("#ptable").onclick = async e => {
    if (e.target.dataset.e) open(data.find(r => r.sku === e.target.dataset.e));
    if (e.target.dataset.d && confirm(`Delete ${e.target.dataset.d}? This cannot be undone.`)) {
      try { await api("/api/products/" + encodeURIComponent(e.target.dataset.d), { method: "DELETE" }); toast("Product deleted"); await load(); } catch (err) { toast(err.message, true); }
    }
  };
  draw();
}

async function files(el) {
  el.innerHTML = `<div class="head"><div><h1>Excel / CSV</h1><p>Upload to add or update records. Existing SKUs are updated, new SKUs need a name and price.</p></div></div>
    <div class="grid2"><div class="panel"><h2>Upload</h2><p class="muted">Inventory columns: sku, name, category, price, stock, reorder_level. Sales columns: sku, qty, sale_date, channel, revenue (optional).</p>
    ${can("upload") ? ["inventory", "sales"].map(k => `<div style="margin-top:12px"><label for="up_${k}">${k[0].toUpperCase() + k.slice(1)} file (.xlsx or .csv)</label><div class="row"><input type="file" id="up_${k}" accept=".xlsx,.csv"><button class="primary" data-up="${k}">Upload ${k}</button></div></div>`).join("") : `<div class="empty">Your role can't upload files.</div>`}
    <div id="upres"></div></div>
    <div class="panel"><h2>Download</h2><p class="muted">Exports the current database.</p>${["inventory", "sales"].map(k => `<div class="row" style="margin-top:12px"><span>${k[0].toUpperCase() + k.slice(1)}</span><button data-dl="${k}:xlsx">Excel (.xlsx)</button><button data-dl="${k}:csv">CSV</button></div>`).join("")}</div></div>`;
  el.onclick = async e => {
    const u = e.target.dataset.up, d = e.target.dataset.dl;
    if (d) { const [k, f] = d.split(":"); download(`/api/download/${k}?format=${f}`, `${k}.${f}`); }
    if (u) {
      const f = $("#up_" + u).files[0]; if (!f) return toast("Choose a file first", true);
      const fd = new FormData(); fd.append("file", f);
      try { const r = await api("/api/upload/" + u, { method: "POST", body: fd });
        $("#upres").innerHTML = `<div class="msg"><b>${r.inserted} added, ${r.updated} updated, ${r.error_count} skipped</b>${r.errors.length ? `<ul class="muted">${r.errors.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}</div>`; toast("Upload finished"); }
      catch (err) { $("#upres").innerHTML = `<div class="msg err">${esc(err.message)}</div>`; }
    }
  };
}

async function agentapi(el) {
  const presets = [
    ["Log in (key → token)", "POST", "/agent/v1/login", () => ({ api_key: $("#ak").value }), false], ["Manifest", "GET", "/agent/v1/", null, false],
    ["Catalog", "GET", "/agent/v1/catalog?limit=5", null, true], ["Low stock", "GET", "/agent/v1/inventory?low_stock=true", null, true],
    ["Sales summary", "GET", "/agent/v1/sales/summary?days=30", null, true], ["Add 5 units to NK-RUN-001", "PATCH", "/agent/v1/inventory/NK-RUN-001", () => ({ delta: 5 }), true],
    ["Delete NK-RUN-001 (admin only)", "DELETE", "/api/products/NK-RUN-001", null, true],
  ];
  el.innerHTML = `<div class="head"><div><h1>Agent API</h1><p>Try the JSON endpoints AI agents use. Calls use the key below, so you see exactly what that agent is allowed to do.</p></div></div>
    <div class="panel"><label for="ak">Agent API key</label><input id="ak" value="agk_demo_inventory_key"><p class="muted" style="margin:6px 0 0">Demo keys: <code>agk_demo_reader_key</code> (read only), <code>agk_demo_inventory_key</code> (read + update stock).</p>
    <div class="chips">${presets.map((p, i) => `<button data-i="${i}">${p[1]} ${esc(p[0])}</button>`).join("")}</div><pre id="agentout">Pick a request above.</pre>`;
  el.onclick = async e => {
    const p = presets[e.target.dataset.i]; if (!p) return;
    const body = p[3] ? p[3]() : null, h = { "Content-Type": "application/json" }; if (p[4]) h["X-API-Key"] = $("#ak").value;
    const curl = `curl -X ${p[1]} '${location.origin}${API}${p[2]}'${p[4] ? ` -H 'X-API-Key: ${$("#ak").value}'` : ""}${body ? ` -H 'Content-Type: application/json' -d '${JSON.stringify(body)}'` : ""}`;
    const r = await fetch(API + p[2], { method: p[1], headers: h, body: body ? JSON.stringify(body) : undefined });
   $("#agentout").textContent = `$ ${curl}\n\nHTTP ${r.status}\n` + JSON.stringify(await r.json().catch(() => ({})), null, 2);
  };
}

async function access(el, newKey) {
  const [ag, us, au] = await Promise.all([api("/api/agents"), api("/api/users"), api("/api/audit")]);
  const t = (cols, rows) => `<div class="tablewrap"><table><thead><tr>${cols.map(c => `<th>${c}</th>`).join("")}</tr></thead><tbody>${rows.join("")}</tbody></table></div>`;
  el.innerHTML = `<div class="head"><div><h1>Users & agents</h1><p>Humans sign in with a password. Agents authenticate with an API key and get a role.</p></div></div>
    <div class="panel"><h2>Agents</h2><div class="row" style="margin:10px 0"><div><label for="an">Agent name</label><input id="an" placeholder="pricing-bot"></div><div><label for="ar">Role</label><select id="ar"><option value="agent_reader">agent_reader (read only)</option><option value="agent_inventory">agent_inventory (read + update stock)</option></select></div><button class="primary" id="ac">Create key</button></div>
    <div id="newkey">${newKey ? `<div class="msg"><b>Copy this key now, it won't be shown again:</b><pre>${esc(newKey)}</pre></div>` : ""}</div>${t(["Name", "Key prefix", "Role", "Status", "Last used", ""], ag.data.map(a => `<tr><td>${esc(a.name)}</td><td>${esc(a.key_prefix)}…</td><td>${esc(a.role)}</td><td>${a.active ? `<span class="tag ok">Active</span>` : `<span class="tag bad">Revoked</span>`}</td><td>${esc(a.last_used || "never")}</td><td>${a.active ? `<button class="link danger" data-r="${a.id}">Revoke</button>` : ""}</td></tr>`))}</div>
    <div class="panel"><h2>Human users</h2><div style="margin-top:10px">${t(["Username", "Role"], us.data.map(u => `<tr><td>${esc(u.username)}</td><td>${esc(u.role)}</td></tr>`))}</div></div>
    <div class="panel"><h2>Audit log</h2><div style="margin-top:10px">${t(["Time", "Actor", "Type", "Action", "Detail"], au.data.slice(0, 30).map(a => `<tr><td>${esc(a.ts)}</td><td>${esc(a.actor)}</td><td>${esc(a.actor_type)}</td><td>${esc(a.action)}</td><td>${esc(a.detail)}</td></tr>`))}</div></div>`;
  $("#ac").onclick = async () => {
    try { const r = await api("/api/agents", { method: "POST", json: { name: $("#an").value || "agent", role: $("#ar").value } });
      toast("Agent key created"); access(el, r.api_key); }
    catch (e) { toast(e.message, true); }
  };
  el.onclick = async e => { if (e.target.dataset.r) { await api("/api/agents/" + e.target.dataset.r, { method: "DELETE" }); toast("Key revoked"); access(el); } };
}

render();
