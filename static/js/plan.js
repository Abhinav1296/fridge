/* Frost frontend — Zero-waste meal plan (optimizer).
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

// --- Meal Plan (zero-waste optimizer) ---------------------------------------
// Remember the last plan so "Add all to my list" can post its shopping list.
let lastPlanShopping = [];

async function loadPlan(options) {
  const opts = options || {};
  // Autopilot week: a fixed 7-day, 3-meal horizon regardless of the controls.
  const autopilot = opts.autopilot === true;
  const days = autopilot ? 7 : parseInt(els.planDays.value, 10) || 3;
  const mealsPerDay = autopilot ? 3 : parseInt(els.planMeals.value, 10) || 2;

  // Reflect the horizon in the controls so the UI stays truthful in autopilot mode.
  if (autopilot) {
    if (els.planDays) els.planDays.value = "7";
    if (els.planMeals) els.planMeals.value = "3";
  }

  const budget = parseBudgetInput();
  const body = { days, meals_per_day: mealsPerDay };
  if (budget != null) body.budget = budget;

  els.planError.hidden = true;
  els.planBody.hidden = true;
  els.planLoading.hidden = false;
  if (els.planBuild) els.planBuild.disabled = true;
  if (els.planWeek) els.planWeek.disabled = true;

  try {
    const response = await fetch("/api/plan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      els.planError.textContent =
        (payload && payload.error) || "Couldn't build a meal plan right now.";
      els.planError.hidden = false;
      return;
    }
    renderPlan(payload || {});
  } catch (_err) {
    els.planError.textContent = "Couldn't reach the server to build a meal plan.";
    els.planError.hidden = false;
  } finally {
    els.planLoading.hidden = true;
    if (els.planBuild) els.planBuild.disabled = false;
    if (els.planWeek) els.planWeek.disabled = false;
  }
}

// Read the optional budget cap. Blank / non-numeric → null (no cap); negative clamps to 0.
function parseBudgetInput() {
  if (!els.planBudget) return null;
  const raw = String(els.planBudget.value || "").trim();
  if (!raw) return null;
  const n = Number(raw);
  if (!Number.isFinite(n)) return null;
  return Math.max(0, n);
}

// Format a money amount with the plan's currency symbol (defaults to ₹).
function formatMoney(amount, currency) {
  const sym = currency || "₹";
  const n = Number(amount);
  if (!Number.isFinite(n)) return "";
  // Whole numbers read cleaner without trailing ".0"; keep cents otherwise.
  const body = Number.isInteger(n) ? String(n) : n.toFixed(2);
  return `${sym}${body}`;
}

function renderPlan(data) {
  const plan = Array.isArray(data.plan) ? data.plan : [];
  const metrics = data.metrics || {};
  const notes = Array.isArray(data.notes) ? data.notes : [];
  const shopping = Array.isArray(data.shopping_list) ? data.shopping_list : [];
  const atRisk = Array.isArray(data.at_risk_remaining) ? data.at_risk_remaining : [];
  const byDay = Array.isArray(data.by_day) ? data.by_day : [];
  const currency = metrics.currency || "₹";
  const priced = Number.isFinite(metrics.shopping_cost);

  // Keep the budget field's currency hint in step with the server's currency.
  if (els.planBudgetCur) els.planBudgetCur.textContent = `(${currency}, optional)`;

  // --- Metric tiles ---
  els.planMetrics.innerHTML = "";
  const solverLabel = data.solver === "ilp" ? "Exact optimizer" : "Fast heuristic";
  els.planMetrics.appendChild(buildStat(solverLabel, "Solver", "plan-stat-solver"));
  if (metrics.slots) {
    els.planMetrics.appendChild(
      buildStat(`${metrics.slots_filled ?? plan.length}/${metrics.slots}`, "Meals planned")
    );
  }
  if (metrics.urgent_total) {
    const pct = metrics.waste_avoided_pct;
    els.planMetrics.appendChild(
      buildStat(
        `${metrics.urgent_used}/${metrics.urgent_total}`,
        pct != null ? `At-risk used (${pct}%)` : "At-risk used",
        "plan-stat-waste"
      )
    );
  }
  if (metrics.calories && Number.isFinite(metrics.calories.average_per_meal)) {
    els.planMetrics.appendChild(
      buildStat(
        `~${metrics.calories.average_per_meal} kcal`,
        `Avg per meal (${metrics.calories.known_meals} of ${plan.length} known)`
      )
    );
  }
  if (Number.isFinite(metrics.distinct_ingredients_used)) {
    els.planMetrics.appendChild(
      buildStat(String(metrics.distinct_ingredients_used), "Ingredients used")
    );
  }
  if (Number.isFinite(metrics.new_ingredients_to_buy)) {
    els.planMetrics.appendChild(
      buildStat(String(metrics.new_ingredients_to_buy), "To buy")
    );
  }

  // --- Cost tiles (only when the plan is priced) ---
  if (priced) {
    // Shopping cost — highlighted green within budget, amber when over.
    let costClass = "plan-stat-cost";
    let costLabel = "Est. shopping cost";
    if (Number.isFinite(metrics.budget)) {
      const within = metrics.within_budget !== false;
      costClass += within ? " plan-stat-ok" : " plan-stat-over";
      costLabel = within
        ? `Within ${formatMoney(metrics.budget, currency)} budget`
        : `Over ${formatMoney(metrics.budget, currency)} budget`;
    }
    els.planMetrics.appendChild(
      buildStat(formatMoney(metrics.shopping_cost, currency), costLabel, costClass)
    );
    if (Number.isFinite(metrics.pantry_value_used) && metrics.pantry_value_used > 0) {
      els.planMetrics.appendChild(
        buildStat(
          formatMoney(metrics.pantry_value_used, currency),
          "Pantry value used",
          "plan-stat-pantry"
        )
      );
    }
  }

  // --- Notes ---
  els.planNotes.innerHTML = "";
  for (const note of notes) {
    const p = document.createElement("p");
    p.className = "plan-note";
    p.textContent = note;
    els.planNotes.appendChild(p);
  }
  if (data.review) els.planNotes.appendChild(buildPlanReview(data.review));

  // --- Day-by-day breakdown (Autopilot week) ---
  els.planByday.innerHTML = "";
  const showByDay = byDay.length > 1;
  els.planBydaySection.hidden = !showByDay;
  if (showByDay) {
    for (const day of byDay) {
      els.planByday.appendChild(buildPlanDayCard(day, currency));
    }
  }

  // --- Meal cards / empty state ---
  els.planMealsList.innerHTML = "";
  els.planEmpty.hidden = plan.length > 0;
  for (const meal of plan) {
    els.planMealsList.appendChild(buildPlanMealCard(meal, currency));
  }

  // --- Shopping list ---
  lastPlanShopping = shopping;
  els.planShopping.innerHTML = "";
  els.planShoppingSection.hidden = shopping.length === 0;
  els.planShoppingCount.textContent = String(shopping.length);
  if (els.planShoppingAdded) els.planShoppingAdded.hidden = true;
  if (els.planShoppingAddall) {
    els.planShoppingAddall.disabled = false;
    els.planShoppingAddall.textContent = "Add all to my list";
  }
  for (const s of shopping) {
    els.planShopping.appendChild(buildPlanShoppingRow(s, currency));
  }

  // --- Still at risk ---
  els.planAtrisk.innerHTML = "";
  els.planAtriskSection.hidden = atRisk.length === 0;
  for (const row of atRisk) {
    els.planAtrisk.appendChild(buildUseSoonRow(row));
  }

  // --- Nutrition (optional) ---
  const nutrition = metrics.nutrition;
  if (nutrition) {
    els.planNutrition.innerHTML = "";
    els.planNutrition.appendChild(buildStat(`${nutrition.kcal}`, "kcal"));
    els.planNutrition.appendChild(buildStat(`${nutrition.protein_g} g`, "Protein"));
    els.planNutrition.appendChild(buildStat(`${nutrition.carbs_g} g`, "Carbs"));
    els.planNutrition.appendChild(buildStat(`${nutrition.fat_g} g`, "Fat"));
    els.planNutritionBasis.textContent = nutrition.basis || "";
    els.planNutritionSection.hidden = false;
  } else {
    els.planNutritionSection.hidden = true;
  }

  els.planBody.hidden = false;
}

// "Chef checked this plan": what the plan checker looked at, fixed, and couldn't fix.
function buildPlanReview(review) {
  const fixed = Array.isArray(review.fixed) ? review.fixed : [];
  const remaining = Array.isArray(review.remaining) ? review.remaining : [];
  const checks = Array.isArray(review.checks) ? review.checks : [];
  const box = document.createElement("details");
  box.className = "plan-review";
  box.open = fixed.length > 0;
  const summary = document.createElement("summary");
  const rounds = review.rounds || 1;
  summary.textContent = fixed.length
    ? `🔍 Chef checked this plan and fixed ${fixed.length} problem${fixed.length === 1 ? "" : "s"} (${rounds} round${rounds === 1 ? "" : "s"})`
    : "🔍 Chef checked this plan: no problems found";
  box.appendChild(summary);
  const list = document.createElement("ul");
  list.className = "plan-review-list small";
  for (const text of fixed) {
    const li = document.createElement("li");
    li.dataset.state = "fixed";
    li.textContent = `Fixed: ${text}`;
    list.appendChild(li);
  }
  for (const text of remaining) {
    const li = document.createElement("li");
    li.dataset.state = "left";
    li.textContent = `Still there: ${text}`;
    list.appendChild(li);
  }
  if (list.children.length) box.appendChild(list);
  if (checks.length) {
    const p = document.createElement("p");
    p.className = "muted small";
    p.textContent = `Checked: ${checks.join(", ")}.`;
    box.appendChild(p);
  }
  return box;
}

// One "big number + label" tile for the metrics/nutrition strips.
function buildStat(value, label, extraClass) {
  const stat = document.createElement("div");
  stat.className = `plan-stat${extraClass ? " " + extraClass : ""}`;
  const val = document.createElement("div");
  val.className = "plan-stat-value";
  val.textContent = value;
  const lab = document.createElement("div");
  lab.className = "plan-stat-label muted small";
  lab.textContent = label;
  stat.append(val, lab);
  return stat;
}

function buildPlanMealCard(meal, currency) {
  const card = document.createElement("div");
  card.className = "card plan-meal-card";

  const head = document.createElement("div");
  head.className = "card-head";
  const title = document.createElement("h3");
  title.className = "card-name";
  const slot = Number.isFinite(meal.slot) ? meal.slot : "";
  title.textContent = slot ? `Meal ${slot}: ${meal.title || "Recipe"}` : (meal.title || "Recipe");
  head.appendChild(title);
  const meta = document.createElement("div");
  meta.className = "card-head-meta";
  if (Number.isFinite(meal.time_min)) {
    const time = document.createElement("span");
    time.className = "recipe-time muted small";
    time.textContent = `⏱ ${meal.time_min} min`;
    meta.appendChild(time);
  }
  if (Number.isFinite(meal.calories)) {
    const kcal = document.createElement("span");
    kcal.className = "recipe-time muted small";
    kcal.textContent = `${meal.calories} kcal`;
    kcal.title = "Per serving, from the source recipe";
    meta.appendChild(kcal);
  }
  // Per-meal top-up cost (0 when everything is already on hand).
  if (Number.isFinite(meal.est_cost)) {
    const cost = document.createElement("span");
    cost.className = meal.est_cost > 0 ? "meal-cost" : "meal-cost meal-cost-free";
    cost.textContent = meal.est_cost > 0 ? `+${formatMoney(meal.est_cost, currency)}` : "on hand";
    meta.appendChild(cost);
  }
  if (meta.childElementCount) head.appendChild(meta);
  card.appendChild(head);

  // "Uses your …expiring" highlight — the zero-waste payoff, shown first.
  if (Array.isArray(meal.uses_expiring) && meal.uses_expiring.length) {
    const tags = document.createElement("div");
    tags.className = "recipe-tags";
    const uses = document.createElement("span");
    uses.className = "recipe-tag recipe-tag-expiring";
    uses.textContent = `Uses up ${meal.uses_expiring.join(", ")}`;
    tags.appendChild(uses);
    card.appendChild(tags);
  }

  if (Array.isArray(meal.uses) && meal.uses.length) {
    card.appendChild(chipRow("Uses", meal.uses, "chip-have"));
  }
  if (Array.isArray(meal.to_buy) && meal.to_buy.length) {
    card.appendChild(chipRow("Buy", meal.to_buy, "chip-need"));
  }

  // "Mark cooked" closes the loop: it consumes the on-hand ingredients (decrementing the
  // fridge) and logs each as "used" for the Analytics tab. Only offered when the meal
  // actually draws on inventory — a shopping-only meal has nothing to decrement.
  if (Array.isArray(meal.uses) && meal.uses.length) {
    const actions = document.createElement("div");
    actions.className = "plan-meal-actions";

    const cookBtn = document.createElement("button");
    cookBtn.type = "button";
    cookBtn.className = "btn-cook";
    cookBtn.textContent = "🍳 Mark cooked";

    const status = document.createElement("span");
    status.className = "plan-cook-status muted small";
    status.hidden = true;

    cookBtn.addEventListener("click", () => cookMeal(meal, cookBtn, status));
    actions.append(cookBtn, status);
    card.appendChild(actions);
  }

  return card;
}

// Mark a planned meal cooked: consume its on-hand ingredients (decrementing the fridge)
// and log each as "used" so waste trends down. Closes plan → consumption → inventory.
async function cookMeal(meal, button, status) {
  const uses = Array.isArray(meal.uses)
    ? meal.uses.filter((u) => u && String(u).trim())
    : [];
  if (!uses.length) return;

  button.disabled = true;
  button.textContent = "Cooking…";
  status.hidden = true;
  status.classList.remove("cook-error");

  try {
    const response = await fetch("/api/cook", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ uses, title: meal.title || "Recipe" }),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      button.disabled = false;
      button.textContent = "🍳 Mark cooked";
      status.hidden = false;
      status.classList.add("cook-error");
      status.textContent = (payload && payload.error) || "Couldn't mark that cooked.";
      return;
    }

    button.textContent = "✓ Cooked";
    button.classList.add("btn-cook-done");
    status.hidden = false;
    const cleared = (payload && payload.cleared_perishables) || 0;
    status.textContent = cleared
      ? `Inventory updated · cleared ${cleared} at-risk item${cleared === 1 ? "" : "s"}.`
      : "Inventory updated.";

    // Reflect the decremented inventory and the new "used" events on other tabs.
    loadFridge();
    if (analyticsLoadedOnce) loadAnalytics();
  } catch (_err) {
    button.disabled = false;
    button.textContent = "🍳 Mark cooked";
    status.hidden = false;
    status.classList.add("cook-error");
    status.textContent = "Couldn't reach the server.";
  }
}

function buildPlanShoppingRow(s, currency) {
  const row = document.createElement("div");
  row.className = "shopping-row";

  const item = document.createElement("span");
  item.className = "shopping-item";
  item.textContent = s.item;

  const forRecipes = document.createElement("span");
  forRecipes.className = "muted small";
  const titles = Array.isArray(s.for_recipes) ? s.for_recipes : [];
  forRecipes.textContent = titles.length ? `for ${titles.join(", ")}` : "";

  row.append(item, forRecipes);

  // Priced plans show the per-item estimate on the right.
  if (Number.isFinite(s.est_cost)) {
    const price = document.createElement("span");
    price.className = "shopping-price";
    price.textContent = formatMoney(s.est_cost, currency);
    row.appendChild(price);
  }
  return row;
}

// One day's card in the Autopilot week breakdown: its meals + the day's top-up cost.
function buildPlanDayCard(day, currency) {
  const card = document.createElement("div");
  card.className = "card plan-day-card";

  const head = document.createElement("div");
  head.className = "plan-day-head";
  const label = document.createElement("h4");
  label.className = "plan-day-label";
  label.textContent = `Day ${day.day}`;
  head.appendChild(label);
  if (Number.isFinite(day.est_cost)) {
    const cost = document.createElement("span");
    cost.className = day.est_cost > 0 ? "plan-day-cost" : "plan-day-cost meal-cost-free";
    cost.textContent = day.est_cost > 0 ? `+${formatMoney(day.est_cost, currency)}` : "on hand";
    head.appendChild(cost);
  }
  card.appendChild(head);

  const meals = Array.isArray(day.meals) ? day.meals : [];
  const list = document.createElement("ul");
  list.className = "plan-day-meals";
  for (const meal of meals) {
    const li = document.createElement("li");
    li.className = "plan-day-meal";
    const name = document.createElement("span");
    name.className = "plan-day-meal-name";
    name.textContent = meal.title || "Recipe";
    li.appendChild(name);
    if (Number.isFinite(meal.est_cost) && meal.est_cost > 0) {
      const mc = document.createElement("span");
      mc.className = "plan-day-meal-cost muted small";
      mc.textContent = `+${formatMoney(meal.est_cost, currency)}`;
      li.appendChild(mc);
    }
    list.appendChild(li);
  }
  card.appendChild(list);
  return card;
}

// "Add all to my list" — post every planned shopping item to the shared list in one call.
async function addPlanShoppingToList() {
  const items = (lastPlanShopping || [])
    .map((s) => (s && s.item ? String(s.item).trim() : ""))
    .filter(Boolean);
  if (!items.length) return;

  const btn = els.planShoppingAddall;
  const note = els.planShoppingAdded;
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Adding…";
  }
  if (note) note.hidden = true;

  try {
    const response = await fetch("/api/shopping", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items: items.map((name) => ({ name })) }),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      if (note) {
        note.hidden = false;
        note.classList.add("cook-error");
        note.textContent = (payload && payload.error) || "Couldn't add those items.";
      }
      if (btn) {
        btn.disabled = false;
        btn.textContent = "Add all to my list";
      }
      return;
    }
    const added = Array.isArray(payload && payload.added) ? payload.added.length : items.length;
    const skipped = Number.isFinite(payload && payload.skipped) ? payload.skipped : 0;
    if (btn) btn.textContent = "✓ Added";
    if (note) {
      note.hidden = false;
      note.classList.remove("cook-error");
      note.textContent = skipped
        ? `Added ${added} item${added === 1 ? "" : "s"} · ${skipped} already on your list.`
        : `Added ${added} item${added === 1 ? "" : "s"} to your shopping list.`;
    }
    // Keep the Cart tab's list in sync with the server.
    loadShopping();
  } catch (_err) {
    if (note) {
      note.hidden = false;
      note.classList.add("cook-error");
      note.textContent = "Couldn't reach the server.";
    }
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Add all to my list";
    }
  }
}
