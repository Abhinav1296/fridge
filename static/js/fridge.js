/* Frost frontend — My Fridge inventory and scan history.
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

// --- Fridge (current inventory) ---------------------------------------------
async function loadFridge() {
  els.fridgeError.hidden = true;
  els.fridgeEmpty.hidden = true;
  els.fridgeBody.hidden = true;
  els.fridgeLoading.hidden = false;

  try {
    const response = await fetch("/api/current");
    let payload;
    try {
      payload = await response.json();
    } catch (_e) {
      payload = null;
    }

    if (!response.ok) {
      els.fridgeError.textContent =
        (payload && payload.error) || "Couldn't load your fridge right now.";
      els.fridgeError.hidden = false;
      return;
    }

    const scan = payload && payload.scan;
    if (!scan) {
      els.fridgeAsof.textContent = "Your most recent scan is your current inventory.";
      els.fridgeEmpty.hidden = false;
      return;
    }
    renderFridge(scan);
  } catch (_err) {
    els.fridgeError.textContent = "Couldn't reach the server to load your fridge.";
    els.fridgeError.hidden = false;
  } finally {
    els.fridgeLoading.hidden = true;
    loadExpiry();
  }
}

// --- Eat-by calendar -------------------------------------------------------------
async function loadExpiry() {
  try {
    const response = await fetch("/api/expiry?days=7");
    if (!response.ok) return; // the calendar is a bonus — stay quiet
    const data = await response.json().catch(() => null);
    if (data) renderExpiry(data);
  } catch (_err) {
    // ignore
  }
}

function renderExpiry(data) {
  const days = Array.isArray(data.days) ? data.days : [];
  const overdue = Array.isArray(data.overdue) ? data.overdue : [];
  const any = overdue.length || days.some((d) => d.items && d.items.length);
  els.expiryCal.hidden = !any;
  if (!any) return;
  els.expiryOverdue.hidden = overdue.length === 0;
  els.expiryOverdue.textContent = overdue.length
    ? `Past their date: ${overdue.map((e) => e.name).join(", ")}`
    : "";
  els.expiryLater.textContent = data.later_count ? `+${data.later_count} later` : "";
  els.expiryDays.innerHTML = "";
  for (const day of days) {
    const li = document.createElement("li");
    li.className = "expiry-day" + (day.items.length ? "" : " empty");
    const head = document.createElement("span");
    head.className = "expiry-day-label";
    head.textContent = day.label;
    li.appendChild(head);
    const list = document.createElement("ul");
    list.className = "expiry-items";
    for (const item of day.items) {
      const chip = document.createElement("li");
      chip.className = `expiry-item${item.estimated ? " est" : ""}${item.freshness === "spoiled" ? " bad" : ""}`;
      if (item.estimated) {
        const mark = document.createElement("span");
        mark.setAttribute("aria-hidden", "true");
        mark.textContent = "~ ";
        chip.appendChild(mark);
      }
      chip.append(item.name);
      const why = document.createElement("span");
      why.className = "sr-only";
      why.textContent = item.estimated ? " (estimated from the scan)" : " (your use-by date)";
      chip.appendChild(why);
      list.appendChild(chip);
    }
    if (!day.items.length) {
      const none = document.createElement("li");
      none.className = "expiry-none muted small";
      none.textContent = "—";
      list.appendChild(none);
    }
    li.appendChild(list);
    els.expiryDays.appendChild(li);
  }
}

function renderFridge(scan) {
  const items = Array.isArray(scan.items) ? scan.items : [];
  const unidentified = Array.isArray(scan.unidentified) ? scan.unidentified : [];

  els.fridgeSummary.innerHTML = "";
  els.fridgeGroups.innerHTML = "";
  els.fridgeCallout.hidden = true;

  // "As of" header line.
  els.fridgeAsof.textContent =
    `As of ${formatTimestamp(scan.created_at)} · ${sourceLabel(scan.source)}`;
  // Signal when the view reflects meals marked cooked since the last scan.
  if (scan.adjusted_for_consumption) {
    els.fridgeAsof.textContent += " · adjusted after cooking";
  }

  // Headline count (distinct entries, matching the History tab).
  const total = items.length;
  const totalEl = document.createElement("div");
  totalEl.className = "fridge-total";
  totalEl.textContent = `${total} ${total === 1 ? "item" : "items"} in your fridge`;
  els.fridgeSummary.appendChild(totalEl);

  // Freshness breakdown pills (non-zero only, in a stable order).
  const counts = {};
  for (const f of FRESHNESS_ORDER) counts[f] = 0;
  for (const item of items) {
    const f = FRESHNESS_LABELS[item.freshness] ? item.freshness : "unknown";
    counts[f] += 1;
  }
  const freshRow = document.createElement("div");
  freshRow.className = "fridge-freshness";
  for (const f of FRESHNESS_ORDER) {
    if (!counts[f]) continue;
    const pill = document.createElement("span");
    pill.className = `badge badge-${f}`;
    pill.textContent = `${FRESHNESS_LABELS[f]} ${counts[f]}`;
    freshRow.appendChild(pill);
  }
  if (freshRow.children.length) els.fridgeSummary.appendChild(freshRow);

  // "Use these first" callout for spoiled / use-soon items.
  const urgent = [];
  if (counts.spoiled) urgent.push(`${counts.spoiled} spoiled`);
  if (counts.use_soon) urgent.push(`${counts.use_soon} to use soon`);
  if (urgent.length) {
    els.fridgeCallout.className =
      `fridge-callout ${counts.spoiled ? "fridge-callout-spoiled" : "fridge-callout-soon"}`;
    els.fridgeCallout.textContent = `⚠️ Use these first — ${urgent.join(" · ")}.`;
    els.fridgeCallout.hidden = false;
  }

  // Items grouped by category.
  if (total === 0) {
    const none = document.createElement("p");
    none.className = "muted";
    none.textContent = "No food items were in the latest scan.";
    els.fridgeGroups.appendChild(none);
  } else {
    for (const { category, groupItems } of groupByCategory(items)) {
      const section = document.createElement("div");
      section.className = "fridge-group";

      const title = document.createElement("h3");
      title.className = "section-title fridge-group-title";
      title.textContent = category;
      const pill = document.createElement("span");
      pill.className = "count-pill";
      pill.textContent = String(groupItems.length);
      title.appendChild(pill);
      section.appendChild(title);

      const grid = document.createElement("div");
      grid.className = "cards";
      for (const item of groupItems) grid.appendChild(buildItemCard(item));
      section.appendChild(grid);

      els.fridgeGroups.appendChild(section);
    }
  }

  // Prepare the "couldn't identify" note; the toggle governs whether it's shown.
  fridgeHasUnidentified = unidentified.length > 0;
  if (fridgeHasUnidentified) {
    const n = unidentified.length;
    els.fridgeUnidentified.textContent =
      `${n} item${n === 1 ? "" : "s"} in the latest scan couldn't be identified — see the History tab for details.`;
  }

  // Offer the "Show all items" collapse only when there's a grouped list to hide;
  // an empty fridge just shows its "no items" message. Reset to expanded each render.
  if (total > 0) {
    els.fridgeToggle.hidden = false;
    setFridgeItemsOpen(true);
  } else {
    els.fridgeToggle.hidden = true;
    els.fridgeGroups.hidden = false;
    els.fridgeUnidentified.hidden = !fridgeHasUnidentified;
  }

  els.fridgeBody.hidden = false;
}

// Expand/collapse the My Fridge item list (groups + the unidentified note), keeping the
// toggle's label and aria state in sync. The summary and callout stay visible either way.
function setFridgeItemsOpen(open) {
  fridgeItemsOpen = open;
  els.fridgeToggle.setAttribute("aria-expanded", String(open));
  els.fridgeToggle.textContent = open ? "Hide items ▴" : "Show all items ▾";
  els.fridgeGroups.hidden = !open;
  els.fridgeUnidentified.hidden = !(open && fridgeHasUnidentified);
}

// Group items by category, ordering known categories first then any extras A→Z.
function groupByCategory(items) {
  const map = new Map();
  for (const item of items) {
    const cat = (item.category && String(item.category).trim().toLowerCase()) || "other";
    if (!map.has(cat)) map.set(cat, []);
    map.get(cat).push(item);
  }
  const known = CATEGORY_ORDER.filter((c) => map.has(c));
  const extras = [...map.keys()].filter((c) => !CATEGORY_ORDER.includes(c)).sort();
  return [...known, ...extras].map((category) => ({
    category,
    groupItems: map.get(category),
  }));
}

// --- History ----------------------------------------------------------------
async function loadHistory() {
  els.historyError.hidden = true;
  els.historyEmpty.hidden = true;
  els.historyList.innerHTML = "";
  els.historyLoading.hidden = false;

  try {
    const response = await fetch("/api/history");
    let payload;
    try {
      payload = await response.json();
    } catch (_e) {
      payload = null;
    }

    if (!response.ok) {
      els.historyError.textContent =
        (payload && payload.error) || "Couldn't load history right now.";
      els.historyError.hidden = false;
      return;
    }

    const scans = (payload && Array.isArray(payload.scans)) ? payload.scans : [];
    if (scans.length === 0) {
      els.historyEmpty.hidden = false;
      return;
    }
    for (const scan of scans) {
      els.historyList.appendChild(buildScanEntry(scan));
    }
  } catch (_err) {
    els.historyError.textContent = "Couldn't reach the server to load history.";
    els.historyError.hidden = false;
  } finally {
    els.historyLoading.hidden = true;
  }
}

function buildScanEntry(scan) {
  const items = Array.isArray(scan.items) ? scan.items : [];
  const unidentified = Array.isArray(scan.unidentified) ? scan.unidentified : [];

  const entry = document.createElement("div");
  entry.className = "scan-entry";

  // Header: timestamp (local) + source + item count.
  const head = document.createElement("div");
  head.className = "scan-head";

  const when = document.createElement("span");
  when.className = "scan-when";
  when.textContent = formatTimestamp(scan.created_at);

  const meta = document.createElement("span");
  meta.className = "scan-meta muted small";
  const count = items.length;
  meta.textContent = `${sourceLabel(scan.source)} · ${count} ${count === 1 ? "item" : "items"}`;

  head.append(when, meta);
  entry.appendChild(head);

  // Quick peek: item chips (name ×count) with a freshness dot.
  if (items.length > 0) {
    const list = document.createElement("div");
    list.className = "scan-items";
    for (const item of items) {
      const freshness = FRESHNESS_LABELS[item.freshness] ? item.freshness : "unknown";
      const chip = document.createElement("span");
      chip.className = `badge badge-${freshness}`;
      const qty = Number.isFinite(item.count) ? item.count : 1;
      chip.textContent = `${item.name || "item"} ×${qty}`;
      chip.title = `${FRESHNESS_LABELS[freshness]}${item.category ? " · " + item.category : ""}`;
      list.appendChild(chip);
    }
    entry.appendChild(list);
  } else {
    const none = document.createElement("p");
    none.className = "muted small";
    none.textContent = "No food items detected in this scan.";
    entry.appendChild(none);
  }

  if (unidentified.length > 0) {
    const note = document.createElement("p");
    note.className = "muted small scan-unidentified";
    note.textContent = `${unidentified.length} item${unidentified.length === 1 ? "" : "s"} needed your input.`;
    entry.appendChild(note);
  }

  // Expandable detail: everything in this particular image, grouped by category
  // (Vegetables, Fruit, Dairy, …) with full cards, plus any unidentified objects.
  if (items.length > 0 || unidentified.length > 0) {
    const detail = document.createElement("div");
    detail.className = "scan-detail";
    detail.id = `scan-detail-${scan.id}`;
    detail.hidden = true;

    for (const { category, groupItems } of groupByCategory(items)) {
      detail.appendChild(
        buildDetailGroup(category, groupItems.length, groupItems.map(buildItemCard))
      );
    }
    if (unidentified.length > 0) {
      detail.appendChild(
        buildDetailGroup("Needs your input", unidentified.length, unidentified.map(buildUnidentifiedCard))
      );
    }

    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "scan-toggle";
    toggle.setAttribute("aria-controls", detail.id);
    const setLabel = (open) => {
      toggle.setAttribute("aria-expanded", String(open));
      toggle.textContent = open ? "Hide items ▴" : "Show all items ▾";
    };
    setLabel(false);
    toggle.addEventListener("click", () => setLabel((detail.hidden = !detail.hidden) === false));

    entry.append(toggle, detail);
  }

  return entry;
}

// One labelled category block inside a scan's expanded detail: a heading with a count
// pill and a grid of the given cards.
function buildDetailGroup(label, count, cards) {
  const group = document.createElement("div");
  group.className = "scan-detail-group";

  const title = document.createElement("h4");
  title.className = "scan-detail-title";
  title.textContent = label;
  const pill = document.createElement("span");
  pill.className = "count-pill";
  pill.textContent = String(count);
  title.appendChild(pill);
  group.appendChild(title);

  const grid = document.createElement("div");
  grid.className = "cards";
  for (const card of cards) grid.appendChild(card);
  group.appendChild(grid);

  return group;
}

function formatTimestamp(iso) {
  if (!iso) return "Unknown time";
  const date = new Date(iso);
  if (isNaN(date.getTime())) return iso;
  // Render in the viewer's local time zone.
  return date.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

// A short label for how a scan's image arrived: upload or webcam.
function sourceLabel(source) {
  if (source === "webcam") return "📷 Webcam";
  if (source === "telegram") return "💬 Telegram";
  if (source === "receipt") return "🧾 Receipt";
  return "⬆️ Upload";
}
