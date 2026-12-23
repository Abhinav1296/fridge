/* Frost frontend — Receipt import.
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

// --- Receipt import (Scan tab) --------------------------------------------------
// Paste receipt text → the server parses it offline into grocery line-items → the user
// reviews (ticking off what to keep) → we merge the checked items into the fridge as a
// fresh scan. Nothing is written until the user taps "Add to fridge".
let lastReceipt = { items: [], currency: "₹" };

async function previewReceipt(event) {
  if (event) event.preventDefault();
  if (!els.receiptText) return;
  const text = els.receiptText.value.trim();
  els.receiptAdded.hidden = true;
  if (!text) {
    showReceiptError("Paste the receipt text first.");
    return;
  }
  els.receiptError.hidden = true;
  els.receiptPreview.disabled = true;
  els.receiptPreview.textContent = "Reading…";
  try {
    const response = await fetch("/api/receipt/parse", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      showReceiptError((payload && payload.error) || "Couldn't read that receipt.");
      return;
    }
    renderReceipt(payload || {});
  } catch (_err) {
    showReceiptError("Couldn't reach the server to read that receipt.");
  } finally {
    els.receiptPreview.disabled = false;
    els.receiptPreview.textContent = "Preview items";
  }
}

function renderReceipt(data) {
  const items = Array.isArray(data.items) ? data.items : [];
  const currency = data.currency || "₹";
  lastReceipt = { items, currency };
  els.receiptClear.hidden = false;

  if (!items.length) {
    els.receiptResult.hidden = true;
    els.receiptList.innerHTML = "";
    showReceiptError("No grocery items found in that text — try pasting the item lines.");
    return;
  }

  els.receiptError.hidden = true;
  els.receiptResult.hidden = false;
  els.receiptCount.textContent = String(items.length);

  const known = Number(data.known_count) || items.filter((i) => i.known).length;
  const totalTxt =
    Number.isFinite(Number(data.total)) && Number(data.total) > 0
      ? ` · about ${formatMoney(data.total, currency)}`
      : "";
  els.receiptSummary.textContent = `${known} of ${items.length} recognised${totalTxt}.`;

  els.receiptList.innerHTML = "";
  items.forEach((item, idx) => {
    els.receiptList.appendChild(buildReceiptRow(item, idx, currency));
  });
  updateReceiptImportHint();
}

function buildReceiptRow(item, idx, currency) {
  const row = document.createElement("label");
  row.className = "receipt-row";
  row.htmlFor = `receipt-item-${idx}`;

  const check = document.createElement("input");
  check.type = "checkbox";
  check.className = "receipt-check";
  check.id = `receipt-item-${idx}`;
  check.checked = true;
  check.dataset.idx = String(idx);
  check.addEventListener("change", updateReceiptImportHint);

  const main = document.createElement("div");
  main.className = "receipt-main";

  const head = document.createElement("div");
  head.className = "receipt-head";
  const name = document.createElement("span");
  name.className = "receipt-name";
  name.textContent = item.name || item.token || "Item";
  head.appendChild(name);
  const qty = Number(item.qty);
  if (Number.isFinite(qty) && qty > 1) {
    const q = document.createElement("span");
    q.className = "receipt-qty";
    q.textContent = `×${qty}`;
    head.appendChild(q);
  }
  if (!item.known) {
    const tag = document.createElement("span");
    tag.className = "receipt-unsure-tag";
    tag.textContent = "unsure";
    head.appendChild(tag);
  }
  main.appendChild(head);
  if (item.raw && item.raw !== item.name) {
    const raw = document.createElement("p");
    raw.className = "receipt-raw muted small";
    raw.textContent = item.raw;
    main.appendChild(raw);
  }

  const side = document.createElement("div");
  side.className = "receipt-side";
  const price = Number(item.price);
  if (Number.isFinite(price) && price > 0) {
    const cost = document.createElement("span");
    cost.className = "receipt-cost";
    cost.textContent = formatMoney(price, currency);
    side.appendChild(cost);
  }

  row.append(check, main, side);
  return row;
}

function checkedReceiptItems() {
  const boxes = els.receiptList.querySelectorAll(".receipt-check");
  const picked = [];
  boxes.forEach((box) => {
    if (box.checked) {
      const item = lastReceipt.items[Number(box.dataset.idx)];
      if (item) picked.push(item);
    }
  });
  return picked;
}

function updateReceiptImportHint() {
  const picked = checkedReceiptItems();
  els.receiptImport.disabled = picked.length === 0;
  const units = picked.reduce((sum, i) => sum + (Number(i.qty) > 0 ? Number(i.qty) : 1), 0);
  els.receiptImportHint.textContent = picked.length
    ? `${picked.length} item${picked.length === 1 ? "" : "s"} · ${units} unit${units === 1 ? "" : "s"}`
    : "Tick at least one item.";
}

async function importReceipt() {
  const picked = checkedReceiptItems();
  if (!picked.length) return;
  const items = picked.map((i) => ({ name: i.name, qty: Number(i.qty) > 0 ? Number(i.qty) : 1 }));
  els.receiptImport.disabled = true;
  els.receiptImport.textContent = "Adding…";
  try {
    const response = await fetch("/api/receipt/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items }),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      showReceiptError((payload && payload.error) || "Couldn't add those items.");
      return;
    }
    const added = Number(payload && payload.added) || items.length;
    const units = Number(payload && payload.units) || 0;
    els.receiptAdded.textContent = `✓ Added ${added} item${added === 1 ? "" : "s"}${
      units ? ` (${units} unit${units === 1 ? "" : "s"})` : ""
    } to your fridge.`;
    els.receiptAdded.classList.remove("cook-error");
    els.receiptAdded.hidden = false;
    // Reset the form; the server broadcast refreshes the fridge, but refresh locally too.
    clearReceipt();
    refreshScopes(["inventory", "nutrition"]);
  } catch (_err) {
    showReceiptError("Couldn't reach the server to add those items.");
  } finally {
    els.receiptImport.disabled = false;
    els.receiptImport.textContent = "Add to fridge";
  }
}

function clearReceipt() {
  els.receiptText.value = "";
  els.receiptResult.hidden = true;
  els.receiptList.innerHTML = "";
  els.receiptError.hidden = true;
  els.receiptClear.hidden = true;
  lastReceipt = { items: [], currency: "₹" };
}

function showReceiptError(message) {
  els.receiptError.textContent = message;
  els.receiptError.hidden = false;
}
