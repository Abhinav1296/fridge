/* Frost frontend — Chef agent chat, confirm-before-change actions and memory.
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

// --- Chef (tool-using agent) ------------------------------------------------
// Chef works in a loop: look things up with tools, decide, act. Reversible things
// (remembering a preference, adding to the shopping list) it just does; anything that
// changes the fridge comes back as an action card that waits for the user's Confirm.

const ACTION_ICONS = {
  cook_meal: "🍳",
  discard_items: "🗑️",
  track_expiry: "📅",
  add_shopping: "🛒",
  adjust_counts: "🔢",
};

const ACTION_STATUS_TEXT = {
  pending: "Waiting for your OK",
  running: "Working…",
  done: "✓ Done",
  cancelled: "Cancelled",
  expired: "Out of date — ask Chef again",
  failed: "Didn't work",
};

// Action ids already shown as cards in the chat, so "Waiting for your OK" doesn't repeat them.
const inlineActionIds = new Set();
// Chat suggestions still waiting for an OK (from the server), for the "Waiting" box.
let waitingActions = [];

function newRunId() {
  const rand = Math.random().toString(36).slice(2, 10);
  return `run-${Date.now().toString(36)}-${rand}`;
}

function isLive() {
  return Boolean(liveSocket && liveSocket.connected);
}

async function askChef(event) {
  event.preventDefault();
  const message = els.chefInput.value.trim();
  if (!message || chefBusy) return;

  els.chefError.hidden = true;
  if (els.chefIntro) els.chefIntro.hidden = true;

  appendChefBubble("user", message);
  els.chefInput.value = "";
  chefBusy = true;
  els.chefSend.disabled = true;
  els.chefInput.disabled = true;

  const pending = appendChefPending();
  const body = { message, history: chefHistory.slice() };
  // Over a live connection, the server streams Chef's steps to this tab while it works.
  if (isLive() && liveSocket.id) {
    body.run_id = newRunId();
    body.sid = liveSocket.id;
    activeChefRun = { id: body.run_id, bubble: pending, open: {} };
  }

  try {
    const response = await fetch("/api/agent", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const payload = await response.json().catch(() => null);
    activeChefRun = null;
    pending.remove();

    if (!response.ok) {
      const msg = (payload && payload.error) || `The Chef returned an error (HTTP ${response.status}).`;
      els.chefError.textContent = msg;
      els.chefError.hidden = false;
      return;
    }

    const answer = (payload && payload.answer) || "(no answer)";
    appendChefBubble("assistant", answer, payload);
    setChefMode(payload && payload.mode);

    // Without a live connection nobody tells this tab what Chef changed — refresh by hand.
    if (!isLive() && payload) {
      refreshScopes([...(payload.changed || []), "agent"]);
    }

    // Keep a bounded running transcript for follow-up context.
    chefHistory.push({ role: "user", content: message });
    chefHistory.push({ role: "assistant", content: answer });
    while (chefHistory.length > 10) chefHistory.shift();
  } catch (_err) {
    activeChefRun = null;
    pending.remove();
    els.chefError.textContent = "Couldn't reach the server to ask the Chef.";
    els.chefError.hidden = false;
  } finally {
    chefBusy = false;
    els.chefSend.disabled = false;
    els.chefInput.disabled = false;
    els.chefInput.focus();
    renderWaiting();
  }
}

// Chat models like **bold**; show it as bold instead of raw asterisks. Built from text nodes
// (never innerHTML), so nothing the model writes can inject markup.
function appendRichText(el, text) {
  for (const part of String(text || "").split(/(\*\*[^*\n]+\*\*)/)) {
    if (!part) continue;
    if (/^\*\*[^*\n]+\*\*$/.test(part)) {
      const strong = document.createElement("strong");
      strong.textContent = part.slice(2, -2);
      el.appendChild(strong);
    } else {
      el.appendChild(document.createTextNode(part));
    }
  }
}

function appendChefBubble(role, text, payload) {
  const bubble = document.createElement("div");
  bubble.className = `chef-msg chef-msg-${role}`;

  // Chef says so when it had to fall back to its simpler, rules-based brain.
  if (role === "assistant" && payload && payload.note) {
    const note = document.createElement("p");
    note.className = "chef-note small";
    note.textContent = `⚠️ ${payload.note}`;
    bubble.appendChild(note);
  }

  const body = document.createElement("p");
  body.className = "chef-msg-text";
  if (role === "assistant") appendRichText(body, text);
  else body.textContent = text;
  bubble.appendChild(body);

  if (role === "assistant" && payload) {
    // Anything that would change the fridge waits here for the user's OK.
    const actions = Array.isArray(payload.actions) ? payload.actions : [];
    if (actions.length) {
      const list = document.createElement("div");
      list.className = "action-list chef-actions";
      for (const action of actions) {
        inlineActionIds.add(action.id);
        list.appendChild(renderActionCard(action));
      }
      bubble.appendChild(list);
    }

    // How Chef got there: a numbered trace of what it looked at, found and did.
    const steps = Array.isArray(payload.steps) ? payload.steps : [];
    if (steps.length) bubble.appendChild(renderTrace(steps, payload));
  }

  els.chefLog.appendChild(bubble);
  els.chefLog.scrollTop = els.chefLog.scrollHeight;
  return bubble;
}

const TRACE_KIND = { read: "Looked", write: "Did", propose: "Asked you" };

function renderTrace(steps, payload) {
  const details = document.createElement("details");
  details.className = "chef-steps";
  const summary = document.createElement("summary");
  const via = payload.mode === "offline" ? "simple mode" : payload.model;
  summary.textContent = `How Chef worked it out · ${steps.length} step${steps.length === 1 ? "" : "s"}${via ? " · " + via : ""}`;
  details.appendChild(summary);
  const list = document.createElement("ol");
  list.className = "chef-trace";
  for (const step of steps) {
    const failed = step.result && typeof step.result === "object" && step.result.error;
    const item = document.createElement("li");
    item.className = "chef-trace-step";
    item.dataset.state = failed ? "error" : "done";
    item.dataset.kind = step.kind || "read";
    if (step.thought) {
      const thought = document.createElement("p");
      thought.className = "chef-trace-thought small muted";
      thought.textContent = `💭 ${step.thought}`;
      item.appendChild(thought);
    }
    const head = document.createElement("div");
    head.className = "chef-trace-head";
    const kind = document.createElement("span");
    kind.className = "chef-trace-kind";
    kind.textContent = TRACE_KIND[step.kind] || "Looked";
    const label = document.createElement("span");
    label.className = "chef-trace-label";
    label.textContent = step.label || step.tool;
    head.append(kind, label);
    item.appendChild(head);
    if (step.note) {
      const note = document.createElement("p");
      note.className = "chef-trace-note small";
      note.textContent = `→ ${step.note}`;
      item.appendChild(note);
    }
    list.appendChild(item);
  }
  details.appendChild(list);
  return details;
}

function appendChefPending() {
  const bubble = document.createElement("div");
  bubble.className = "chef-msg chef-msg-assistant chef-msg-pending";
  const head = document.createElement("div");
  head.className = "chef-pending-head";
  const spinner = document.createElement("span");
  spinner.className = "spinner";
  spinner.setAttribute("aria-hidden", "true");
  const label = document.createElement("span");
  label.className = "chef-pending-label";
  label.textContent = "The Chef is thinking…";
  head.append(spinner, label);
  // Filled live from "agent_step" events: one line per tool Chef runs.
  const steps = document.createElement("ul");
  steps.className = "chef-live-steps";
  steps.hidden = true;
  bubble.append(head, steps);
  els.chefLog.appendChild(bubble);
  els.chefLog.scrollTop = els.chefLog.scrollHeight;
  return bubble;
}

// One live progress event from the server while Chef works on this tab's question.
function handleAgentStep(event) {
  const run = activeChefRun;
  if (!run || !event || event.run_id !== run.id) return;
  const label = run.bubble.querySelector(".chef-pending-label");

  if (event.phase === "thinking") {
    if (!label) return;
    if (event.round === "final") label.textContent = "Writing the answer…";
    else if (event.round > 1) label.textContent = "Thinking about what it found…";
    else label.textContent = "Reading your question…";
    return;
  }
  if (event.phase !== "tool") return;

  const list = run.bubble.querySelector(".chef-live-steps");
  if (!list) return;
  const text = event.label || event.tool || "Working";
  if (event.status === "running") {
    const item = document.createElement("li");
    item.className = "chef-live-step";
    item.dataset.state = "running";
    item.textContent = `${text}…`;
    list.appendChild(item);
    list.hidden = false;
    run.open[event.tool] = item;
    if (label) label.textContent = "Working on it…";
  } else {
    const item = run.open[event.tool] || list.appendChild(document.createElement("li"));
    delete run.open[event.tool];
    item.className = "chef-live-step";
    item.dataset.state = event.status === "error" ? "error" : "done";
    item.textContent = event.note ? `${text} → ${event.note}` : text;
    list.hidden = false;
  }
  els.chefLog.scrollTop = els.chefLog.scrollHeight;
}

function setChefMode(mode) {
  if (!els.chefMode || !mode) return;
  const offline = mode === "offline";
  els.chefMode.hidden = false;
  els.chefMode.dataset.mode = offline ? "offline" : "ai";
  els.chefMode.textContent = offline ? "Simple mode" : "AI mode";
  els.chefMode.title = offline
    ? "No AI model is reachable, so Chef is using built-in rules — still with your real fridge data."
    : "Chef is using an AI model with your real fridge data.";
}

// --- Chef's suggested changes (confirm-before-change) -------------------------
function actionIcon(action) {
  if (action.tool === "resolve_perishable") {
    return action.arguments && action.arguments.event === "wasted" ? "🗑️" : "✅";
  }
  return ACTION_ICONS[action.tool] || "🧑‍🍳";
}

function renderActionCard(action) {
  const card = document.createElement("div");
  card.className = "action-card";
  card.dataset.actionId = String(action.id);

  const icon = document.createElement("span");
  icon.className = "action-icon";
  icon.setAttribute("aria-hidden", "true");
  icon.textContent = actionIcon(action);

  const main = document.createElement("div");
  main.className = "action-main";
  const summary = document.createElement("p");
  summary.className = "action-summary";
  summary.textContent = action.summary || action.tool;
  const status = document.createElement("p");
  status.className = "action-status small";
  main.append(summary, status);

  const buttons = document.createElement("div");
  buttons.className = "action-buttons";
  const confirmBtn = document.createElement("button");
  confirmBtn.type = "button";
  confirmBtn.className = "btn btn-primary btn-sm";
  confirmBtn.textContent = "Confirm";
  confirmBtn.addEventListener("click", () => confirmAction(action.id));
  const cancelBtn = document.createElement("button");
  cancelBtn.type = "button";
  cancelBtn.className = "btn btn-ghost btn-sm";
  cancelBtn.textContent = "Cancel";
  cancelBtn.addEventListener("click", () => cancelAction(action.id));
  buttons.append(confirmBtn, cancelBtn);

  card.append(icon, main, buttons);
  applyActionStatus(card, action.status || "pending", actionError(action));
  return card;
}

function actionError(action) {
  const result = action && action.result;
  return action && action.status === "failed" && result && result.error ? String(result.error) : "";
}

function applyActionStatus(card, status, detail) {
  card.dataset.status = status;
  const text = card.querySelector(".action-status");
  if (text) {
    const base = ACTION_STATUS_TEXT[status] || status;
    text.textContent = detail ? (status === "failed" ? `${base}: ${detail}` : detail) : base;
  }
  const buttons = card.querySelector(".action-buttons");
  if (buttons) {
    buttons.hidden = status !== "pending";
    for (const btn of buttons.querySelectorAll("button")) btn.disabled = status !== "pending";
  }
}

// The same suggestion can be on screen twice (chat + waiting box) — update every copy.
function setActionStatus(id, status, detail) {
  for (const card of document.querySelectorAll(`[data-action-id="${Number(id)}"]`)) {
    applyActionStatus(card, status, detail);
  }
}

async function confirmAction(id) {
  setActionStatus(id, "running");
  try {
    const response = await fetch(`/api/agent/actions/${Number(id)}/confirm`, { method: "POST" });
    const payload = await response.json().catch(() => null);
    if (response.ok) {
      setActionStatus(id, "done");
      if (!isLive()) refreshScopes(["inventory", "perishables", "analytics", "shopping", "agent", "briefing"]);
      return;
    }
    const msg = (payload && payload.error) || `Couldn't do that (HTTP ${response.status}).`;
    if (response.status === 409) {
      // Already handled elsewhere (another tab / double click) or out of date.
      const current = payload && payload.action;
      if (current && current.status) setActionStatus(id, current.status, actionError(current));
      else setActionStatus(id, "expired", msg);
    } else {
      setActionStatus(id, "failed", msg);
    }
  } catch (_err) {
    setActionStatus(id, "pending", "Couldn't reach the server — try again.");
  }
}

async function cancelAction(id) {
  setActionStatus(id, "running", "Cancelling…");
  try {
    const response = await fetch(`/api/agent/actions/${Number(id)}/cancel`, { method: "POST" });
    if (response.ok) {
      setActionStatus(id, "cancelled");
      if (!isLive()) syncActions();
      return;
    }
    const payload = await response.json().catch(() => null);
    setActionStatus(id, "pending", (payload && payload.error) || "Couldn't cancel that.");
    syncActions(); // it may have been handled elsewhere — show its real state
  } catch (_err) {
    setActionStatus(id, "pending", "Couldn't reach the server — try again.");
  }
}

// Re-read Chef's recent suggestions: refresh every card's status and the "Waiting" box.
async function syncActions() {
  let actions;
  try {
    const response = await fetch("/api/agent/actions?status=all");
    if (!response.ok) return;
    const payload = await response.json();
    actions = Array.isArray(payload.actions) ? payload.actions : [];
  } catch (_err) {
    return;
  }
  for (const action of actions) {
    for (const card of document.querySelectorAll(`[data-action-id="${Number(action.id)}"]`)) {
      // Don't flip a card back to "pending" while this tab's own click is in flight.
      if (card.dataset.status === "running" && action.status === "pending") continue;
      applyActionStatus(card, action.status, actionError(action));
    }
  }
  waitingActions = actions.filter((a) => a.status === "pending" && a.source !== "briefing");
  renderWaiting();
}

function renderWaiting() {
  if (!els.chefWaiting || chefBusy) return; // an answer in flight will show its own cards
  const list = waitingActions.filter((a) => !inlineActionIds.has(a.id));
  els.chefWaitingList.innerHTML = "";
  for (const action of list) els.chefWaitingList.appendChild(renderActionCard(action));
  els.chefWaiting.hidden = list.length === 0;
}

// --- Chef's memory (household preferences) ------------------------------------
const MEMORY_LABELS = {
  household_size: "Household size",
  favorite_cuisines: "Favourite cuisines",
  notes: "Notes",
  spice_level: "Spice level",
  goal: "Goal",
};
let memoryDiets = [];
let memClearArmed = null;

async function loadMemory() {
  try {
    const response = await fetch("/api/agent/memory");
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      showMemError((payload && payload.error) || "Couldn't load your preferences.");
      return;
    }
    renderMemory(payload);
  } catch (_err) {
    showMemError("Couldn't reach the server to load your preferences.");
  }
}

function renderMemory(payload) {
  const memory = (payload && payload.memory) || {};
  if (payload && Array.isArray(payload.diets)) memoryDiets = payload.diets;

  els.memDiet.innerHTML = "";
  const choices = [["", "Not set"], ...memoryDiets.map((d) => [d, d.charAt(0).toUpperCase() + d.slice(1)])];
  for (const [value, text] of choices) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = text;
    els.memDiet.appendChild(option);
  }
  els.memDiet.value = typeof memory.diet === "string" ? memory.diet : "";

  renderChips(els.memAllergies, "allergies", memory.allergies);
  renderChips(els.memDislikes, "dislikes", memory.dislikes);

  // Anything else Chef picked up in conversation (household size, spice level, ...).
  els.memOther.innerHTML = "";
  for (const [key, value] of Object.entries(memory)) {
    if (key === "diet" || key === "allergies" || key === "dislikes") continue;
    const row = document.createElement("div");
    row.className = "mem-other-row";
    const name = document.createElement("span");
    name.className = "mem-label";
    name.textContent = MEMORY_LABELS[key] || key;
    const val = document.createElement("span");
    val.className = "mem-value";
    val.textContent = Array.isArray(value) ? value.join(", ") : String(value);
    const forget = document.createElement("button");
    forget.type = "button";
    forget.className = "chip-x";
    forget.textContent = "×";
    forget.setAttribute("aria-label", `Forget ${MEMORY_LABELS[key] || key}`);
    forget.addEventListener("click", () => forgetMemory(key));
    row.append(name, val, forget);
    els.memOther.appendChild(row);
  }

  renderLearned(payload && payload.learned);
  els.memClear.hidden = Object.keys(memory).length === 0;
  disarmMemClear();
  hideMemError();
}

// What Chef learned from Confirm / Cancel taps (suggestions it has stopped making).
function renderLearned(learned) {
  if (!els.memLearned) return;
  const rows = Array.isArray(learned) ? learned : [];
  els.memLearned.hidden = rows.length === 0;
  els.memLearnedList.innerHTML = "";
  for (const row of rows) {
    const li = document.createElement("li");
    li.textContent = row.text || `${row.kind}: ${row.name}`;
    els.memLearnedList.appendChild(li);
  }
}

async function resetLearned() {
  try {
    const response = await fetch("/api/agent/learned/reset", { method: "POST" });
    if (!response.ok) throw new Error("reset failed");
    renderLearned([]);
  } catch (_err) {
    showMemError("Couldn't reset what Chef learned right now.");
  }
}

function renderChips(container, key, values) {
  container.innerHTML = "";
  const list = Array.isArray(values) ? values : [];
  if (!list.length) {
    const none = document.createElement("span");
    none.className = "muted small";
    none.textContent = "None yet";
    container.appendChild(none);
    return;
  }
  for (const value of list) {
    const chip = document.createElement("span");
    chip.className = key === "allergies" ? "chip chip-allergy" : "chip";
    const text = document.createElement("span");
    text.textContent = value;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "chip-x";
    remove.textContent = "×";
    remove.setAttribute("aria-label", `Remove ${value}`);
    remove.addEventListener("click", () => forgetMemory(key, value));
    chip.append(text, remove);
    container.appendChild(chip);
  }
}

function saveMemory(key, value) {
  if (key === "diet" && !value) return forgetMemory("diet");
  return memoryRequest(
    fetch("/api/agent/memory", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key, value }),
    })
  );
}

function forgetMemory(key, value) {
  const params = new URLSearchParams();
  if (key) params.set("key", key);
  if (key && value !== undefined) params.set("value", value);
  const query = params.toString();
  return memoryRequest(fetch(`/api/agent/memory${query ? "?" + query : ""}`, { method: "DELETE" }));
}

async function memoryRequest(request) {
  hideMemError();
  try {
    const response = await request;
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      showMemError((payload && payload.error) || "Couldn't update your preferences.");
      loadMemory(); // e.g. put the diet dropdown back to what's actually saved
      return false;
    }
    if (payload && payload.memory) renderMemory({ memory: payload.memory });
    else loadMemory();
    return true;
  } catch (_err) {
    showMemError("Couldn't reach the server to update your preferences.");
    return false;
  }
}

async function addMemoryFromForm(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const input = form.querySelector("input");
  const value = input.value.trim();
  if (!value) return;
  if (await saveMemory(form.dataset.key, value)) input.value = "";
}

// "Forget all" asks twice (no blocking dialog): the first tap arms it for a few seconds.
function clearMemory() {
  if (!memClearArmed) {
    els.memClear.textContent = "Tap again to forget all";
    els.memClear.classList.add("armed");
    memClearArmed = setTimeout(disarmMemClear, 4000);
    return;
  }
  disarmMemClear();
  forgetMemory();
}

function disarmMemClear() {
  if (memClearArmed) clearTimeout(memClearArmed);
  memClearArmed = null;
  els.memClear.textContent = "Forget all";
  els.memClear.classList.remove("armed");
}

function showMemError(message) {
  els.memError.textContent = message;
  els.memError.hidden = false;
}

function hideMemError() {
  els.memError.hidden = true;
  els.memError.textContent = "";
}
