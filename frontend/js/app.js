/* PrudentData customer website. */
"use strict";
const LOCAL = ["localhost", "127.0.0.1"].includes(location.hostname);
const API = (LOCAL ? "http://localhost:8000" : "https://prudentdata-api.onrender.com") + "/api";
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
  try {
    const response = await fetch(API + "/bundles");
    if (!response.ok) throw new Error("Could not load bundles");
    const bundles = await response.json();
    grid.textContent = "";
    $("bundle").textContent = "";
    if (!bundles.length) {
      grid.textContent = "Bundles are being updated. Please check again soon.";
      return;
    }
    bundles.forEach((b) => {
      const card = document.createElement("div");
      card.className = "card";
      const heading = document.createElement("strong");
      heading.textContent = `${b.network} · ${b.size_gb}GB`;
      const price = document.createElement("p");
      price.textContent = `GH₵ ${Number(b.price).toFixed(2)}`;
      card.append(heading, price);
      grid.append(card);
      $("bundle").add(new Option(`${b.network} ${b.size_gb}GB – GH₵ ${Number(b.price).toFixed(2)}`, b.id));
    });
  } catch {
    grid.textContent = "Bundles could not load. Please refresh the page.";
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
