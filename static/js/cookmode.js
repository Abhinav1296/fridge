/* Frost frontend — Cook mode, step timers, voice, 'I cooked this' and leftovers.
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

// --- Cook Mode --------------------------------------------------------------
// A full-screen guided cooking overlay: synthesised steps, a per-step countdown timer,
// optional spoken steps (Web Speech), ingredient swap ideas from the trained embeddings,
// and an "I cooked this" button that decrements the fridge through the normal cook path.
// The heavy lifting is server-side (GET /api/cook/<id> builds the session); this is just
// presentation + a couple of small browser toys (timer chime, text-to-speech).

const cookEls = {}; // populated in initCookMode()
const cookState = {
  session: null,
  index: 0,
  voice: false,
  voiceSupported: typeof window !== "undefined" && "speechSynthesis" in window,
  saved: false,        // "I cooked this" already recorded (guards double submits)
  timer: { remaining: 0, total: 0, running: false, handle: null, done: false },
  lastFocus: null,     // element to restore focus to on close
};

function initCookMode() {
  const ids = [
    "overlay", "sheet", "title", "method", "time", "have", "voice", "close",
    "ingredient-list", "note", "dots", "step-count", "step-n", "step-title",
    "step-text", "step-uses", "timer", "timer-display", "timer-toggle",
    "timer-reset", "prev", "next", "done", "status",
    "leftovers", "leftovers-form", "leftovers-name", "leftovers-days",
    "leftovers-save", "leftovers-msg",
  ];
  for (const id of ids) cookEls[id] = document.getElementById(`cook-${id}`);
  if (!cookEls.overlay) return; // markup absent → feature disabled

  cookEls.close.addEventListener("click", closeCookMode);
  if (cookEls["leftovers-form"]) {
    cookEls["leftovers-form"].addEventListener("submit", cookSaveLeftovers);
  }
  cookEls.overlay.addEventListener("click", (e) => {
    if (e.target === cookEls.overlay) closeCookMode(); // click the dimmed backdrop
  });
  cookEls.prev.addEventListener("click", () => cookGoTo(cookState.index - 1));
  cookEls.next.addEventListener("click", () => cookGoTo(cookState.index + 1));
  cookEls.done.addEventListener("click", cookMarkCooked);
  cookEls.voice.addEventListener("click", cookToggleVoice);
  cookEls["timer-toggle"].addEventListener("click", cookTimerToggle);
  cookEls["timer-reset"].addEventListener("click", cookTimerReset);

  if (!cookState.voiceSupported) {
    cookEls.voice.hidden = true; // no Web Speech in this browser
  }

  document.addEventListener("keydown", (e) => {
    if (cookEls.overlay.hidden) return;
    if (e.key === "Escape") { closeCookMode(); return; }
    if (e.key === "ArrowRight") { cookGoTo(cookState.index + 1); }
    else if (e.key === "ArrowLeft") { cookGoTo(cookState.index - 1); }
  });
}

async function openCookMode(recipeId) {
  if (!recipeId || !cookEls.overlay) return;
  cookState.lastFocus = document.activeElement;
  cookState.saved = false;
  // Show the shell immediately with a loading title so the tap feels instant.
  cookEls.title.textContent = "Loading…";
  cookEls.method.textContent = "";
  cookEls.time.textContent = "";
  cookEls.have.textContent = "";
  cookEls["ingredient-list"].innerHTML = "";
  cookEls.note.textContent = "";
  cookEls.status.hidden = true;
  if (cookEls.leftovers) cookEls.leftovers.hidden = true; // reset the leftovers offer
  if (cookEls["leftovers-msg"]) cookEls["leftovers-msg"].hidden = true;
  cookEls.overlay.hidden = false;
  document.body.style.overflow = "hidden"; // lock background scroll
  cookEls.close.focus();

  try {
    const response = await fetch(`/api/cook/${encodeURIComponent(recipeId)}`);
    const payload = await response.json().catch(() => null);
    if (!response.ok || !payload) {
      cookEls.title.textContent = "Couldn't open Cook Mode";
      cookEls.note.textContent =
        (payload && payload.error) || "Please try again in a moment.";
      return;
    }
    cookState.session = payload;
    cookState.index = 0;
    renderCookHeader(payload);
    renderCookIngredients(payload);
    renderCookStep(0);
  } catch (_err) {
    cookEls.title.textContent = "Couldn't open Cook Mode";
    cookEls.note.textContent = "Couldn't reach the server. Check your connection.";
  }
}

function closeCookMode() {
  if (!cookEls.overlay) return;
  cookTimerStop();
  cookStopSpeech();
  cookEls.overlay.hidden = true;
  document.body.style.overflow = "";
  if (cookState.lastFocus && typeof cookState.lastFocus.focus === "function") {
    cookState.lastFocus.focus();
  }
}

function renderCookHeader(session) {
  cookEls.title.textContent = session.title || "Cook Mode";
  cookEls.method.textContent = (session.method || "recipe").replace(/_/g, " ");
  cookEls.time.textContent = Number.isFinite(session.time_min)
    ? `⏱ ${session.time_min} min`
    : "";
  const have = Number.isFinite(session.have_count) ? session.have_count : 0;
  const total = Number.isFinite(session.total_count) ? session.total_count : 0;
  cookEls.have.textContent = total ? `🧺 ${have}/${total} on hand` : "";
}

function renderCookIngredients(session) {
  const list = cookEls["ingredient-list"];
  list.innerHTML = "";
  const ingredients = Array.isArray(session.ingredients) ? session.ingredients : [];
  for (const ing of ingredients) {
    const item = document.createElement("div");
    const stateClass = ing.have ? "have" : ing.pantry ? "pantry" : "missing";
    item.className = `cook-ing ${stateClass}`;

    const head = document.createElement("div");
    head.className = "cook-ing-head";
    const check = document.createElement("span");
    check.className = "cook-ing-check";
    check.textContent = ing.have ? "✓" : ing.pantry ? "•" : "+";
    check.setAttribute("aria-hidden", "true");
    const name = document.createElement("span");
    name.className = "cook-ing-name";
    name.textContent = ing.name || ing.token || "";
    const tag = document.createElement("span");
    tag.className = "cook-ing-tag";
    tag.textContent = ing.have ? "Have" : ing.pantry ? "Pantry" : "Need";
    head.append(check, name, tag);
    item.appendChild(head);

    // Swap ideas: only for things you don't have (and aren't basic pantry staples).
    const subs = Array.isArray(ing.substitutes) ? ing.substitutes : [];
    if (!ing.have && !ing.pantry && subs.length) {
      const swaps = document.createElement("div");
      swaps.className = "cook-swaps";
      const label = document.createElement("span");
      label.className = "cook-swaps-label";
      label.textContent = "Swap:";
      swaps.appendChild(label);
      for (const s of subs) {
        const chip = document.createElement("span");
        chip.className = "cook-swap-chip";
        chip.textContent = s.name || s.token || "";
        swaps.appendChild(chip);
      }
      item.appendChild(swaps);
    }
    list.appendChild(item);
  }

  cookEls.note.textContent = session.note || "";
  cookEls.note.hidden = !session.note;
}

function renderCookStep(index) {
  const session = cookState.session;
  if (!session || !Array.isArray(session.steps) || !session.steps.length) return;
  const steps = session.steps;
  const i = Math.max(0, Math.min(index, steps.length - 1));
  cookState.index = i;
  const step = steps[i];

  cookEls["step-n"].textContent = String(step.n || i + 1);
  cookEls["step-title"].textContent = step.title || `Step ${i + 1}`;
  cookEls["step-text"].textContent = step.text || "";
  // Re-trigger the slide-in animation on each step change.
  const card = cookEls["step-title"].closest(".cook-step-card");
  if (card) { card.style.animation = "none"; void card.offsetWidth; card.style.animation = ""; }

  // "Uses" chips for this step.
  const uses = cookEls["step-uses"];
  uses.innerHTML = "";
  const stepUses = Array.isArray(step.uses) ? step.uses : [];
  for (const u of stepUses) {
    const chip = document.createElement("span");
    chip.className = "cook-use-chip";
    chip.textContent = u;
    uses.appendChild(chip);
  }

  // Progress dots + counter.
  renderCookDots(i, steps.length);
  cookEls["step-count"].textContent = `Step ${i + 1} of ${steps.length}`;

  // Timer for this step (only if it has a duration).
  cookTimerStop();
  const secs = Number.isFinite(step.seconds) ? step.seconds : 0;
  if (secs > 0) {
    cookEls.timer.hidden = false;
    cookTimerSet(secs);
  } else {
    cookEls.timer.hidden = true;
  }

  // Nav buttons: Back disabled on first; Next vs "I cooked this" on last.
  cookEls.prev.disabled = i === 0;
  const onLast = i === steps.length - 1;
  cookEls.next.hidden = onLast;
  cookEls.done.hidden = !onLast || cookState.saved;

  // Read the step aloud if voice is on.
  cookSpeak(`${step.title}. ${step.text}`);
}

function renderCookDots(active, total) {
  const dots = cookEls.dots;
  dots.innerHTML = "";
  for (let i = 0; i < total; i++) {
    const dot = document.createElement("span");
    dot.className = "cook-dot" + (i === active ? " active" : i < active ? " done" : "");
    dots.appendChild(dot);
  }
}

function cookGoTo(index) {
  const session = cookState.session;
  if (!session || !Array.isArray(session.steps)) return;
  if (index < 0 || index >= session.steps.length) return;
  renderCookStep(index);
}

// --- Per-step countdown timer ------------------------------------------------

function cookFormatTime(total) {
  const s = Math.max(0, Math.round(total));
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
}

function cookTimerSet(seconds) {
  cookState.timer.total = seconds;
  cookState.timer.remaining = seconds;
  cookState.timer.running = false;
  cookState.timer.done = false;
  cookEls["timer-display"].textContent = cookFormatTime(seconds);
  cookEls["timer-display"].classList.remove("running", "done");
  cookEls["timer-toggle"].textContent = "Start timer";
  cookEls["timer-toggle"].disabled = false;
}

function cookTimerToggle() {
  if (cookState.timer.done) { cookTimerReset(); return; }
  if (cookState.timer.running) {
    cookTimerStop();
    cookEls["timer-toggle"].textContent = "Resume";
  } else {
    cookTimerStart();
  }
}

function cookTimerStart() {
  const t = cookState.timer;
  if (t.remaining <= 0) return;
  t.running = true;
  cookEls["timer-toggle"].textContent = "Pause";
  cookEls["timer-display"].classList.add("running");
  const started = Date.now();
  let base = t.remaining;
  t.handle = setInterval(() => {
    const elapsed = (Date.now() - started) / 1000;
    t.remaining = Math.max(0, base - elapsed);
    cookEls["timer-display"].textContent = cookFormatTime(t.remaining);
    if (t.remaining <= 0) {
      cookTimerStop();
      t.done = true;
      cookEls["timer-display"].classList.remove("running");
      cookEls["timer-display"].classList.add("done");
      cookEls["timer-toggle"].textContent = "Restart";
      cookChime();
      cookSpeak("Time's up.");
    }
  }, 250);
}

function cookTimerStop() {
  const t = cookState.timer;
  if (t.handle) { clearInterval(t.handle); t.handle = null; }
  t.running = false;
  if (cookEls["timer-display"]) cookEls["timer-display"].classList.remove("running");
}

function cookTimerReset() {
  cookTimerStop();
  cookTimerSet(cookState.timer.total);
}

// A short two-note chime via Web Audio (no asset file needed). Silently no-ops if the
// browser blocks audio (e.g. no prior user gesture).
function cookChime() {
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return;
    const ctx = new Ctx();
    const now = ctx.currentTime;
    [880, 1174.66].forEach((freq, i) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = freq;
      const t = now + i * 0.18;
      gain.gain.setValueAtTime(0.0001, t);
      gain.gain.exponentialRampToValueAtTime(0.28, t + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.35);
      osc.connect(gain).connect(ctx.destination);
      osc.start(t);
      osc.stop(t + 0.4);
    });
    setTimeout(() => { ctx.close().catch(() => {}); }, 1200);
  } catch (_e) { /* audio unavailable */ }
}

// --- Voice (Web Speech) ------------------------------------------------------

function cookToggleVoice() {
  if (!cookState.voiceSupported) return;
  cookState.voice = !cookState.voice;
  cookEls.voice.setAttribute("aria-pressed", String(cookState.voice));
  cookEls.voice.textContent = cookState.voice ? "🔊 Voice on" : "🔊 Voice off";
  if (cookState.voice) {
    const step = cookState.session && cookState.session.steps[cookState.index];
    if (step) cookSpeak(`${step.title}. ${step.text}`);
  } else {
    cookStopSpeech();
  }
}

function cookSpeak(text) {
  if (!cookState.voice || !cookState.voiceSupported || !text) return;
  try {
    const synth = window.speechSynthesis;
    synth.cancel();
    const u = new SpeechSynthesisUtterance(String(text));
    u.rate = 0.98;
    u.pitch = 1.0;
    synth.speak(u);
  } catch (_e) { /* speech unavailable */ }
}

function cookStopSpeech() {
  try {
    if (cookState.voiceSupported) window.speechSynthesis.cancel();
  } catch (_e) { /* ignore */ }
}

// --- "I cooked this" → decrement the fridge through the normal cook path ------

async function cookMarkCooked() {
  const session = cookState.session;
  if (!session || cookState.saved) return;
  // Use exactly what you actually have on hand (skip pantry staples and missing items),
  // by their pretty names — the server normalises them back to canonical tokens.
  const uses = (session.ingredients || [])
    .filter((i) => i.have && !i.pantry)
    .map((i) => i.name)
    .filter(Boolean);

  cookEls.done.disabled = true;
  cookEls.status.hidden = false;
  cookEls.status.textContent = "Saving…";
  try {
    const response = await fetch("/api/cook", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ uses, title: session.title || "" }),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      cookEls.status.textContent =
        (payload && payload.error) || "Couldn't record that meal.";
      cookEls.done.disabled = false;
      return;
    }
    cookState.saved = true;
    cookEls.done.hidden = true;
    const n = uses.length;
    cookEls.status.textContent = n
      ? `✓ Enjoy! Removed ${n} ingredient${n === 1 ? "" : "s"} from your fridge.`
      : "✓ Enjoy your meal!";
    // Refresh the fridge/analytics/perishables locally too (the server also broadcasts).
    refreshScopes(["inventory", "analytics", "perishables"]);
    // Offer to track leftovers instead of closing immediately — a real kitchen makes extra.
    showCookLeftovers(session.title || "");
  } catch (_err) {
    cookEls.status.textContent = "Couldn't reach the server to save that.";
    cookEls.done.disabled = false;
  }
}

// --- Leftovers: track what you made extra of so it doesn't get forgotten -------

function showCookLeftovers(title) {
  if (!cookEls.leftovers) return;
  const name = String(title || "").trim();
  cookEls["leftovers-name"].value = name ? `Leftover ${name}` : "";
  cookEls["leftovers-days"].value = "3";
  cookEls["leftovers-msg"].hidden = true;
  cookEls["leftovers-save"].disabled = false;
  cookEls["leftovers-save"].textContent = "Save leftovers";
  cookEls.leftovers.hidden = false;
}

async function cookSaveLeftovers(event) {
  if (event) event.preventDefault();
  const name = cookEls["leftovers-name"].value.trim();
  const days = Number(cookEls["leftovers-days"].value) || 3;
  if (!name) {
    cookEls["leftovers-msg"].textContent = "Give the leftovers a name first.";
    cookEls["leftovers-msg"].classList.add("cook-error");
    cookEls["leftovers-msg"].hidden = false;
    return;
  }
  cookEls["leftovers-save"].disabled = true;
  cookEls["leftovers-save"].textContent = "Saving…";
  try {
    const response = await fetch("/api/leftovers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, days }),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      cookEls["leftovers-msg"].textContent =
        (payload && payload.error) || "Couldn't save those leftovers.";
      cookEls["leftovers-msg"].classList.add("cook-error");
      cookEls["leftovers-msg"].hidden = false;
      cookEls["leftovers-save"].disabled = false;
      cookEls["leftovers-save"].textContent = "Save leftovers";
      return;
    }
    const useBy = (payload && payload.perishable && payload.perishable.use_by) || "";
    cookEls["leftovers-msg"].classList.remove("cook-error");
    cookEls["leftovers-msg"].textContent = useBy
      ? `✓ Tracked — use by ${useBy}. It'll show up under Tracked items.`
      : "✓ Leftovers tracked.";
    cookEls["leftovers-msg"].hidden = false;
    cookEls["leftovers-save"].textContent = "Saved ✓";
    refreshScopes(["perishables"]);
  } catch (_err) {
    cookEls["leftovers-msg"].textContent = "Couldn't reach the server to save those.";
    cookEls["leftovers-msg"].classList.add("cook-error");
    cookEls["leftovers-msg"].hidden = false;
    cookEls["leftovers-save"].disabled = false;
    cookEls["leftovers-save"].textContent = "Save leftovers";
  }
}
