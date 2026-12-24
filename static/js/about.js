/* Frost frontend — About dialog (how it works, measured accuracy, architecture, live
 * status, team) and the skippable first-visit tour.
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

const aboutEls = {
  dialog: document.getElementById("about-dialog"),
  open: document.getElementById("about-open"),
  sheetOpen: document.getElementById("sheet-about"),
  close: document.getElementById("about-close"),
  status: document.getElementById("about-status-list"),
  team: document.getElementById("about-team"),
  teamList: document.getElementById("about-team-list"),
  replay: document.getElementById("about-tour"),
};

function pct(x) {
  return Number.isFinite(x) ? `${(x * 100).toFixed(1)}%` : "—";
}

function setAbout(key, text) {
  document.querySelectorAll(`[data-about="${key}"]`).forEach((el) => { el.textContent = text; });
}

async function openAbout() {
  if (typeof closeMoreSheet === "function") closeMoreSheet();
  if (typeof aboutEls.dialog.showModal === "function") {
    aboutEls.dialog.showModal();
  } else {
    aboutEls.dialog.setAttribute("open", "");
  }
  aboutEls.status.innerHTML = "<li class=\"muted\">Checking…</li>";
  try {
    const response = await fetch("/api/about");
    const data = await response.json();
    renderAbout(data);
  } catch (_err) {
    aboutEls.status.innerHTML = "";
    const li = document.createElement("li");
    li.textContent = "Couldn't reach the server.";
    aboutEls.status.appendChild(li);
  }
}

function renderAbout(data) {
  const emb = (data.embeddings || {}).cuisine_cv_accuracy || {};
  const cm = data.cuisine_model || {};
  setAbout("emb", pct(emb.nested_cv || emb.tuned_probe || emb.original_protocol));
  setAbout("cuisine1", pct(cm.top1));
  setAbout("cuisine3", pct(cm.top3));
  setAbout("indian", pct(cm.indian_recall));
  if (data.recipes && data.recipes.total) setAbout("recipes", data.recipes.total.toLocaleString("en-IN"));
  if (data.embeddings && data.embeddings.dim) setAbout("dim", String(data.embeddings.dim));

  const s = data.status || {};
  const rows = [
    ["Database", s.db === "ok" ? "ok" : "down", s.db === "ok" ? `connected (${s.backend})` : "not reachable"],
    ["Scan models", (s.vision_models || []).length ? "ok" : "off",
      (s.vision_models || []).length
        ? `${s.vision_models.length} in the fallback chain: ${s.vision_models.map((m) => m.model).join(" → ")}`
        : "no vision key configured"],
    ["Chef (assistant)", s.agent_configured ? "ok" : "off", s.agent_configured ? "ready" : "offline mode (rule-based)"],
    ["Telegram alerts", s.telegram === "ready" ? "ok" : "off", s.telegram === "ready" ? "ready" : "not set up"],
    ["Recipes", "ok", `${((data.recipes || {}).total || 0).toLocaleString("en-IN")} (${(data.recipes || {}).curated || 0} hand-written, ${(data.recipes || {}).imported || 0} imported)`],
  ];
  aboutEls.status.innerHTML = "";
  for (const [label, state, detail] of rows) {
    const li = document.createElement("li");
    li.className = `about-status-row ${state}`;
    const dot = document.createElement("span");
    dot.className = "about-dot";
    dot.setAttribute("aria-hidden", "true");
    const name = document.createElement("strong");
    name.textContent = label;
    const text = document.createElement("span");
    text.className = "muted";
    text.textContent = detail;
    li.append(dot, name, text);
    aboutEls.status.appendChild(li);
  }

  const team = Array.isArray(data.team) ? data.team : [];
  aboutEls.team.hidden = team.length === 0;
  aboutEls.teamList.innerHTML = "";
  for (const m of team) {
    const li = document.createElement("li");
    const n = document.createElement("strong");
    n.textContent = m.name;
    li.appendChild(n);
    if (m.role) li.append(` · ${m.role}`);
    aboutEls.teamList.appendChild(li);
  }
}

function closeAbout() {
  if (typeof aboutEls.dialog.close === "function") aboutEls.dialog.close();
  else aboutEls.dialog.removeAttribute("open");
}

aboutEls.open.addEventListener("click", openAbout);
aboutEls.sheetOpen.addEventListener("click", openAbout);
aboutEls.close.addEventListener("click", closeAbout);
aboutEls.dialog.addEventListener("click", (e) => {
  if (e.target === aboutEls.dialog) closeAbout(); // click on the backdrop
});
aboutEls.replay.addEventListener("click", () => {
  closeAbout();
  startTour(true);
});

// --- First-visit tour ---------------------------------------------------------------
const TOUR_KEY = "frost-tour-done";
const TOUR_STEPS = [
  { dest: "fridge", title: "Your fridge, live", text: "This is what's in your fridge right now, with an eat-by calendar and Chef's heads-up about anything turning." },
  { dest: "scan", title: "Scan in seconds", text: "Snap or upload up to 4 photos. Frost lists every item and how fresh it looks. Tick Deep freshness check for a closer look, and fix anything with Edit list." },
  { dest: "recipes", title: "Cook what you have", text: "Recipes ranked by what's in your fridge and what's expiring, each with a reason. Filter by cuisine; leftovers come first." },
  { dest: "chef", title: "Ask Chef", text: "Chat with Chef about your fridge. It can plan meals, build your shopping list and remember your diet and allergies. It always asks before changing anything." },
  { dest: "cart", title: "Shop smarter", text: "Your list, grouped by aisle. Share it on WhatsApp or copy it in one tap." },
];
const tourEls = {
  box: document.getElementById("tour"),
  count: document.getElementById("tour-count"),
  title: document.getElementById("tour-title"),
  text: document.getElementById("tour-text"),
  next: document.getElementById("tour-next"),
  skip: document.getElementById("tour-skip"),
};
let tourIndex = 0;

function tourDone() {
  try { return localStorage.getItem(TOUR_KEY) === "1"; } catch (_e) { return true; }
}

function finishTour() {
  tourEls.box.hidden = true;
  try { localStorage.setItem(TOUR_KEY, "1"); } catch (_e) { /* private mode */ }
}

function showTourStep() {
  const step = TOUR_STEPS[tourIndex];
  if (typeof activateDest === "function") activateDest(step.dest);
  tourEls.count.textContent = `Quick tour · ${tourIndex + 1} of ${TOUR_STEPS.length}`;
  tourEls.title.textContent = step.title;
  tourEls.text.textContent = step.text;
  tourEls.next.textContent = tourIndex === TOUR_STEPS.length - 1 ? "Done" : "Next";
  tourEls.box.hidden = false;
  tourEls.next.focus();
}

function startTour(force) {
  if (!force && tourDone()) return;
  tourIndex = 0;
  showTourStep();
}

tourEls.next.addEventListener("click", () => {
  if (tourIndex >= TOUR_STEPS.length - 1) {
    finishTour();
    if (typeof activateDest === "function") activateDest("fridge");
    return;
  }
  tourIndex += 1;
  showTourStep();
});
tourEls.skip.addEventListener("click", finishTour);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !tourEls.box.hidden) finishTour();
});

// First visit only, a moment after the app has drawn itself. `?tour=1` forces it.
window.addEventListener("load", () => {
  const forced = new URLSearchParams(location.search).get("tour") === "1";
  setTimeout(() => startTour(forced), 900);
});
