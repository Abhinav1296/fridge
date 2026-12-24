/* Frost frontend — Chef's proactive briefing card on My Fridge.
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

// --- Chef's briefing (proactive, on the My Fridge tab) --------------------------
async function loadBriefing() {
  try {
    const response = await fetch("/api/agent/briefing");
    if (!response.ok) return; // the banner is a bonus — stay quiet if it can't load
    const payload = await response.json().catch(() => null);
    renderBriefing(payload && payload.briefing);
  } catch (_err) {
    // ignore: same reason
  }
}

function renderBriefing(briefing) {
  if (!briefing) {
    els.briefing.hidden = true;
    delete els.briefing.dataset.id;
    return;
  }
  const body = briefing.body || {};
  const facts = body.facts || {};
  const urgent = (facts.discard || []).length || (facts.soon || []).length || facts.cook;
  const actions = Array.isArray(briefing.actions) ? briefing.actions : [];

  els.briefing.dataset.id = String(briefing.id);
  els.briefing.classList.toggle("calm", !urgent);
  els.briefingWhen.textContent = timeAgo(briefing.created_at);
  els.briefingHeadline.textContent = briefing.headline || "";
  els.briefingLines.innerHTML = "";
  for (const line of body.lines || []) {
    if (line === briefing.headline) continue;
    const li = document.createElement("li");
    li.textContent = line;
    els.briefingLines.appendChild(li);
  }
  els.briefingLines.hidden = !els.briefingLines.children.length;
  els.briefingActions.innerHTML = "";
  for (const action of actions) els.briefingActions.appendChild(renderActionCard(action));
  els.briefingActions.hidden = actions.length === 0;
  els.briefing.hidden = false;
}

async function checkBriefingNow() {
  els.briefingError.hidden = true;
  els.briefingCheck.disabled = true;
  const original = els.briefingCheck.textContent;
  els.briefingCheck.textContent = "Checking…";
  try {
    const response = await fetch("/api/agent/briefing", { method: "POST" });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      els.briefingError.textContent = (payload && payload.error) || "Chef couldn't check the fridge.";
      els.briefingError.hidden = false;
      return;
    }
    renderBriefing(payload && payload.briefing);
  } catch (_err) {
    els.briefingError.textContent = "Couldn't reach the server.";
    els.briefingError.hidden = false;
  } finally {
    els.briefingCheck.disabled = false;
    els.briefingCheck.textContent = original;
  }
}

async function dismissBriefing() {
  const id = els.briefing.dataset.id;
  els.briefing.hidden = true;
  if (!id) return;
  try {
    await fetch(`/api/agent/briefing/${Number(id)}/dismiss`, { method: "POST" });
  } catch (_err) {
    // best-effort: it's already hidden, and the next check re-syncs
  }
}

// "just now" / "5 min ago" / "3 h ago", else a full local date-time.
function timeAgo(iso) {
  const date = new Date(iso);
  if (!iso || isNaN(date.getTime())) return "";
  const minutes = Math.round((Date.now() - date.getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  if (minutes < 24 * 60) return `${Math.round(minutes / 60)} h ago`;
  return formatTimestamp(iso);
}
