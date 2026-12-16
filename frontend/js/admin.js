/* PrudentData admin dashboard. */
"use strict";
const LOCAL = ["localhost", "127.0.0.1"].includes(location.hostname);
const API = (LOCAL ? "http://localhost:8000" : location.origin) + "/api/admin";
const $ = (id) => document.getElementById(id);
let token = sessionStorage.getItem("pdToken") || "";
let cachedBundles = [];
async function call(path, method = "GET", body) {
  const response = await fetch(API + path, {
    method, headers: { "Content-Type": "application/json", ...(token ? { Authorization: "Bearer " + token } : {}) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && token) logout();
  if (!response.ok) throw new Error(data.detail || "Request failed. Please try again.");
  return data;
}
function show(loggedIn) {
  $("loginBox").hidden = loggedIn; $("dashboard").hidden = !loggedIn; $("logout").hidden = !loggedIn;
}
function logout() { token = ""; sessionStorage.removeItem("pdToken"); show(false); }
function cell(row, content) { const td = row.insertCell(); if (Array.isArray(content)) td.append(...content); else td.textContent = String(content ?? ""); return td; }
function makeButton(label, action) {
  const b = document.createElement("button"); b.type = "button"; b.className = "btn"; b.textContent = label;
  b.addEventListener("click", async () => { b.disabled = true; try { await action(); await loadAll(); } catch (e) { alert(e.message); } finally { b.disabled = false; } });
  return b;
}
function numberInput(value, step, min = "0") { const el = document.createElement("input"); el.type = "number"; el.min = min; el.step = step; el.value = value ?? ""; return el; }
async function loadAll() {
  const stats = await call("/stats"); $("stats").textContent = "";
  Object.entries({ Orders: stats.orders, Delivered: stats.delivered, Failed: stats.failed, "Revenue GH₵": Number(stats.revenue).toFixed(2) }).forEach(([label, value]) => {
    const card = document.createElement("div"); card.className = "card"; const strong = document.createElement("strong"); strong.textContent = value; card.append(strong, document.createTextNode(label)); $("stats").append(card);
  });
  const orders = await call("/orders?q=" + encodeURIComponent($("search").value.trim())); $("orders").textContent = "";
  orders.forEach((o) => {
    const row = $("orders").insertRow(); [o.transaction_id, o.phone, Number(o.amount).toFixed(2), o.status, o.retries, o.last_error || ""].forEach((v) => cell(row, v));
    const actions = [];
    if (["paid", "processing", "delivery_failed", "delivery_review", "submitting", "checking_supplier"].includes(o.status)) actions.push(makeButton("Check / retry", () => call(`/orders/${o.id}/retry`, "POST")));
    if (o.status === "delivery_failed") actions.push(makeButton("Request refund", async () => { if (confirm("Submit a Paystack refund request?")) await call(`/orders/${o.id}/refund`, "POST"); }));
    cell(row, actions);
  });
  cachedBundles = await call("/bundles");
  renderBundleTables();
}

function renderBundleTables() {
  const networks = ["MTN", "Telecel", "AirtelTigo"];
  const ids = { MTN: "bundles-mtn", Telecel: "bundles-telecel", AirtelTigo: "bundles-airteltigo" };
  networks.forEach((network) => {
    const tbody = $(ids[network]); tbody.textContent = "";
    cachedBundles.filter((bundle) => String(bundle.network).toLowerCase() === network.toLowerCase()).forEach((bundle) => {
      const row = tbody.insertRow();
      const retail = numberInput(bundle.price, "0.01", "0.01");
      const wholesale = numberInput(bundle.wholesale_price, "0.01");
      const product = numberInput(bundle.product_id, "1", "1");
      const active = document.createElement("input"); active.type = "checkbox"; active.checked = bundle.active === 1;
      cell(row, `${bundle.size_gb}GB`); cell(row, [retail]); cell(row, [wholesale]); cell(row, [product]); cell(row, [active]);
      cell(row, [makeButton("Save", async () => {
        await call(`/bundles/${bundle.id}`, "PUT", { name: bundle.name, network: bundle.network, size_gb: Number(bundle.size_gb),
          price: Number(retail.value), wholesale_price: wholesale.value === "" ? null : Number(wholesale.value),
          product_id: Number(product.value), active: active.checked ? 1 : 0 });
        $("bundleMsg").textContent = `${network} bundle updated.`;
      })]);
    });
    if (!tbody.rows.length) { const row = tbody.insertRow(); const td = row.insertCell(); td.colSpan = 6; td.textContent = `No ${network} bundles found.`; }
  });
}
function activateAdminTab(tabName) {
  ["supplier", "mtn", "telecel", "airteltigo"].forEach((name) => {
    const selected = name === tabName;
    $(`tab-${name}`).setAttribute("aria-selected", String(selected));
    $(`tab-${name}`).tabIndex = selected ? 0 : -1;
    $(`panel-${name}`).hidden = !selected;
  });
}
["supplier", "mtn", "telecel", "airteltigo"].forEach((name) => {
  $(`tab-${name}`).addEventListener("click", () => activateAdminTab(name));
});

function renderProducts(data) {
  const box = $("products"); box.textContent = "";
  const pre = document.createElement("pre"); pre.textContent = JSON.stringify(data, null, 2); box.append(pre);
}
$("loginForm").addEventListener("submit", async (event) => {
  event.preventDefault(); const msg = $("loginMsg");
  try { const data = await call("/login", "POST", { username: $("user").value, password: $("pass").value });
    token = data.token; sessionStorage.setItem("pdToken", token); show(true); await loadAll(); msg.textContent = "";
  } catch (error) { msg.textContent = error.message; }
});
$("searchForm").addEventListener("submit", (event) => { event.preventDefault(); loadAll().catch((e) => alert(e.message)); });
$("logout").addEventListener("click", logout);
$("loadProducts").addEventListener("click", async () => { try { renderProducts(await call("/qwiktop/products")); } catch (e) { $("supplierMsg").textContent = e.message; } });
$("loadBalance").addEventListener("click", async () => { try { $("supplierMsg").textContent = JSON.stringify(await call("/qwiktop/balance")); } catch (e) { $("supplierMsg").textContent = e.message; } });
$("addForm").addEventListener("submit", async (event) => {
  event.preventDefault(); const size = Number($("newSize").value);
  try {
    await call("/bundles", "POST", { name: `${size}GB Bundle`, network: $("newNetwork").value, size_gb: size,
      price: Number($("newPrice").value), wholesale_price: $("newWholesale").value === "" ? null : Number($("newWholesale").value),
      product_id: Number($("newProduct").value), active: 1 });
    event.target.reset(); $("bundleMsg").textContent = "Bundle added."; await loadAll();
  } catch (error) { alert(error.message); }
});
if (token) { show(true); loadAll().catch(() => logout()); }

function reportText(r) {
  const part = (title, list) => list.length ? `\n${title} (${list.length}):\n - ` + list.join("\n - ") : "";
  return `Qwiktop plans found: ${r.plans_found}` + part("Plan ID corrected", r.matched) + part("New plans (added OFF, set the price then tick Active)", r.new)
    + part("Old bundles not in Qwiktop (switched OFF)", r.switched_off) + part("WARNING", r.warnings);
}
$("reloadBundles").addEventListener("click", async () => {
  const out = $("reloadReport");
  try {
    out.textContent = "Loading Qwiktop plans...";
    const preview = await call("/qwiktop/reload-bundles?apply=false", "POST");
    out.textContent = "PREVIEW, nothing changed yet:\n" + reportText(preview);
    if (!confirm("Qwiktop plans found: " + preview.plans_found + ". Apply these changes now?")) return;
    const done = await call("/qwiktop/reload-bundles?apply=true", "POST");
    out.textContent = "DONE:\n" + reportText(done);
    await loadAll();
  } catch (e) { out.textContent = e.message; }
});
