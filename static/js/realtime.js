/* Frost frontend — Real-time updates over Socket.IO.
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

// --- Real-time updates (Socket.IO) ------------------------------------------
// When the fridge changes on the server, every open tab receives a "state_changed" push
// and live-refreshes the affected views. Degrades gracefully: if the Socket.IO client
// didn't load (offline, CDN blocked), the app keeps working with manual refresh as before.

// Map each server "scope" to the client refresh it triggers. A refresh runs only if the
// relevant view has been opened (destsSeen) — except the fridge, the home view, which stays
// current so it's fresh whenever the user returns, and shopping, which drives the always-
// visible Cart badges. The meal plan is intentionally excluded: re-solving on every change
// would fight the "rebuild explicitly" design.
const LIVE_SCOPES = {
  inventory: () => {
    loadFridge();
    if (destsSeen.has("recipes")) loadSuggestions();
    if (destsSeen.has("cart")) loadRestock(); // what's on hand changed
  },
  perishables: () => {
    if (destsSeen.has("recipes")) loadPerishables();
    if (destsSeen.has("cart")) loadRestock();
  },
  analytics: () => {
    if (analyticsLoadedOnce) loadAnalytics();
    if (destsSeen.has("cart")) loadRestock(); // waste log = the restock usage history
  },
  nutrition: () => {
    if (nutritionLoadedOnce) loadNutrition();
  },
  // Chef's memory; the shopping list (always refreshed so the Cart badges stay live even
  // when the Cart view is closed); suggested changes; and the fridge briefing.
  memory: () => {
    if (chefLoadedOnce) loadMemory();
  },
  shopping: () => {
    loadShopping();
    if (destsSeen.has("cart")) loadRestock(); // an item queued to buy drops off the nudge
  },
  agent: () => syncActions(), // cheap; keeps Confirm cards on every view (incl. briefing) honest
  briefing: () => loadBriefing(),
};

// Only these scopes pop the "Updated live" toast; Chef's bookkeeping (agent, briefing)
// updates quietly.
const SCOPE_LABELS = {
  inventory: "Fridge",
  perishables: "Tracked items",
  analytics: "Analytics",
  nutrition: "Nutrition",
  memory: "Chef's memory",
  shopping: "Shopping list",
};

let liveToastTimer = null;
let liveToastHideTimer = null;

function setLiveStatus(state, label) {
  if (!els.liveStatus) return;
  els.liveStatus.hidden = false;
  els.liveStatus.dataset.state = state;
  if (els.liveLabel) els.liveLabel.textContent = label;
}

function showLiveToast(scopes) {
  if (!els.liveToast) return;
  const names = scopes.map((s) => SCOPE_LABELS[s]).filter(Boolean);
  els.liveToast.textContent = `🔄 Updated live: ${names.length ? names.join(" · ") : "Fridge"}`;
  els.liveToast.hidden = false;
  // Force a reflow so re-triggering the transition restarts the fade-in.
  void els.liveToast.offsetWidth;
  els.liveToast.classList.add("show");
  if (liveToastTimer) clearTimeout(liveToastTimer);
  if (liveToastHideTimer) clearTimeout(liveToastHideTimer);
  liveToastTimer = setTimeout(() => {
    els.liveToast.classList.remove("show");
    // Keep it out of the a11y tree once faded so it isn't re-announced.
    liveToastHideTimer = setTimeout(() => {
      els.liveToast.hidden = true;
    }, 300);
  }, 2600);
}

function handleStateChanged(payload) {
  const scopes = (payload && Array.isArray(payload.scopes) ? payload.scopes : []).filter(
    (s) => s in LIVE_SCOPES
  );
  if (!scopes.length) return;
  refreshScopes(scopes);
  if (scopes.some((s) => s in SCOPE_LABELS)) showLiveToast(scopes);
}

// Run the client refresh for each scope (also used by hand when there's no live link).
function refreshScopes(scopes) {
  for (const scope of new Set(scopes)) {
    if (!(scope in LIVE_SCOPES)) continue;
    try {
      LIVE_SCOPES[scope]();
    } catch (err) {
      console.error("Live refresh failed for scope", scope, err);
    }
  }
}

function initRealtime() {
  // No Socket.IO client on the page (CDN blocked / offline) → stay on manual refresh.
  if (typeof io !== "function") return;

  let socket;
  try {
    socket = io(); // same-origin; polling with automatic upgrade to WebSocket
  } catch (err) {
    console.warn("Real-time updates unavailable:", err);
    return;
  }
  liveSocket = socket;

  setLiveStatus("connecting", "Connecting…");
  socket.on("connect", () => setLiveStatus("live", "Live"));
  socket.on("disconnect", () => setLiveStatus("offline", "Offline"));
  socket.on("connect_error", () => setLiveStatus("offline", "Offline"));
  socket.on("state_changed", handleStateChanged);
  socket.on("agent_step", handleAgentStep);
}
