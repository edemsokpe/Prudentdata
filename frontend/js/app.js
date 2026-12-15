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
  try {
    const response = await fetch(API + "/bundles");
    if (!response.ok) throw new Error("Could not load bundles");
    const bundles = await response.json();
    chooser.textContent = "";
    grid.textContent = "";
    bundleSelect.textContent = "";
    packageSection.hidden = true;

    if (!bundles.length) {
      chooser.textContent = "Bundles are being updated. Please check again soon.";
      return;
    }

    const networkInfo = [
      { key: "mtn", label: "MTN", className: "mtn", aliases: ["mtn", "mobile telecommunications network"] },
      { key: "telecel", label: "Telecel", className: "telecel", aliases: ["telecel", "vodafone"] },
      { key: "airteltigo", label: "AirtelTigo", className: "airteltigo", aliases: ["airteltigo", "airtel tigo", "airtel-tigo", "tigo"] },
    ];
    const available = networkInfo.map((info) => ({
      ...info,
      actualName: [...new Set(bundles.map((b) => b.network))].find((name) =>
        info.aliases.some((alias) => String(name).toLowerCase().replace(/\s+/g, " ").includes(alias))
      ),
    })).filter((info) => info.actualName);

    // Preserve visibility of any supplier network not in the three main Ghana networks.
    [...new Set(bundles.map((b) => b.network))].forEach((name) => {
      if (!available.some((item) => item.actualName === name)) {
        available.push({ key: String(name).toLowerCase(), label: name, className: "other", actualName: name });
      }
    });

    function openNetwork(info) {
      const networkBundles = bundles.filter((b) => b.network === info.actualName);
      grid.textContent = "";
      $("selectedNetworkTitle").textContent = `${info.label} data packages`;
      packageSection.hidden = false;
      chooser.hidden = true;
      $("networkHeading").textContent = "Choose a data package";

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
          bundleSelect.value = String(b.id);
          grid.querySelectorAll(".bundle-card").forEach((item) => item.classList.remove("selected"));
          card.classList.add("selected");
          $("order").scrollIntoView({ behavior: "smooth", block: "start" });
        });
        grid.append(card);
      });
      window.scrollTo({ top: $("bundles").offsetTop, behavior: "smooth" });
    }

    available.forEach((info) => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = `network-choice ${info.className}`;
      card.setAttribute("aria-label", `Buy ${info.label} data`);
      const logo = document.createElement("span");
      logo.className = `network-logo ${info.className}`;
      logo.textContent = info.label === "AirtelTigo" ? "AirtelTigo" : info.label;
      logo.setAttribute("aria-hidden", "true");
      const action = document.createElement("strong");
      action.textContent = "Buy data";
      card.append(logo, action);
      card.addEventListener("click", () => openNetwork(info));
      chooser.append(card);
    });

    bundles.forEach((b) => {
      bundleSelect.add(new Option(`${b.network} ${b.size_gb}GB – GH₵ ${Number(b.price).toFixed(2)}`, b.id));
    });
    $("backToNetworks").addEventListener("click", () => {
      packageSection.hidden = true;
      chooser.hidden = false;
      $("networkHeading").textContent = "Choose your network";
      window.scrollTo({ top: $("bundles").offsetTop, behavior: "smooth" });
    }, { once: true });
  } catch {
    chooser.textContent = "Networks and bundles could not load. Please refresh the page.";
  }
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
if ($("orderForm")) { loadBundles(); $("orderForm").addEventListener("submit", placeOrder); }
if ($("trackForm")) $("trackForm").addEventListener("submit", trackOrder);
if ("serviceWorker" in navigator && location.protocol === "https:") navigator.serviceWorker.register("sw.js").catch(() => {});
