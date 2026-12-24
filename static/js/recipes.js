/* Frost frontend — Recipe suggestions, use-soon panel and semantic recipe search.
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

// --- Suggestions (recipes + use-soon + shopping) ----------------------------

// Map a recommender "severity" to one of the existing freshness badge colours.
const SEVERITY_BADGE = { overdue: "spoiled", spoiled: "spoiled", soon: "use_soon" };

async function loadPerishables() {
  try {
    const response = await fetch("/api/perishables");
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      showPerishError((payload && payload.error) || "Couldn't load your tracked items.");
      return;
    }
    renderPerishables((payload && payload.perishables) || []);
  } catch (_err) {
    showPerishError("Couldn't reach the server to load your tracked items.");
  }
}

function renderPerishables(list) {
  els.perishList.innerHTML = "";
  els.perishEmpty.hidden = list.length > 0;
  for (const p of list) {
    els.perishList.appendChild(buildPerishRow(p));
  }
}

function buildPerishRow(p) {
  const row = document.createElement("li");
  row.className = "perish-row";

  const label = document.createElement("span");
  label.className = "perish-label";
  const name = document.createElement("span");
  name.className = "perish-name-text";
  name.textContent = p.name;
  const date = document.createElement("span");
  date.className = "perish-date-text muted small";
  date.textContent = `use by ${formatDate(p.use_by)}`;
  label.append(name, date);

  // Quick actions: close the item out as eaten or thrown away (both log to the waste
  // analytics and stop tracking it), plus the plain "stop tracking" ✕.
  const actions = document.createElement("div");
  actions.className = "perish-actions";

  const used = document.createElement("button");
  used.type = "button";
  used.className = "perish-action perish-action-used";
  used.setAttribute("aria-label", `Mark ${p.name} used`);
  used.textContent = "✅ Used";
  used.addEventListener("click", () => resolvePerishable(p, "used"));

  const wasted = document.createElement("button");
  wasted.type = "button";
  wasted.className = "perish-action perish-action-wasted";
  wasted.setAttribute("aria-label", `Mark ${p.name} wasted`);
  wasted.textContent = "🗑️ Wasted";
  wasted.addEventListener("click", () => resolvePerishable(p, "wasted"));

  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "perish-remove";
  remove.setAttribute("aria-label", `Stop tracking ${p.name}`);
  remove.textContent = "✕";
  remove.addEventListener("click", () => deletePerishable(p.id));

  actions.append(used, wasted, remove);
  row.append(label, actions);
  return row;
}

// Close out a tracked perishable as used or wasted: logs it to the waste analytics and
// stops tracking it, then refreshes the tracked list, suggestions, and (if loaded) analytics.
async function resolvePerishable(perishable, event) {
  hidePerishError();
  try {
    const response = await fetch(`/api/perishables/${perishable.id}/resolve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ event }),
    });
    if (!response.ok && response.status !== 404) {
      const payload = await response.json().catch(() => null);
      showPerishError((payload && payload.error) || "Couldn't update that item.");
      return;
    }
    loadPerishables();
    loadSuggestions();
    // Reflect the new event on the Analytics tab if the user has opened it.
    if (analyticsLoadedOnce) loadAnalytics();
  } catch (_err) {
    showPerishError("Couldn't reach the server to update that item.");
  }
}

async function addPerishable(event) {
  event.preventDefault();
  hidePerishError();
  const name = els.perishName.value.trim();
  const useBy = els.perishDate.value; // <input type=date> gives YYYY-MM-DD
  if (!name) {
    showPerishError("Enter what the item is.");
    return;
  }
  if (!useBy) {
    showPerishError("Pick a use-by date.");
    return;
  }

  try {
    const response = await fetch("/api/perishables", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, use_by: useBy }),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      showPerishError((payload && payload.error) || "Couldn't save that item.");
      return;
    }
    els.perishForm.reset();
    els.perishName.focus();
    loadPerishables();
    loadSuggestions(); // a new date can change "use soon" and recipe ranking
  } catch (_err) {
    showPerishError("Couldn't reach the server to save that item.");
  }
}

async function deletePerishable(id) {
  try {
    const response = await fetch(`/api/perishables/${id}`, { method: "DELETE" });
    if (!response.ok && response.status !== 404) {
      const payload = await response.json().catch(() => null);
      showPerishError((payload && payload.error) || "Couldn't remove that item.");
      return;
    }
    loadPerishables();
    loadSuggestions();
  } catch (_err) {
    showPerishError("Couldn't reach the server to remove that item.");
  }
}

async function loadSuggestions() {
  els.suggestError.hidden = true;
  els.suggestBody.hidden = true;
  els.suggestLoading.hidden = false;

  try {
    const response = await fetch("/api/recommendations");
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      els.suggestError.textContent =
        (payload && payload.error) || "Couldn't build suggestions right now.";
      els.suggestError.hidden = false;
      return;
    }
    renderSuggestions(payload || {});
  } catch (_err) {
    els.suggestError.textContent = "Couldn't reach the server to build suggestions.";
    els.suggestError.hidden = false;
  } finally {
    els.suggestLoading.hidden = true;
  }
}

function renderSuggestions(data) {
  const useSoon = Array.isArray(data.use_soon) ? data.use_soon : [];
  const recipes = Array.isArray(data.recipes) ? data.recipes : [];
  const shopping = Array.isArray(data.shopping) ? data.shopping : [];

  // Use soon.
  els.useSoonList.innerHTML = "";
  els.useSoonSection.hidden = useSoon.length === 0;
  els.useSoonCount.textContent = String(useSoon.length);
  for (const u of useSoon) els.useSoonList.appendChild(buildUseSoonRow(u));

  // Leftovers first.
  const leftovers = Array.isArray(data.leftovers) ? data.leftovers : [];
  els.leftoversList.innerHTML = "";
  els.leftoversSection.hidden = leftovers.length === 0;
  for (const l of leftovers) {
    const days = Number.isFinite(l.days_left)
      ? (l.days_left < 0 ? "past its date" : l.days_left === 0 ? "eat today" : `${l.days_left} day${l.days_left === 1 ? "" : "s"} left`)
      : "";
    els.leftoversList.appendChild(buildUseSoonRow({
      name: l.name, reason: days, severity: Number.isFinite(l.days_left) && l.days_left < 0 ? "overdue" : "soon",
    }));
  }
  loadMealWeek();

  // Recipes (with a cuisine filter built from what's actually suggested).
  lastSuggestedRecipes = recipes;
  renderCuisineFilter(recipes);
  renderRecipeList();

  // Shopping.
  els.shoppingList.innerHTML = "";
  els.shoppingSection.hidden = shopping.length === 0;
  for (const s of shopping) els.shoppingList.appendChild(buildShoppingRow(s));

  // ML transparency line.
  const ml = data.ml || {};
  if (ml.backend === "embedding" && ml.dim) {
    els.suggestMl.textContent =
      `Recipes ranked by a ${ml.dim}-dimension ingredient-embedding model we trained on our recipe set, blended with how much of each recipe you already have and what's expiring.`;
  } else {
    els.suggestMl.textContent =
      "Recipes ranked by how much of each recipe you already have and what's expiring.";
  }

  els.suggestBody.hidden = false;
}

async function loadMealWeek() {
  try {
    const response = await fetch("/api/meals");
    if (!response.ok) return;
    const data = await response.json();
    const week = data.week || {};
    if (!week.meals) {
      els.mealWeek.hidden = true;
      return;
    }
    let text = `This week you've cooked ${week.meals} meal${week.meals === 1 ? "" : "s"}`;
    if (week.calories_total) {
      text += `, about ${week.calories_total} kcal per serving across the ${week.calories_known} with known calories`;
    }
    const recent = (data.meals || []).slice(0, 3).map((m) => m.title).filter(Boolean);
    if (recent.length) text += `. Latest: ${recent.join(", ")}. Chef avoids repeating these for 3 days.`;
    els.mealWeek.textContent = text;
    els.mealWeek.hidden = false;
  } catch (_err) {
    // optional
  }
}

let lastSuggestedRecipes = [];
let activeCuisine = "all";

function renderCuisineFilter(recipes) {
  const counts = new Map();
  for (const r of recipes) {
    if (!r.cuisine) continue;
    const entry = counts.get(r.cuisine) || { label: r.cuisine_label || r.cuisine, n: 0 };
    entry.n += 1;
    counts.set(r.cuisine, entry);
  }
  els.cuisineFilter.innerHTML = "";
  if (counts.size < 2) {
    els.cuisineFilter.hidden = true;
    activeCuisine = "all";
    return;
  }
  if (activeCuisine !== "all" && !counts.has(activeCuisine)) activeCuisine = "all";
  const options = [["all", { label: "All", n: recipes.length }],
    ...[...counts.entries()].sort((a, b) => b[1].n - a[1].n)];
  for (const [key, { label, n }] of options) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "cuisine-chip";
    btn.setAttribute("aria-pressed", String(key === activeCuisine));
    btn.textContent = `${label} · ${n}`;
    btn.addEventListener("click", () => {
      activeCuisine = key;
      renderCuisineFilter(lastSuggestedRecipes);
      renderRecipeList();
    });
    els.cuisineFilter.appendChild(btn);
  }
  els.cuisineFilter.hidden = false;
}

function renderRecipeList() {
  const shown = activeCuisine === "all"
    ? lastSuggestedRecipes
    : lastSuggestedRecipes.filter((r) => r.cuisine === activeCuisine);
  els.recipesList.innerHTML = "";
  els.recipesCount.textContent = String(shown.length);
  els.recipesEmpty.hidden = lastSuggestedRecipes.length > 0;
  for (const r of shown) els.recipesList.appendChild(buildRecipeCard(r));
}

function buildUseSoonRow(u) {
  const row = document.createElement("div");
  row.className = "use-soon-row";

  const badgeKind = SEVERITY_BADGE[u.severity] || "use_soon";
  const badge = document.createElement("span");
  badge.className = `badge badge-${badgeKind}`;
  badge.textContent = u.name;

  const reason = document.createElement("span");
  reason.className = "muted small";
  reason.textContent = u.reason || "";

  row.append(badge, reason);
  return row;
}

function buildRecipeCard(recipe) {
  const card = document.createElement("div");
  card.className = "card recipe-card";

  const head = document.createElement("div");
  head.className = "card-head";
  const title = document.createElement("h3");
  title.className = "card-name";
  title.textContent = recipe.title || "Recipe";
  head.appendChild(title);
  if (Number.isFinite(recipe.time_min)) {
    const time = document.createElement("span");
    time.className = "recipe-time muted small";
    time.textContent = `⏱ ${recipe.time_min} min`;
    head.appendChild(time);
  }
  card.appendChild(head);

  // Status tags: ready-to-cook and/or uses-expiring.
  const tags = document.createElement("div");
  tags.className = "recipe-tags";
  if (recipe.can_make) {
    const ready = document.createElement("span");
    ready.className = "recipe-tag recipe-tag-ready";
    ready.textContent = "✓ Ready to cook";
    tags.appendChild(ready);
  }
  if (Array.isArray(recipe.uses_expiring) && recipe.uses_expiring.length) {
    const uses = document.createElement("span");
    uses.className = "recipe-tag recipe-tag-expiring";
    uses.textContent = `Uses your ${recipe.uses_expiring.join(", ")}`;
    tags.appendChild(uses);
  }
  if (recipe.cooked_recently) {
    const rep = document.createElement("span");
    rep.className = "recipe-tag recipe-tag-kcal";
    rep.textContent = "Cooked recently";
    tags.appendChild(rep);
  }
  if (recipe.cuisine_label) {
    const c = document.createElement("span");
    c.className = "recipe-tag recipe-tag-cuisine";
    c.textContent = recipe.cuisine_label;
    c.title = "Cuisine guessed by our trained classifier";
    tags.appendChild(c);
  }
  if (Number.isFinite(recipe.calories)) {
    const kcal = document.createElement("span");
    kcal.className = "recipe-tag recipe-tag-kcal";
    kcal.textContent = `${Math.round(recipe.calories)} kcal`;
    kcal.title = "Per serving, from the source recipe";
    tags.appendChild(kcal);
  }
  if (tags.children.length) card.appendChild(tags);

  if (recipe.why) {
    const why = document.createElement("p");
    why.className = "recipe-why muted small";
    why.textContent = recipe.why;
    card.appendChild(why);
  }

  // Have / need chip rows.
  if (Array.isArray(recipe.matched) && recipe.matched.length) {
    card.appendChild(chipRow("Have", recipe.matched, "chip-have"));
  }
  if (Array.isArray(recipe.missing) && recipe.missing.length) {
    card.appendChild(chipRow("Need", recipe.missing, "chip-need"));
  }

  // Coverage bar.
  if (Number.isFinite(recipe.coverage)) {
    const bar = document.createElement("div");
    bar.className = "recipe-cov";
    const fill = document.createElement("div");
    fill.className = "recipe-cov-fill";
    fill.style.width = `${Math.round(recipe.coverage * 100)}%`;
    bar.appendChild(fill);
    card.appendChild(bar);
  }

  // "Cook it" → opens Cook Mode (guided steps, timers, voice, swap ideas).
  if (recipe.id) {
    const actions = document.createElement("div");
    actions.className = "recipe-card-actions";
    const cookBtn = document.createElement("button");
    cookBtn.type = "button";
    cookBtn.className = "btn-cook";
    cookBtn.textContent = "👨‍🍳 Cook it";
    cookBtn.addEventListener("click", () => openCookMode(recipe.id));
    actions.appendChild(cookBtn);
    card.appendChild(actions);
  }

  return card;
}

// A labelled row of small chips (e.g. "Have: Onion Tomato Garlic").
function chipRow(label, names, chipClass) {
  const row = document.createElement("p");
  row.className = "recipe-chip-row";
  const lead = document.createElement("span");
  lead.className = "recipe-chip-label muted small";
  lead.textContent = `${label}: `;
  row.appendChild(lead);
  for (const name of names) {
    const chip = document.createElement("span");
    chip.className = `chip ${chipClass}`;
    chip.textContent = name;
    row.appendChild(chip);
  }
  return row;
}

// --- Semantic recipe search -------------------------------------------------

async function searchRecipes(e) {
  if (e) e.preventDefault();
  const query = (els.recipeSearchInput.value || "").trim();
  els.recipeSearchError.hidden = true;
  if (!query) {
    els.recipeSearchResults.innerHTML = "";
    els.recipeSearchStatus.hidden = true;
    return;
  }
  els.recipeSearchStatus.hidden = false;
  els.recipeSearchStatus.textContent = "Searching…";
  try {
    const response = await fetch(`/api/recipes/search?q=${encodeURIComponent(query)}`);
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      els.recipeSearchError.textContent =
        (payload && payload.error) || "Couldn't search recipes right now.";
      els.recipeSearchError.hidden = false;
      els.recipeSearchStatus.hidden = true;
      return;
    }
    const results = (payload && payload.results) || [];
    renderRecipeSearch(
      results,
      results.length
        ? `${results.length} recipe${results.length === 1 ? "" : "s"} for “${query}”`
        : `No recipes matched “${query}”. Try an ingredient or a dish style.`,
    );
  } catch (_err) {
    els.recipeSearchError.textContent = "Couldn't reach the server to search recipes.";
    els.recipeSearchError.hidden = false;
    els.recipeSearchStatus.hidden = true;
  }
}

async function findSimilarRecipes(recipeId, title, button) {
  if (!recipeId) return;
  els.recipeSearchError.hidden = true;
  const original = button ? button.textContent : "";
  if (button) {
    button.disabled = true;
    button.textContent = "Finding…";
  }
  try {
    const response = await fetch(`/api/recipes/${encodeURIComponent(recipeId)}/similar`);
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      els.recipeSearchError.textContent =
        (payload && payload.error) || "Couldn't find similar recipes right now.";
      els.recipeSearchError.hidden = false;
      return;
    }
    const results = (payload && payload.results) || [];
    renderRecipeSearch(
      results,
      results.length ? `Recipes similar to “${title}”` : `No similar recipes for “${title}”.`,
    );
    els.recipeSearchResults.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (_err) {
    els.recipeSearchError.textContent = "Couldn't reach the server for similar recipes.";
    els.recipeSearchError.hidden = false;
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = original;
    }
  }
}

function renderRecipeSearch(results, statusText) {
  els.recipeSearchStatus.hidden = false;
  els.recipeSearchStatus.textContent = statusText;
  els.recipeSearchResults.innerHTML = "";
  for (const r of results) els.recipeSearchResults.appendChild(buildSearchRecipeCard(r));
}

function buildSearchRecipeCard(r) {
  const card = document.createElement("div");
  card.className = "card recipe-card search-recipe-card";

  const head = document.createElement("div");
  head.className = "card-head";
  const title = document.createElement("h3");
  title.className = "card-name";
  title.textContent = r.title || "Recipe";
  head.appendChild(title);
  if (Number.isFinite(r.similarity) && r.similarity > 0) {
    const match = document.createElement("span");
    match.className = "match-badge";
    match.textContent = `${Math.round(r.similarity * 100)}% match`;
    head.appendChild(match);
  }
  card.appendChild(head);

  // Time + tag chips.
  const meta = document.createElement("div");
  meta.className = "recipe-tags";
  if (Number.isFinite(r.time_min)) {
    const time = document.createElement("span");
    time.className = "recipe-tag";
    time.textContent = `⏱ ${r.time_min} min`;
    meta.appendChild(time);
  }
  for (const tag of Array.isArray(r.tags) ? r.tags : []) {
    const chip = document.createElement("span");
    chip.className = "recipe-tag";
    chip.textContent = tag;
    meta.appendChild(chip);
  }
  if (meta.children.length) card.appendChild(meta);

  // Why it matched.
  const whyBits = [];
  if (Array.isArray(r.matched) && r.matched.length) whyBits.push(r.matched.join(", "));
  if (Array.isArray(r.matched_terms) && r.matched_terms.length) whyBits.push(r.matched_terms.join(", "));
  if (whyBits.length) {
    const why = document.createElement("p");
    why.className = "recipe-why muted small";
    why.textContent = `Matches ${whyBits.join(" · ")}`;
    card.appendChild(why);
  }

  // Full ingredient list (muted).
  if (Array.isArray(r.ingredients) && r.ingredients.length) {
    const ing = document.createElement("p");
    ing.className = "recipe-ingredients muted small";
    ing.textContent = r.ingredients.join(", ");
    card.appendChild(ing);
  }

  const actions = document.createElement("div");
  actions.className = "search-card-actions";
  if (r.id) {
    const cookBtn = document.createElement("button");
    cookBtn.type = "button";
    cookBtn.className = "btn-cook";
    cookBtn.textContent = "👨‍🍳 Cook it";
    cookBtn.addEventListener("click", () => openCookMode(r.id));
    actions.appendChild(cookBtn);
  }
  const similarBtn = document.createElement("button");
  similarBtn.type = "button";
  similarBtn.className = "btn-similar";
  similarBtn.textContent = "Find similar";
  similarBtn.addEventListener("click", () => findSimilarRecipes(r.id, r.title, similarBtn));
  actions.appendChild(similarBtn);
  card.appendChild(actions);

  return card;
}

function buildShoppingRow(s) {
  const row = document.createElement("div");
  row.className = "shopping-row";

  const item = document.createElement("span");
  item.className = "shopping-item";
  item.textContent = s.item;

  const unlocks = document.createElement("span");
  unlocks.className = "muted small";
  const titles = Array.isArray(s.unlocks) ? s.unlocks : [];
  unlocks.textContent = titles.length
    ? `unlocks ${titles.join(", ")}`
    : "";

  row.append(item, unlocks);
  return row;
}

function showPerishError(message) {
  els.perishError.textContent = message;
  els.perishError.hidden = false;
}

function hidePerishError() {
  els.perishError.hidden = true;
  els.perishError.textContent = "";
}

// Format a bare 'YYYY-MM-DD' as a local date without a timezone off-by-one.
function formatDate(ymd) {
  if (!ymd) return "";
  const parts = String(ymd).split("-");
  if (parts.length !== 3) return ymd;
  const [y, m, d] = parts.map((n) => parseInt(n, 10));
  const date = new Date(y, m - 1, d);
  if (isNaN(date.getTime())) return ymd;
  return date.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}
