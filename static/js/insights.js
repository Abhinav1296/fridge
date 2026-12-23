/* Frost frontend — Analytics: waste and spend dashboard.
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

// --- Analytics (waste & spend dashboard) ------------------------------------
async function loadAnalytics() {
  els.analyticsError.hidden = true;
  els.analyticsBody.hidden = true;
  els.analyticsLoading.hidden = false;

  try {
    const response = await fetch("/api/analytics");
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      els.analyticsError.textContent =
        (payload && payload.error) || "Couldn't load your analytics right now.";
      els.analyticsError.hidden = false;
      return;
    }
    renderAnalytics(payload || {});
  } catch (_err) {
    els.analyticsError.textContent = "Couldn't reach the server to load your analytics.";
    els.analyticsError.hidden = false;
  } finally {
    els.analyticsLoading.hidden = true;
  }
}

function renderAnalytics(data) {
  const totals = data.totals || {};
  const money = data.money || {};
  const topWasted = Array.isArray(data.top_wasted) ? data.top_wasted : [];
  const byWeek = Array.isArray(data.by_week) ? data.by_week : [];
  const hasData = !!data.has_data;

  els.analyticsHeadline.textContent = data.headline || "";

  // --- Metric tiles ---
  els.analyticsMetrics.innerHTML = "";
  els.analyticsMetrics.appendChild(
    buildStat(String(totals.events || 0), "Items logged", "plan-stat-solver")
  );
  els.analyticsMetrics.appendChild(buildStat(String(totals.used || 0), "Used"));
  els.analyticsMetrics.appendChild(
    buildStat(String(totals.wasted || 0), "Wasted", "plan-stat-waste")
  );
  els.analyticsMetrics.appendChild(
    buildStat(`${fmtNum(data.waste_rate)}%`, "Waste rate", "plan-stat-waste")
  );
  if (money.has_cost) {
    els.analyticsMetrics.appendChild(buildStat(fmtNum(money.wasted), "Value wasted", "plan-stat-waste"));
    els.analyticsMetrics.appendChild(buildStat(fmtNum(money.saved), "Value used"));
  }

  // --- Empty state vs charts ---
  els.analyticsEmpty.hidden = hasData;

  // Weekly trend.
  els.analyticsTrend.innerHTML = "";
  if (hasData) {
    els.analyticsTrend.appendChild(buildTrendChart(byWeek));
    els.analyticsTrendSection.hidden = false;
  } else {
    els.analyticsTrendSection.hidden = true;
  }

  // Most wasted.
  els.analyticsTop.innerHTML = "";
  if (topWasted.length) {
    els.analyticsTopCount.textContent = String(topWasted.length);
    for (const item of topWasted) {
      els.analyticsTop.appendChild(buildTopWastedRow(item, money.has_cost));
    }
    els.analyticsTopSection.hidden = false;
  } else {
    els.analyticsTopSection.hidden = true;
  }

  els.analyticsBody.hidden = false;
}

// A small stacked-bar chart: one column per week, used (green) below wasted (red), heights
// scaled to the busiest week. Legend-free — each bar carries a descriptive tooltip.
function buildTrendChart(byWeek) {
  const chart = document.createElement("div");
  chart.className = "trend-chart";
  const maxTotal = Math.max(1, ...byWeek.map((w) => (w.used || 0) + (w.wasted || 0)));

  for (const week of byWeek) {
    const used = week.used || 0;
    const wasted = week.wasted || 0;

    const col = document.createElement("div");
    col.className = "trend-col";

    const bar = document.createElement("div");
    bar.className = "trend-bar";
    bar.title = `Week of ${formatDate(week.week_start)}: ${used} used · ${wasted} wasted`;

    const usedSeg = document.createElement("div");
    usedSeg.className = "trend-seg trend-seg-used";
    usedSeg.style.height = `${(used / maxTotal) * 100}%`;
    const wastedSeg = document.createElement("div");
    wastedSeg.className = "trend-seg trend-seg-wasted";
    wastedSeg.style.height = `${(wasted / maxTotal) * 100}%`;
    // column-reverse stacking: used sits at the bottom, wasted on top.
    bar.append(usedSeg, wastedSeg);

    const label = document.createElement("span");
    label.className = "trend-label muted small";
    label.textContent = formatWeekLabel(week.week_start);

    col.append(bar, label);
    chart.appendChild(col);
  }
  return chart;
}

function buildTopWastedRow(item, hasCost) {
  const row = document.createElement("div");
  row.className = "top-wasted-row";

  const name = document.createElement("span");
  name.className = "top-wasted-name";
  name.textContent = item.name || item.token || "—";

  const count = document.createElement("span");
  count.className = "badge badge-spoiled";
  const n = item.wasted || 0;
  count.textContent = `${n}×`;

  row.append(name, count);

  if (hasCost && Number.isFinite(Number(item.cost)) && Number(item.cost) > 0) {
    const cost = document.createElement("span");
    cost.className = "muted small top-wasted-cost";
    cost.textContent = fmtNum(item.cost);
    row.appendChild(cost);
  }
  return row;
}

// Manually log a used/wasted item that wasn't a tracked perishable.
async function logWaste(event) {
  if (wasteBusy) return;
  hideWasteError();
  const name = els.wasteName.value.trim();
  const costRaw = els.wasteCost.value.trim();
  if (!name) {
    showWasteError("Enter what the item is.");
    return;
  }
  const body = { name, event };
  if (costRaw !== "") {
    const cost = Number(costRaw);
    if (!Number.isFinite(cost) || cost < 0) {
      showWasteError("Enter a cost as a non-negative number, or leave it blank.");
      return;
    }
    body.est_cost = cost;
  }

  wasteBusy = true;
  els.wasteUsed.disabled = true;
  els.wasteWasted.disabled = true;

  try {
    const response = await fetch("/api/waste", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      showWasteError((payload && payload.error) || "Couldn't save that right now.");
      return;
    }
    els.wasteForm.reset();
    els.wasteName.focus();
    showWasteNotice(`Logged “${name}” as ${event}.`);
    loadAnalytics();
  } catch (_err) {
    showWasteError("Couldn't reach the server to save that.");
  } finally {
    wasteBusy = false;
    els.wasteUsed.disabled = false;
    els.wasteWasted.disabled = false;
  }
}

function showWasteNotice(message) {
  els.wasteNotice.textContent = message;
  els.wasteNotice.hidden = false;
}

function showWasteError(message) {
  els.wasteNotice.hidden = true;
  els.wasteError.textContent = message;
  els.wasteError.hidden = false;
}

function hideWasteError() {
  els.wasteError.hidden = true;
  els.wasteError.textContent = "";
  els.wasteNotice.hidden = true;
}

// A compact week label for the trend chart's x-axis, e.g. "Sep 15".
function formatWeekLabel(ymd) {
  if (!ymd) return "";
  const parts = String(ymd).split("-");
  if (parts.length !== 3) return ymd;
  const [y, m, d] = parts.map((n) => parseInt(n, 10));
  const date = new Date(y, m - 1, d);
  if (isNaN(date.getTime())) return ymd;
  return date.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}
