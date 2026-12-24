/* Frost frontend — Element references, shared state, constants and small UI helpers.
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

// --- Element references -----------------------------------------------------
const els = {
  // Frost shell: the seven top-level destinations, the nav surfaces that switch
  // between them (frosted sidebar on laptop, glass tab bar + "more" sheet on phone),
  // and the segmented sub-navs inside Scan / Plan / Insights.
  dests: {
    fridge: document.getElementById("dest-fridge"),
    recipes: document.getElementById("dest-recipes"),
    scan: document.getElementById("dest-scan"),
    chef: document.getElementById("dest-chef"),
    cart: document.getElementById("dest-cart"),
    plan: document.getElementById("dest-plan"),
    insights: document.getElementById("dest-insights"),
  },
  // Every [data-dest] button across the sidebar, bottom tab bar and more-sheet.
  destItems: Array.from(document.querySelectorAll("[data-dest]")),

  // Plan (meal plan | nutrition) and Insights (analytics | history) sub-panels,
  // toggled by their [data-sub] segmented controls.
  subItems: Array.from(document.querySelectorAll("[data-sub]")),
  panelPlan: document.getElementById("panel-plan"),
  panelNutrition: document.getElementById("panel-nutrition"),
  panelAnalytics: document.getElementById("panel-analytics"),
  panelHistory: document.getElementById("panel-history"),

  // Scan source (Upload | Webcam) merged into one destination via a segmented control.
  scanModeItems: Array.from(document.querySelectorAll("#dest-scan [data-mode]")),
  panelUpload: document.getElementById("panel-upload"),
  panelWebcam: document.getElementById("panel-webcam"),

  // Theme toggles (laptop + phone), the phone "more" sheet, and the frost canvas.
  themeToggle: document.getElementById("theme-toggle"),
  themeToggleM: document.getElementById("theme-toggle-m"),
  menuBtn: document.getElementById("menu-btn"),
  moreSheet: document.getElementById("more-sheet"),
  sheetOverlay: document.getElementById("sheet-overlay"),
  frostCanvas: document.getElementById("frost-canvas"),

  // Cart count badges on the Cart nav item (sidebar + bottom bar).
  navCartCount: document.getElementById("nav-cart-count"),
  tabbarCartCount: document.getElementById("tabbar-cart-count"),

  // Real-time status indicator + transient "just updated" toast.
  liveStatus: document.getElementById("live-status"),
  liveLabel: document.getElementById("live-label"),
  liveToast: document.getElementById("live-toast"),

  // Wrapper (display:contents) around the whole capture flow (preview/loading/results).
  // It lives inside the Scan destination, so it's naturally scoped to that view.
  captureExtras: document.getElementById("capture-extras"),

  // Fridge tab (current inventory = most recent scan).
  fridgeAsof: document.getElementById("fridge-asof"),
  fridgeLoading: document.getElementById("fridge-loading"),
  fridgeEmpty: document.getElementById("fridge-empty"),
  fridgeError: document.getElementById("fridge-error"),
  fridgeBody: document.getElementById("fridge-body"),
  fridgeSummary: document.getElementById("fridge-summary"),
  fridgeCallout: document.getElementById("fridge-callout"),
  fridgeToggle: document.getElementById("fridge-toggle"),
  fridgeGroups: document.getElementById("fridge-groups"),
  fridgeUnidentified: document.getElementById("fridge-unidentified"),
  refreshFridge: document.getElementById("refresh-fridge"),
  fridgeScanCta: document.getElementById("fridge-scan-cta"),

  // History tab elements.
  historyList: document.getElementById("history-list"),
  historyLoading: document.getElementById("history-loading"),
  historyEmpty: document.getElementById("history-empty"),
  historyError: document.getElementById("history-error"),
  refreshHistory: document.getElementById("refresh-history"),

  // Suggestions tab elements.
  refreshSuggestions: document.getElementById("refresh-suggestions"),
  perishForm: document.getElementById("perish-form"),
  perishName: document.getElementById("perish-name"),
  perishDate: document.getElementById("perish-date"),
  perishError: document.getElementById("perish-error"),
  perishList: document.getElementById("perish-list"),
  perishEmpty: document.getElementById("perish-empty"),
  suggestLoading: document.getElementById("suggest-loading"),
  suggestError: document.getElementById("suggest-error"),
  suggestBody: document.getElementById("suggest-body"),
  useSoonSection: document.getElementById("use-soon-section"),
  useSoonList: document.getElementById("use-soon-list"),
  useSoonCount: document.getElementById("use-soon-count"),
  recipesSection: document.getElementById("recipes-section"),
  recipesList: document.getElementById("recipes-list"),
  cuisineFilter: document.getElementById("cuisine-filter"),
  recipesCount: document.getElementById("recipes-count"),
  recipesEmpty: document.getElementById("recipes-empty"),
  shoppingSection: document.getElementById("shopping-section"),
  shoppingList: document.getElementById("shopping-list"),
  suggestMl: document.getElementById("suggest-ml"),

  // Semantic recipe search elements.
  recipeSearchForm: document.getElementById("recipe-search-form"),
  recipeSearchInput: document.getElementById("recipe-search-input"),
  recipeSearchError: document.getElementById("recipe-search-error"),
  recipeSearchStatus: document.getElementById("recipe-search-status"),
  recipeSearchResults: document.getElementById("recipe-search-results"),

  // Meal Plan tab elements.
  planDays: document.getElementById("plan-days"),
  planMeals: document.getElementById("plan-meals"),
  planBudget: document.getElementById("plan-budget"),
  planBudgetCur: document.getElementById("plan-budget-cur"),
  planBuild: document.getElementById("plan-build"),
  planWeek: document.getElementById("plan-week"),
  planLoading: document.getElementById("plan-loading"),
  planError: document.getElementById("plan-error"),
  planBody: document.getElementById("plan-body"),
  planMetrics: document.getElementById("plan-metrics"),
  planNotes: document.getElementById("plan-notes"),
  planEmpty: document.getElementById("plan-empty"),
  planBydaySection: document.getElementById("plan-byday-section"),
  planByday: document.getElementById("plan-byday"),
  planMealsList: document.getElementById("plan-meals-list"),
  planShoppingSection: document.getElementById("plan-shopping-section"),
  planShoppingCount: document.getElementById("plan-shopping-count"),
  planShoppingAddall: document.getElementById("plan-shopping-addall"),
  planShoppingAdded: document.getElementById("plan-shopping-added"),
  planShopping: document.getElementById("plan-shopping"),
  planAtriskSection: document.getElementById("plan-atrisk-section"),
  planAtrisk: document.getElementById("plan-atrisk"),
  planNutritionSection: document.getElementById("plan-nutrition-section"),
  planNutrition: document.getElementById("plan-nutrition"),
  planNutritionBasis: document.getElementById("plan-nutrition-basis"),

  // Nutrition tab elements.
  nutriRefresh: document.getElementById("nutri-refresh"),
  nutriLoading: document.getElementById("nutri-loading"),
  nutriError: document.getElementById("nutri-error"),
  nutriBody: document.getElementById("nutri-body"),
  nutriMetrics: document.getElementById("nutri-metrics"),
  nutriEmpty: document.getElementById("nutri-empty"),
  nutriTableSection: document.getElementById("nutri-table-section"),
  nutriTable: document.getElementById("nutri-table"),
  nutriCount: document.getElementById("nutri-count"),

  // Barcode scanner (inside the Nutrition tab).
  barcodeForm: document.getElementById("barcode-form"),
  barcodeInput: document.getElementById("barcode-input"),
  barcodeLookup: document.getElementById("barcode-lookup"),
  barcodeScan: document.getElementById("barcode-scan"),
  barcodeStop: document.getElementById("barcode-stop"),
  barcodeCamera: document.getElementById("barcode-camera"),
  barcodeVideo: document.getElementById("barcode-video"),
  barcodeError: document.getElementById("barcode-error"),
  barcodeResult: document.getElementById("barcode-result"),

  // Analytics tab elements.
  analyticsRefresh: document.getElementById("analytics-refresh"),
  analyticsLoading: document.getElementById("analytics-loading"),
  analyticsError: document.getElementById("analytics-error"),
  analyticsBody: document.getElementById("analytics-body"),
  analyticsHeadline: document.getElementById("analytics-headline"),
  analyticsMetrics: document.getElementById("analytics-metrics"),
  analyticsEmpty: document.getElementById("analytics-empty"),
  analyticsTrendSection: document.getElementById("analytics-trend-section"),
  analyticsTrend: document.getElementById("analytics-trend"),
  analyticsTopSection: document.getElementById("analytics-top-section"),
  analyticsTop: document.getElementById("analytics-top"),
  analyticsTopCount: document.getElementById("analytics-top-count"),
  wasteForm: document.getElementById("waste-form"),
  wasteName: document.getElementById("waste-name"),
  wasteCost: document.getElementById("waste-cost"),
  wasteUsed: document.getElementById("waste-used"),
  wasteWasted: document.getElementById("waste-wasted"),
  wasteError: document.getElementById("waste-error"),
  wasteNotice: document.getElementById("waste-notice"),

  // Chef (agent) tab elements.
  chefLog: document.getElementById("chef-log"),
  chefIntro: document.getElementById("chef-intro"),
  chefError: document.getElementById("chef-error"),
  chefForm: document.getElementById("chef-form"),
  chefInput: document.getElementById("chef-input"),
  chefSend: document.getElementById("chef-send"),
  chefMode: document.getElementById("chef-mode"),
  chefWaiting: document.getElementById("chef-waiting"),
  chefWaitingList: document.getElementById("chef-waiting-list"),

  // Chef's memory + shopping list (Chef tab side cards).
  memDiet: document.getElementById("mem-diet"),
  memAllergies: document.getElementById("mem-allergies"),
  memDislikes: document.getElementById("mem-dislikes"),
  memAllergyForm: document.getElementById("mem-allergy-form"),
  memDislikeForm: document.getElementById("mem-dislike-form"),
  memOther: document.getElementById("mem-other"),
  memLearned: document.getElementById("mem-learned"),
  memLearnedList: document.getElementById("mem-learned-list"),
  memLearnedReset: document.getElementById("mem-learned-reset"),
  memClear: document.getElementById("mem-clear"),
  memError: document.getElementById("mem-error"),
  shopForm: document.getElementById("shop-form"),
  shopInput: document.getElementById("shop-input"),
  shopMsg: document.getElementById("shop-msg"),
  shopList: document.getElementById("shop-list"),
  shopEmpty: document.getElementById("shop-empty"),
  shopCount: document.getElementById("shop-count"),
  shopClear: document.getElementById("shop-clear"),

  // Smart restock card (Cart tab): staples predicted low from usage history.
  restockCard: document.getElementById("restock-card"),
  restockCount: document.getElementById("restock-count"),
  restockAddall: document.getElementById("restock-addall"),
  restockHeadline: document.getElementById("restock-headline"),
  restockAdded: document.getElementById("restock-added"),
  restockList: document.getElementById("restock-list"),

  // Receipt import (Scan tab): paste receipt text → preview groceries → add to fridge.
  receiptForm: document.getElementById("receipt-form"),
  receiptText: document.getElementById("receipt-text"),
  receiptPreview: document.getElementById("receipt-preview"),
  receiptClear: document.getElementById("receipt-clear"),
  receiptError: document.getElementById("receipt-error"),
  receiptAdded: document.getElementById("receipt-added"),
  receiptResult: document.getElementById("receipt-result"),
  receiptCount: document.getElementById("receipt-count"),
  receiptSummary: document.getElementById("receipt-summary"),
  receiptList: document.getElementById("receipt-list"),
  receiptImport: document.getElementById("receipt-import"),
  receiptImportHint: document.getElementById("receipt-import-hint"),

  // Chef's proactive briefing (My Fridge tab).
  briefing: document.getElementById("briefing"),
  briefingWhen: document.getElementById("briefing-when"),
  briefingHeadline: document.getElementById("briefing-headline"),
  briefingLines: document.getElementById("briefing-lines"),
  briefingActions: document.getElementById("briefing-actions"),
  briefingDismiss: document.getElementById("briefing-dismiss"),
  briefingCheck: document.getElementById("briefing-check"),
  briefingError: document.getElementById("briefing-error"),

  dropzone: document.getElementById("dropzone"),
  fileInput: document.getElementById("file-input"),

  video: document.getElementById("video"),
  canvas: document.getElementById("canvas"),
  startCamera: document.getElementById("start-camera"),
  capture: document.getElementById("capture"),
  webcamHint: document.getElementById("webcam-hint"),

  previewSection: document.getElementById("preview-section"),
  leftoversSection: document.getElementById("leftovers-section"),
  leftoversList: document.getElementById("leftovers-list"),
  mealWeek: document.getElementById("meal-week"),
  expiryCal: document.getElementById("expiry-cal"),
  expiryDays: document.getElementById("expiry-days"),
  expiryOverdue: document.getElementById("expiry-overdue"),
  expiryLater: document.getElementById("expiry-later"),
  shopShare: document.getElementById("shop-share"),
  shopWhatsapp: document.getElementById("shop-whatsapp"),
  shopCopy: document.getElementById("shop-copy"),
  shopShareMsg: document.getElementById("shop-share-msg"),
  previewStrip: document.getElementById("preview-strip"),
  photoCount: document.getElementById("photo-count"),
  addPhoto: document.getElementById("add-photo"),
  deepCheck: document.getElementById("deep-check"),
  scanSteps: document.getElementById("scan-steps"),
  editScan: document.getElementById("edit-scan"),
  saveEdit: document.getElementById("save-edit"),
  cancelEdit: document.getElementById("cancel-edit"),
  editList: document.getElementById("edit-list"),
  editAdd: document.getElementById("edit-add"),
  editHint: document.getElementById("edit-hint"),
  scanMeta: document.getElementById("scan-meta"),
  chefAfterScan: document.getElementById("chef-after-scan"),
  analyze: document.getElementById("analyze"),
  clear: document.getElementById("clear"),

  loading: document.getElementById("loading"),
  error: document.getElementById("error"),

  resultsSection: document.getElementById("results-section"),
  cards: document.getElementById("cards"),
  itemCount: document.getElementById("item-count"),
  noItems: document.getElementById("no-items"),
  unidentifiedSection: document.getElementById("unidentified-section"),
  unidentifiedCards: document.getElementById("unidentified-cards"),
};

// --- Application state ------------------------------------------------------
// Exactly one image source is "pending" at a time. `source` selects how we send it.
const state = {
  photos: [], // up to MAX_PHOTOS: { file: Blob|null, dataUrl: string|null, url: string }
  objectUrl: null, // legacy single-preview URL (kept so releaseObjectUrl stays safe)
  stream: null, // active MediaStream (camera)
  lastScan: null, // the last scan result shown (for Edit list)
};

const FRESHNESS_LABELS = {
  fresh: "Fresh",
  ripe: "Ripe",
  use_soon: "Use soon",
  spoiled: "Spoiled",
  unknown: "Unknown",
};

// Stable display order for the Fridge view's freshness summary.
const FRESHNESS_ORDER = ["fresh", "ripe", "use_soon", "spoiled", "unknown"];

// Known categories shown first (in this order) when grouping the Fridge view; any
// other category the model returns is appended alphabetically after these.
const CATEGORY_ORDER = ["fruit", "vegetable", "dairy", "beverage", "packaged", "other"];

// My Fridge shows its grouped item list expanded by default (it's the glance view), but
// the "Show all items" toggle lets you collapse it down to just the summary + callout.
let fridgeItemsOpen = true;
let fridgeHasUnidentified = false;

// The Meal Plan tab solves on first open, then only when the user hits "Build plan".
let planLoadedOnce = false;
// The Nutrition tab loads its cached dashboard on first open; the "Refresh" button pulls
// live from Open Food Facts. The barcode scanner keeps its own camera stream + detect loop.
let nutritionLoadedOnce = false;
let nutritionBusy = false;
let barcodeStream = null;
let barcodeScanning = false;
let barcodeRaf = null;
// The Analytics tab loads the waste-log summary on first open; "Refresh", logging an item,
// or resolving a tracked item re-pulls it. `wasteBusy` guards the manual log buttons.
let analyticsLoadedOnce = false;
let wasteBusy = false;
// The Chef holds a short running transcript so follow-up questions have context.
const chefHistory = [];
let chefBusy = false;
// The Chef tab's memory + shopping cards load on first open, then follow live updates.
let chefLoadedOnce = false;
// The live Socket.IO connection (null when real-time is unavailable). The Chef streams its
// working steps to this tab over it while an answer is being prepared.
let liveSocket = null;
// The Chef run currently streaming steps into its "thinking" bubble.
let activeChefRun = null;

// Which destinations the user has opened at least once. A real-time "state_changed"
// push only re-fetches a view if it has actually been loaded, so a background update
// never eagerly populates a view the user has never visited (the lazy-load model).
const destsSeen = new Set(["fridge"]);

// The current sub-view within Plan (meal plan | nutrition) and Insights (analytics |
// history), and the current Scan source (upload | webcam). These persist across
// destination switches so returning to Plan/Insights/Scan restores the last sub-view.
const activeSub = { plan: "plan", insights: "analytics" };
let scanMode = "upload";
// Handle for the frost-particle animation loop (so we can pause it when the tab hides).
let frostRaf = null;


// --- UI helpers -------------------------------------------------------------
function setLoading(isLoading) {
  els.loading.hidden = !isLoading;
  els.analyze.disabled = isLoading;
  if (els.addPhoto) els.addPhoto.disabled = isLoading;
}

function showError(message) {
  els.error.textContent = message;
  els.error.hidden = false;
}

function hideError() {
  els.error.hidden = true;
  els.error.textContent = "";
}

function clearResults() {
  els.resultsSection.hidden = true;
  if (typeof exitEditMode === "function") exitEditMode();
  if (els.scanMeta) els.scanMeta.hidden = true;
  if (els.chefAfterScan) els.chefAfterScan.hidden = true;
  els.cards.innerHTML = "";
  els.unidentifiedCards.innerHTML = "";
  els.unidentifiedSection.hidden = true;
}

function releaseObjectUrl() {
  if (state.objectUrl) {
    URL.revokeObjectURL(state.objectUrl);
    state.objectUrl = null;
  }
}

// Release any camera if the user navigates away.
window.addEventListener("pagehide", () => {
  stopCamera();
  stopBarcodeScan();
});
