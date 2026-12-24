/* Frost frontend — Shopping list and smart restock.
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

// --- Shopping list --------------------------------------------------------------
async function loadShopping() {
  try {
    const response = await fetch("/api/shopping");
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      showShopMsg((payload && payload.error) || "Couldn't load your shopping list.", true);
      return;
    }
    renderShopping((payload && payload.items) || []);
  } catch (_err) {
    showShopMsg("Couldn't reach the server to load your shopping list.", true);
  }
}

function renderShopping(items) {
  els.shopList.innerHTML = "";
  for (const item of items) {
    const row = document.createElement("li");
    row.className = item.done ? "shop-item done" : "shop-item";

    const label = document.createElement("label");
    label.className = "shop-check";
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = Boolean(item.done);
    box.addEventListener("change", () => toggleShopping(item.id, box.checked));
    const text = document.createElement("span");
    text.className = "shop-text";
    const name = document.createElement("span");
    name.className = "shop-name";
    name.textContent = item.qty ? `${item.name} (${item.qty})` : item.name;
    text.appendChild(name);
    if (item.reason) {
      const why = document.createElement("span");
      why.className = "shop-reason muted small";
      why.textContent = item.reason;
      text.appendChild(why);
    }
    label.append(box, text);

    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "chip-x";
    remove.textContent = "×";
    remove.setAttribute("aria-label", `Remove ${item.name}`);
    remove.addEventListener("click", () => deleteShopping(item.id));

    row.append(label, remove);
    els.shopList.appendChild(row);
  }
  const open = items.filter((i) => !i.done).length;
  els.shopEmpty.hidden = items.length > 0;
  els.shopCount.hidden = open === 0;
  els.shopCount.textContent = String(open);
  els.shopClear.hidden = !items.some((i) => i.done);
  updateCartBadges(open); // keep the sidebar + bottom-bar Cart badges in sync
  els.shopShare.hidden = open === 0;
  if (open) refreshShareText();
}

// --- Share: grouped by aisle, sent via WhatsApp or copied -----------------------
let shareText = "";

async function refreshShareText() {
  try {
    const response = await fetch("/api/shopping/share");
    const payload = await response.json().catch(() => null);
    if (!response.ok || !payload) return;
    shareText = payload.text || "";
    // wa.me opens WhatsApp with the text filled in; the user picks who to send it to.
    els.shopWhatsapp.href = `https://wa.me/?text=${encodeURIComponent(shareText)}`;
  } catch (_err) {
    // sharing is optional — leave the old text
  }
}

els.shopCopy.addEventListener("click", async () => {
  if (!shareText) await refreshShareText();
  try {
    await navigator.clipboard.writeText(shareText);
    els.shopShareMsg.textContent = "Copied, grouped by aisle.";
  } catch (_err) {
    els.shopShareMsg.textContent = "Couldn't copy. Your browser blocked it.";
  }
  setTimeout(() => { els.shopShareMsg.textContent = ""; }, 2500);
});

async function addShoppingItem(event) {
  event.preventDefault();
  const name = els.shopInput.value.trim();
  if (!name) return;
  try {
    const response = await fetch("/api/shopping", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      showShopMsg((payload && payload.error) || "Couldn't add that.", true);
      return;
    }
    els.shopInput.value = "";
    const refused = (payload && payload.refused_for_allergy) || [];
    if (refused.length) showShopMsg(`Not added — household allergy: ${refused.join(", ")}.`, true);
    else if (payload && !(payload.added || []).length) showShopMsg(`${name} is already on the list.`);
    else els.shopMsg.hidden = true;
    loadShopping();
  } catch (_err) {
    showShopMsg("Couldn't reach the server to update your list.", true);
  }
}

async function toggleShopping(id, done) {
  await shoppingRequest(
    fetch(`/api/shopping/${Number(id)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ done }),
    })
  );
}

async function deleteShopping(id) {
  await shoppingRequest(fetch(`/api/shopping/${Number(id)}`, { method: "DELETE" }));
}

async function clearBoughtShopping() {
  await shoppingRequest(fetch("/api/shopping?done=1", { method: "DELETE" }));
}

async function shoppingRequest(request) {
  try {
    const response = await request;
    if (!response.ok) {
      const payload = await response.json().catch(() => null);
      showShopMsg((payload && payload.error) || "Couldn't update your list.", true);
    } else {
      els.shopMsg.hidden = true;
    }
  } catch (_err) {
    showShopMsg("Couldn't reach the server to update your list.", true);
  }
  loadShopping(); // always re-read: the list on screen should match the server
}

function showShopMsg(message, isError) {
  els.shopMsg.textContent = message;
  els.shopMsg.classList.toggle("inline-error", Boolean(isError));
  els.shopMsg.hidden = false;
}

// --- Smart restock (Cart tab) ---------------------------------------------------
// Predicts which staples are running low from real usage history (the waste log) and lets
// the user drop them straight onto the shopping list below.
let lastRestockItems = [];

async function loadRestock() {
  if (!els.restockCard) return;
  try {
    const response = await fetch("/api/restock");
    if (!response.ok) {
      els.restockCard.hidden = true; // the card is a bonus — hide quietly if it can't load
      return;
    }
    const payload = await response.json().catch(() => null);
    renderRestock(payload || {});
  } catch (_err) {
    els.restockCard.hidden = true;
  }
}

function renderRestock(data) {
  const items = Array.isArray(data.items) ? data.items : [];
  const currency = data.currency || "₹";
  lastRestockItems = items;

  // Nothing worth nudging and no history yet → keep the card out of the way entirely,
  // and clear any leftover rows so a re-open doesn't flash a stale "running low" list.
  if (!items.length) {
    els.restockCard.hidden = true;
    els.restockAdded.hidden = true;
    els.restockList.innerHTML = "";
    els.restockCount.hidden = true;
    els.restockCount.textContent = "";
    els.restockAddall.hidden = true;
    els.restockHeadline.textContent = "";
    return;
  }
  els.restockCard.hidden = false;
  els.restockAdded.hidden = true;

  els.restockHeadline.textContent = data.headline || "";
  els.restockCount.hidden = false;
  els.restockCount.textContent = String(items.length);
  els.restockAddall.hidden = items.length < 2;

  els.restockList.innerHTML = "";
  for (const item of items) {
    els.restockList.appendChild(buildRestockRow(item, currency));
  }
}

function buildRestockRow(item, currency) {
  const row = document.createElement("div");
  row.className = "restock-row";

  const main = document.createElement("div");
  main.className = "restock-main";

  const head = document.createElement("div");
  head.className = "restock-head";
  const name = document.createElement("span");
  name.className = "restock-name";
  name.textContent = item.name || item.token || "";
  const badge = document.createElement("span");
  const status = item.status === "out" ? "out" : "low";
  badge.className = `restock-badge restock-${status}`;
  badge.textContent = status === "out" ? "Out" : "Low";
  head.append(name, badge);

  const reason = document.createElement("p");
  reason.className = "restock-reason muted small";
  reason.textContent = item.reason || "";
  main.append(head, reason);

  const side = document.createElement("div");
  side.className = "restock-side";
  const price = Number(item.est_cost);
  if (Number.isFinite(price) && price > 0) {
    const cost = document.createElement("span");
    cost.className = "restock-cost";
    cost.textContent = `~${formatMoney(price, currency)}`;
    side.appendChild(cost);
  }
  const add = document.createElement("button");
  add.type = "button";
  add.className = "btn btn-secondary btn-sm restock-add";
  add.textContent = "Add";
  add.setAttribute("aria-label", `Add ${item.name} to shopping list`);
  add.addEventListener("click", () => addRestockToList([item.name], add));
  side.appendChild(add);

  row.append(main, side);
  return row;
}

// POST one or more restock suggestions onto the shopping list, then refresh both the list
// and the nudge (the added items drop off it). Mirrors addPlanShoppingToList.
async function addRestockToList(names, triggerBtn) {
  const items = (names || []).filter(Boolean).map((name) => ({ name }));
  if (!items.length) return;
  if (triggerBtn) triggerBtn.disabled = true;
  try {
    const response = await fetch("/api/shopping", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items }),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      showRestockAdded((payload && payload.error) || "Couldn't add that to your list.", true);
      return;
    }
    const added = (payload && payload.added) || [];
    const refused = (payload && payload.refused_for_allergy) || [];
    if (refused.length) {
      showRestockAdded(`Not added — household allergy: ${refused.join(", ")}.`, true);
    } else if (!added.length) {
      showRestockAdded("Already on your list.");
    } else {
      const label = added.length === 1 ? added[0] : `${added.length} items`;
      showRestockAdded(`Added ${label} to your shopping list.`);
    }
    loadShopping();
    loadRestock();
  } catch (_err) {
    showRestockAdded("Couldn't reach the server to update your list.", true);
  } finally {
    if (triggerBtn) triggerBtn.disabled = false;
  }
}

function addAllRestock() {
  addRestockToList(lastRestockItems.map((i) => i.name), els.restockAddall);
}

function showRestockAdded(message, isError) {
  els.restockAdded.textContent = message;
  els.restockAdded.classList.toggle("cook-error", Boolean(isError));
  els.restockAdded.hidden = false;
}
