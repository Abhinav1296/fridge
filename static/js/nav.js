/* Frost frontend — Destination switching, phone sheet, theme toggle and ambient frost.
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

// --- Destination switching --------------------------------------------------
// One entry point drives every nav surface. It shows the chosen destination, mirrors
// the selection onto the sidebar / bottom bar / more-sheet, scopes the cameras to
// where they live, and lazily loads each view's data the same way the old tabs did.
function activateDest(which) {
  if (!els.dests[which]) which = "fridge";
  destsSeen.add(which);

  for (const [name, node] of Object.entries(els.dests)) {
    if (node) node.hidden = name !== which;
  }
  for (const item of els.destItems) {
    item.classList.toggle("active", item.dataset.dest === which);
  }
  closeMoreSheet();

  // Cameras are scoped to their home view: the webcam to Scan→Webcam, the barcode
  // scanner to Plan→Nutrition. Leaving either releases the stream.
  if (!(which === "scan" && scanMode === "webcam")) stopCamera();
  if (!(which === "plan" && activeSub.plan === "nutrition")) stopBarcodeScan();

  switch (which) {
    case "fridge":
      loadFridge();
      loadBriefing();
      break;
    case "recipes":
      loadPerishables();
      loadSuggestions();
      break;
    case "scan":
      applyScanMode();
      break;
    case "cart":
      loadShopping();
      loadRestock();
      break;
    case "chef":
      if (!chefLoadedOnce) {
        chefLoadedOnce = true;
        loadMemory();
      }
      syncActions();
      els.chefInput.focus();
      break;
    case "plan":
      applySub("plan");
      break;
    case "insights":
      applySub("insights");
      break;
  }
}

// Sub-navigation inside Plan and Insights. `sub` (optional) switches the active view;
// with no argument it just (re)applies the current one — used when entering the dest.
function applySub(group, sub) {
  if (sub) activeSub[group] = sub;
  const current = activeSub[group];

  if (group === "plan") {
    els.panelPlan.hidden = current !== "plan";
    els.panelNutrition.hidden = current !== "nutrition";
    if (current !== "nutrition") stopBarcodeScan(); // scanner lives in Nutrition
    if (current === "plan" && !planLoadedOnce) {
      // Solve automatically on first open; afterwards the user rebuilds explicitly.
      planLoadedOnce = true;
      loadPlan();
    } else if (current === "nutrition" && !nutritionLoadedOnce) {
      nutritionLoadedOnce = true;
      loadNutrition();
    }
  } else if (group === "insights") {
    els.panelAnalytics.hidden = current !== "analytics";
    els.panelHistory.hidden = current !== "history";
    if (current === "analytics") {
      if (!analyticsLoadedOnce) {
        analyticsLoadedOnce = true;
        loadAnalytics();
      }
    } else if (current === "history") {
      loadHistory();
    }
  }

  for (const item of els.subItems) {
    if (item.dataset.destSub !== group) continue;
    const on = item.dataset.sub === current;
    item.classList.toggle("active", on);
    item.setAttribute("aria-selected", String(on));
  }
}

// Scan source (Upload | Webcam) — merged into one destination via a segmented control.
function setScanMode(mode) {
  scanMode = mode === "webcam" ? "webcam" : "upload";
  applyScanMode();
}

function applyScanMode() {
  els.panelUpload.hidden = scanMode !== "upload";
  els.panelWebcam.hidden = scanMode !== "webcam";
  if (scanMode !== "webcam") stopCamera();
  for (const item of els.scanModeItems) {
    const on = item.dataset.mode === scanMode;
    item.classList.toggle("active", on);
    item.setAttribute("aria-selected", String(on));
  }
  els.captureExtras.hidden = false;
  if (typeof renderPreview === "function" && state.photos.length) renderPreview();
}

// --- Phone "more" sheet (Plan / Insights live here on small screens) --------
function openMoreSheet() {
  if (els.moreSheet) els.moreSheet.hidden = false;
  if (els.sheetOverlay) els.sheetOverlay.hidden = false;
  if (els.menuBtn) els.menuBtn.setAttribute("aria-expanded", "true");
}
function closeMoreSheet() {
  if (els.moreSheet) els.moreSheet.hidden = true;
  if (els.sheetOverlay) els.sheetOverlay.hidden = true;
  if (els.menuBtn) els.menuBtn.setAttribute("aria-expanded", "false");
}

// --- Theme (manual light/dark toggle, persisted; light by default) ----------
function updateThemeColor() {
  const meta = document.querySelector('meta[name="theme-color"]');
  if (!meta) return;
  const dark = document.documentElement.getAttribute("data-theme") === "dark";
  meta.setAttribute("content", dark ? "#071523" : "#eaf6ff");
}
function initTheme() {
  let saved = null;
  try {
    saved = localStorage.getItem("frost-theme");
  } catch (_e) {
    /* storage blocked (private mode) — fall back to the light default */
  }
  if (saved === "dark" || saved === "light") {
    document.documentElement.setAttribute("data-theme", saved);
  }
  const toggle = () => {
    const next =
      document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try {
      localStorage.setItem("frost-theme", next);
    } catch (_e) {
      /* ignore — the toggle still works for this session */
    }
    updateThemeColor();
  };
  if (els.themeToggle) els.themeToggle.addEventListener("click", toggle);
  if (els.themeToggleM) els.themeToggleM.addEventListener("click", toggle);
  updateThemeColor();
}

// --- Frost particles (ambient snow drifting behind the glass) ---------------
function initFrost() {
  const canvas = els.frostCanvas;
  if (!canvas || !canvas.getContext) return;
  const reduce =
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduce) return; // honour the OS "reduce motion" setting — no particles at all
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  let w = 0;
  let h = 0;
  let flakes = [];
  const COUNT = 70;

  function resize() {
    w = window.innerWidth;
    h = window.innerHeight;
    canvas.width = Math.floor(w * dpr);
    canvas.height = Math.floor(h * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  function make() {
    return {
      x: Math.random() * w,
      y: Math.random() * h,
      r: Math.random() * 2.2 + 0.6,
      vy: Math.random() * 0.5 + 0.15,
      vx: (Math.random() - 0.5) * 0.35,
      a: Math.random() * 0.5 + 0.25,
      drift: Math.random() * Math.PI * 2,
    };
  }
  function tick() {
    ctx.clearRect(0, 0, w, h);
    const dark = document.documentElement.getAttribute("data-theme") === "dark";
    ctx.fillStyle = dark ? "#bcdcff" : "#7fb8ff";
    for (const f of flakes) {
      f.drift += 0.01;
      f.y += f.vy;
      f.x += f.vx + Math.sin(f.drift) * 0.25;
      if (f.y > h + 5) {
        f.y = -5;
        f.x = Math.random() * w;
      }
      if (f.x > w + 5) f.x = -5;
      else if (f.x < -5) f.x = w + 5;
      ctx.globalAlpha = f.a;
      ctx.beginPath();
      ctx.arc(f.x, f.y, f.r, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
    frostRaf = requestAnimationFrame(tick);
  }

  resize();
  flakes = Array.from({ length: COUNT }, make);
  window.addEventListener("resize", resize);
  // Pause the loop while the tab is hidden, resume when it returns.
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      if (frostRaf) cancelAnimationFrame(frostRaf);
      frostRaf = null;
    } else if (!frostRaf) {
      frostRaf = requestAnimationFrame(tick);
    }
  });
  frostRaf = requestAnimationFrame(tick);
}

// Keep the Cart nav badges (sidebar + bottom bar) in sync with the open-item count.
function updateCartBadges(count) {
  for (const badge of [els.navCartCount, els.tabbarCartCount]) {
    if (!badge) continue;
    badge.hidden = count <= 0;
    badge.textContent = String(count);
  }
}

// Wire every nav surface with delegated handlers (they all share [data-*] attributes).
for (const item of els.destItems) {
  item.addEventListener("click", () => activateDest(item.dataset.dest));
}
for (const item of els.subItems) {
  item.addEventListener("click", () => applySub(item.dataset.destSub, item.dataset.sub));
}
for (const item of els.scanModeItems) {
  item.addEventListener("click", () => setScanMode(item.dataset.mode));
}
if (els.menuBtn) els.menuBtn.addEventListener("click", openMoreSheet);
if (els.sheetOverlay) els.sheetOverlay.addEventListener("click", closeMoreSheet);
