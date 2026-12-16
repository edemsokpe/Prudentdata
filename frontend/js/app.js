/* PrudentData customer website. */
"use strict";
const LOCAL = ["localhost", "127.0.0.1"].includes(location.hostname);
const API = (LOCAL ? "http://localhost:8000" : location.origin) + "/api";
const STEPS = [
  ["payment_pending", "Payment Pending"], ["paid", "Payment Confirmed"],
  ["processing", "Data Processing"], ["delivered", "Delivered"],
];
const PROBLEMS = {
  payment_failed: "Payment failed. Please try again.",
  delivery_failed: "Data delivery failed. Please contact support for assistance.",
  delivery_review: "Your payment was received. We are checking the supplier's delivery status. Please do not pay again.",
  refunding: "Data delivery failed. Your refund request is being submitted.",
  refund_pending: "Your refund request has been submitted. Your payment provider is processing it.",
  refund_review: "Your delivery failed. Our support team is checking the refund with the payment provider.",
  refunded: "Your refund has been confirmed.",
  test_mode: "Test order only: no real data was sent. This is not a completed purchase.",
};
const $ = (id) => document.getElementById(id);
function showMessage(el, text, isError = false) {
  el.textContent = text;
  el.className = "msg" + (isError ? " error" : "");
}
async function loadBundles() {
  const grid = $("bundleGrid");
  const chooser = $("networkChooser");
  const packageSection = $("packageSection");
  const bundleSelect = $("bundle");
  const orderNetworkSelect = $("orderNetwork");
  const networkInfo = [
    { key: "mtn", label: "MTN", className: "mtn", aliases: ["mtn", "mobile telecommunications network"] },
    { key: "telecel", label: "Telecel", className: "telecel", aliases: ["telecel", "vodafone"] },
    { key: "airteltigo", label: "AirtelTigo", className: "airteltigo", aliases: ["airteltigo", "airtel tigo", "airtel-tigo", "tigo"] },
  ];
  const normalize = (value) => String(value || "").toLowerCase().replace(/[^a-z]/g, "");
  let bundles = [];
  try {
    const response = await fetch(API + "/bundles", { cache: "no-store" });
    if (!response.ok) throw new Error("Could not load bundles");
    const data = await response.json();
    bundles = Array.isArray(data) ? data : [];
  } catch {
    chooser.textContent = "We could not load data packages right now. You can still choose a network; please refresh to load packages.";
  }

  // Always show all three networks, even if a supplier temporarily has no active bundles.
  chooser.textContent = "";
  grid.textContent = "";
  bundleSelect.textContent = "";
  orderNetworkSelect.textContent = "";
  orderNetworkSelect.add(new Option("Choose a network", ""));
  bundleSelect.add(new Option("Choose a network first", ""));
  bundleSelect.disabled = true;
  packageSection.hidden = true;

  function packagesFor(info) {
    return bundles.filter((b) => info.aliases.some((alias) =>
      normalize(b.network).includes(normalize(alias)) || normalize(alias).includes(normalize(b.network))
    ));
  }

  function populateOrderBundles(info) {
    bundleSelect.textContent = "";
    bundleSelect.add(new Option("Choose a data size", ""));
    const matching = info ? packagesFor(info) : [];
    bundleSelect.disabled = !info || matching.length === 0;
    matching.forEach((b) => bundleSelect.add(new Option(
      `${b.size_gb}GB – GH₵ ${Number(b.price).toFixed(2)}`, String(b.id)
    )));
    if (info && matching.length === 0) bundleSelect.add(new Option("No packages currently available", ""));
  }

  networkInfo.forEach((info) => {
    orderNetworkSelect.add(new Option(info.label, info.key));
    const card = document.createElement("button");
    card.type = "button";
    card.className = `network-choice ${info.className}`;
    card.setAttribute("aria-label", `Buy ${info.label} data`);
    const logo = document.createElement("span");
    logo.className = `network-logo ${info.className}`;
    logo.textContent = info.label;
    logo.setAttribute("aria-hidden", "true");
    const action = document.createElement("strong");
    action.textContent = "Buy data";
    card.append(logo, action);
    card.addEventListener("click", () => openNetwork(info));
    chooser.append(card);
  });

  orderNetworkSelect.addEventListener("change", () => {
    const info = networkInfo.find((item) => item.key === orderNetworkSelect.value);
    populateOrderBundles(info);
  });

  function openNetwork(info) {
    orderNetworkSelect.value = info.key;
    populateOrderBundles(info);
    const networkBundles = packagesFor(info);
    grid.textContent = "";
    $("selectedNetworkTitle").textContent = `${info.label} data packages`;
    packageSection.hidden = false;
    chooser.hidden = true;
    $("networkHeading").textContent = "Choose a data package";
    if (!networkBundles.length) {
      const empty = document.createElement("p");
      empty.textContent = `${info.label} packages are currently unavailable. Please check again later.`;
      grid.append(empty);
    }
    networkBundles.forEach((b) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "card bundle-card";
      card.setAttribute("aria-label", `Select ${b.network} ${b.size_gb}GB for GH₵ ${Number(b.price).toFixed(2)}`);
      const heading = document.createElement("strong");
      heading.textContent = `${b.size_gb}GB`;
      const price = document.createElement("span");
      price.textContent = `GH₵ ${Number(b.price).toFixed(2)}`;
      const choose = document.createElement("small");
      choose.textContent = "Tap to select";
      card.append(heading, price, choose);
      card.addEventListener("click", () => {
        orderNetworkSelect.value = info.key;
        populateOrderBundles(info);
        bundleSelect.value = String(b.id);
        grid.querySelectorAll(".bundle-card").forEach((item) => item.classList.remove("selected"));
        card.classList.add("selected");
        $("order").scrollIntoView({ behavior: "smooth", block: "start" });
      });
      grid.append(card);
    });
    window.scrollTo({ top: $("bundles").offsetTop, behavior: "smooth" });
  }

  $("backToNetworks").addEventListener("click", () => {
    packageSection.hidden = true;
    chooser.hidden = false;
    $("networkHeading").textContent = "Choose your network";
    window.scrollTo({ top: $("bundles").offsetTop, behavior: "smooth" });
  });
}
async function placeOrder(event) {
  event.preventDefault();
  const msg = $("orderMsg");
  const submit = event.submitter;
  if (submit) submit.disabled = true;
  try {
    const res = await fetch(API + "/orders", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ phone: $("phone").value.trim(), email: $("email").value.trim(), bundle_id: Number($("bundle").value) }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "We could not start your order. Please try again.");
    if (data.payment_url) { window.location.assign(data.payment_url); return; }
    showMessage(msg, `Order created. Save your transaction ID: ${data.transaction_id}`);
  } catch (error) {
    showMessage(msg, error.message || "A connection error occurred. Please try again.", true);
  } finally {
    if (submit) submit.disabled = false;
  }
}
async function trackOrder(event) {
  event.preventDefault();
  const msg = $("trackMsg");
  const query = new URLSearchParams({ transaction_id: $("txn").value.trim(), phone: $("trackPhone").value.trim() });
  try {
    const res = await fetch(`${API}/track?${query}`);
    const order = await res.json();
    if (!res.ok) throw new Error(order.detail || "Order not found. Check the transaction ID and phone number.");
    showMessage(msg, `${order.network} ${order.bundle} for ${order.phone}. Order code: ${order.order_code}`);
    const list = $("steps");
    list.textContent = "";
    const currentIndex = STEPS.findIndex(([key]) => key === order.status);
    STEPS.forEach(([key, label], i) => {
      const li = document.createElement("li");
      li.textContent = label;
      if (order.status === "delivered" || (currentIndex >= 0 && i < currentIndex)) li.className = "done";
      else if (i === currentIndex) li.className = "current";
      list.append(li);
    });
    if (PROBLEMS[order.status]) showMessage(msg, PROBLEMS[order.status], order.status !== "refund_pending" && order.status !== "refunded");
  } catch (error) {
    showMessage(msg, error.message || "Unable to check this order right now.", true);
  }
}
async function confirmPaystackReturn() {
  const params = new URLSearchParams(location.search);
  const reference = params.get("reference");
  if (!reference) return;
  const msg = $("trackMsg");
  if (msg) showMessage(msg, "Confirming your payment securely. Please wait...");
  try {
    const response = await fetch(`${API}/paystack/confirm?reference=${encodeURIComponent(reference)}`, { cache: "no-store" });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "We could not confirm your payment yet.");
    if (msg) {
      const labels = {
        paid: "Payment confirmed. Your data order is being processed.",
        processing: "Payment confirmed. Your data order is being processed.",
        delivered: "Payment confirmed and your data has been delivered.",
        delivery_failed: "Payment was confirmed, but data delivery needs attention. Please contact support.",
      };
      showMessage(msg, labels[result.status] || `Payment status: ${result.status}. Save your transaction ID: ${result.transaction_id}`,
        ["payment_failed", "refund_review"].includes(result.status));
      const txn = $("txn");
      if (txn) txn.value = result.transaction_id;
    }
  } catch (error) {
    if (msg) showMessage(msg, `${error.message} Your payment may still be processing. Please wait a moment and refresh this page.`, true);
  }
}
if ($("orderForm")) { loadBundles(); $("orderForm").addEventListener("submit", placeOrder); }
if ($("trackForm")) $("trackForm").addEventListener("submit", trackOrder);
confirmPaystackReturn();
if ("serviceWorker" in navigator && location.protocol === "https:") navigator.serviceWorker.register("sw.js").catch(() => {});
