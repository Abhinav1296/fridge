/* Frost frontend — Nutrition dashboard and barcode scanner.
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

// --- Nutrition (Open Food Facts dashboard + barcode scanner) ----------------
async function loadNutrition() {
  els.nutriError.hidden = true;
  els.nutriBody.hidden = true;
  els.nutriLoading.hidden = false;

  try {
    const response = await fetch("/api/nutrition");
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      els.nutriError.textContent =
        (payload && payload.error) || "Couldn't load nutrition right now.";
      els.nutriError.hidden = false;
      return;
    }
    renderNutrition(payload || {});
  } catch (_err) {
    els.nutriError.textContent = "Couldn't reach the server to load nutrition.";
    els.nutriError.hidden = false;
  } finally {
    els.nutriLoading.hidden = true;
  }
}

function renderNutrition(data) {
  const items = Array.isArray(data.items) ? data.items : [];
  const totals = data.totals || {};
  const coverage = data.coverage || {};
  const tracked = Number.isFinite(coverage.tracked) ? coverage.tracked : items.length;
  const withData = Number.isFinite(coverage.with_data) ? coverage.with_data : 0;

  // --- Metric tiles: coverage first, then summed macros ---
  els.nutriMetrics.innerHTML = "";
  els.nutriMetrics.appendChild(
    buildStat(`${withData}/${tracked}`, "Ingredients with data", "plan-stat-solver")
  );
  els.nutriMetrics.appendChild(buildStat(fmtNum(totals.kcal), "kcal"));
  els.nutriMetrics.appendChild(buildStat(`${fmtNum(totals.protein_g)} g`, "Protein"));
  els.nutriMetrics.appendChild(buildStat(`${fmtNum(totals.carbs_g)} g`, "Carbs"));
  els.nutriMetrics.appendChild(buildStat(`${fmtNum(totals.fat_g)} g`, "Fat"));

  // --- Per-ingredient table / empty state ---
  els.nutriTable.innerHTML = "";
  if (tracked === 0) {
    els.nutriEmpty.hidden = false;
    els.nutriTableSection.hidden = true;
  } else {
    els.nutriEmpty.hidden = true;
    els.nutriCount.textContent = String(items.length);
    // Header row, then one row per ingredient.
    els.nutriTable.appendChild(buildNutriRow(
      { name: "Ingredient", kcal: "kcal", protein_g: "Protein", carbs_g: "Carbs", fat_g: "Fat" },
      { header: true }
    ));
    for (const item of items) els.nutriTable.appendChild(buildNutriRow(item));
    els.nutriTableSection.hidden = false;
  }

  els.nutriBody.hidden = false;
}

// One row of the per-ingredient nutrition table. `header:true` renders the label row and
// prints the given strings verbatim; data rows show macros or an em-dash when unknown.
function buildNutriRow(item, opts = {}) {
  const row = document.createElement("div");
  row.className = `nutri-row${opts.header ? " nutri-row-head" : ""}`;

  const name = document.createElement("span");
  name.className = "nutri-cell nutri-cell-name";
  name.textContent = item.name || "—";
  row.appendChild(name);

  const macros = opts.header
    ? [item.kcal, item.protein_g, item.carbs_g, item.fat_g]
    : [
        fmtMacro(item.kcal),
        fmtMacro(item.protein_g, "g"),
        fmtMacro(item.carbs_g, "g"),
        fmtMacro(item.fat_g, "g"),
      ];
  for (const value of macros) {
    const cell = document.createElement("span");
    cell.className = "nutri-cell nutri-cell-num";
    cell.textContent = value;
    row.appendChild(cell);
  }
  return row;
}

async function refreshNutrition() {
  if (nutritionBusy) return;
  nutritionBusy = true;
  els.nutriRefresh.disabled = true;
  const original = els.nutriRefresh.textContent;
  els.nutriRefresh.textContent = "Refreshing…";
  els.nutriError.hidden = true;

  try {
    const response = await fetch("/api/nutrition/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      els.nutriError.textContent =
        (payload && payload.error) || "Couldn't refresh nutrition right now.";
      els.nutriError.hidden = false;
      return;
    }
    await loadNutrition();
    showNutriSummary(payload || {});
  } catch (_err) {
    els.nutriError.textContent = "Couldn't reach the server to refresh nutrition.";
    els.nutriError.hidden = false;
  } finally {
    nutritionBusy = false;
    els.nutriRefresh.disabled = false;
    els.nutriRefresh.textContent = original;
  }
}

// Report what a refresh actually did, inline in the (green-styled) error banner slot.
function showNutriSummary(summary) {
  const updated = (summary.updated || []).length;
  const cached = (summary.cached || []).length;
  const notFound = (summary.not_found || []).length;
  const failed = (summary.failed || []).length;
  const parts = [];
  if (updated) parts.push(`${updated} updated`);
  if (cached) parts.push(`${cached} already had data`);
  if (notFound) parts.push(`${notFound} not on Open Food Facts`);
  if (failed) parts.push(`${failed} couldn't be fetched`);
  els.nutriError.textContent = parts.length
    ? `Refreshed: ${parts.join(" · ")}.`
    : "Nothing to refresh — no ingredients on hand yet.";
  els.nutriError.className = "error-banner nutri-notice";
  els.nutriError.hidden = false;
}

// --- Barcode scanner --------------------------------------------------------
async function lookupBarcode(event) {
  if (event) event.preventDefault();
  const code = (els.barcodeInput.value || "").replace(/\D/g, "");
  hideBarcodeError();
  if (code.length < 8 || code.length > 14) {
    showBarcodeError("Enter a barcode of 8–14 digits.");
    return;
  }

  els.barcodeLookup.disabled = true;
  els.barcodeResult.hidden = true;

  try {
    const response = await fetch("/api/barcode", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code }),
    });
    const payload = await response.json().catch(() => null);
    if (response.status === 404) {
      showBarcodeError("No product found for that barcode on Open Food Facts.");
      return;
    }
    if (!response.ok) {
      showBarcodeError((payload && payload.error) || "Couldn't look up that barcode.");
      return;
    }
    renderBarcodeProduct(payload || {});
    // A cached product may have added a nutrition row; refresh the dashboard if it's loaded.
    if (nutritionLoadedOnce) loadNutrition();
  } catch (_err) {
    showBarcodeError("Couldn't reach the server to look up that barcode.");
  } finally {
    els.barcodeLookup.disabled = false;
  }
}

function renderBarcodeProduct(data) {
  const product = data.product || {};
  els.barcodeResult.innerHTML = "";

  const card = document.createElement("div");
  card.className = "card barcode-card";

  const head = document.createElement("div");
  head.className = "card-head";
  const name = document.createElement("h3");
  name.className = "card-name";
  name.textContent = product.name || "Product";
  head.appendChild(name);
  card.appendChild(head);

  const meta = document.createElement("div");
  meta.className = "card-meta";
  if (product.brands) {
    const brand = document.createElement("span");
    brand.className = "chip";
    brand.textContent = product.brands;
    meta.appendChild(brand);
  }
  const codeChip = document.createElement("span");
  codeChip.className = "chip";
  codeChip.textContent = `#${product.code || ""}`;
  meta.appendChild(codeChip);
  card.appendChild(meta);

  if (data.has_nutrition) {
    const strip = document.createElement("div");
    strip.className = "plan-nutrition";
    strip.appendChild(buildStat(fmtNum(product.kcal), "kcal"));
    strip.appendChild(buildStat(`${fmtNum(product.protein_g)} g`, "Protein"));
    strip.appendChild(buildStat(`${fmtNum(product.carbs_g)} g`, "Carbs"));
    strip.appendChild(buildStat(`${fmtNum(product.fat_g)} g`, "Fat"));
    card.appendChild(strip);
    const note = document.createElement("p");
    note.className = "muted small";
    note.textContent = data.cached
      ? "Per 100 g. Saved to your nutrition data."
      : "Per 100 g.";
    card.appendChild(note);
  } else {
    const note = document.createElement("p");
    note.className = "muted small";
    note.textContent = "Open Food Facts has this product but no nutrition facts for it.";
    card.appendChild(note);
  }

  els.barcodeResult.appendChild(card);
  els.barcodeResult.hidden = false;
}

async function startBarcodeScan() {
  hideBarcodeError();
  if (!("BarcodeDetector" in window)) {
    showBarcodeError("This browser can't scan barcodes — type the number instead.");
    return;
  }
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    showBarcodeError("No camera available — type the barcode instead.");
    return;
  }

  let detector;
  try {
    detector = new window.BarcodeDetector({
      formats: ["ean_13", "ean_8", "upc_a", "upc_e", "code_128"],
    });
  } catch (_err) {
    showBarcodeError("Couldn't start the barcode scanner — type the number instead.");
    return;
  }

  try {
    barcodeStream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: "environment" },
      audio: false,
    });
  } catch (err) {
    if (err && (err.name === "NotAllowedError" || err.name === "SecurityError")) {
      showBarcodeError("Camera permission was denied — type the barcode instead.");
    } else if (err && err.name === "NotFoundError") {
      showBarcodeError("No camera was found — type the barcode instead.");
    } else {
      showBarcodeError("Couldn't start the camera — type the barcode instead.");
    }
    return;
  }

  els.barcodeVideo.srcObject = barcodeStream;
  els.barcodeCamera.hidden = false;
  els.barcodeScan.hidden = true;
  els.barcodeStop.hidden = false;
  barcodeScanning = true;

  const tick = async () => {
    if (!barcodeScanning) return;
    try {
      const codes = await detector.detect(els.barcodeVideo);
      if (codes && codes.length && codes[0].rawValue) {
        const value = codes[0].rawValue.replace(/\D/g, "");
        if (value.length >= 8) {
          els.barcodeInput.value = value;
          stopBarcodeScan();
          lookupBarcode();
          return;
        }
      }
    } catch (_err) {
      // A transient decode error is fine; keep scanning until the user stops.
    }
    barcodeRaf = requestAnimationFrame(tick);
  };
  barcodeRaf = requestAnimationFrame(tick);
}

function stopBarcodeScan() {
  barcodeScanning = false;
  if (barcodeRaf) {
    cancelAnimationFrame(barcodeRaf);
    barcodeRaf = null;
  }
  if (barcodeStream) {
    barcodeStream.getTracks().forEach((track) => track.stop());
    barcodeStream = null;
    els.barcodeVideo.srcObject = null;
  }
  els.barcodeCamera.hidden = true;
  els.barcodeStop.hidden = true;
  if ("BarcodeDetector" in window) els.barcodeScan.hidden = false;
}

function showBarcodeError(message) {
  els.barcodeError.textContent = message;
  els.barcodeError.hidden = false;
}

function hideBarcodeError() {
  els.barcodeError.hidden = true;
  els.barcodeError.textContent = "";
}

// Format an optional number for a metric tile: one decimal, or a dash when unknown.
function fmtNum(value) {
  if (value == null || value === "" || !Number.isFinite(Number(value))) return "—";
  const n = Number(value);
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
}

// Format an optional macro for a table cell, with an optional unit suffix.
function fmtMacro(value, unit) {
  if (value == null || value === "" || !Number.isFinite(Number(value))) return "—";
  const n = Number(value);
  const text = Number.isInteger(n) ? String(n) : n.toFixed(1);
  return unit ? `${text} ${unit}` : text;
}
