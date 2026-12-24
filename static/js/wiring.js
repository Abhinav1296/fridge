/* Frost frontend — Event wiring that needs functions from every other file (loaded last but one).
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeMoreSheet();
});

els.refreshFridge.addEventListener("click", loadFridge);
els.refreshHistory.addEventListener("click", loadHistory);
els.refreshSuggestions.addEventListener("click", loadSuggestions);
els.perishForm.addEventListener("submit", addPerishable);
els.recipeSearchForm.addEventListener("submit", searchRecipes);
els.fridgeScanCta.addEventListener("click", () => activateDest("scan"));
els.fridgeToggle.addEventListener("click", () => setFridgeItemsOpen(!fridgeItemsOpen));
els.planBuild.addEventListener("click", () => loadPlan());
if (els.planWeek) els.planWeek.addEventListener("click", () => loadPlan({ autopilot: true }));
if (els.planShoppingAddall)
  els.planShoppingAddall.addEventListener("click", addPlanShoppingToList);
els.chefForm.addEventListener("submit", askChef);
els.memDiet.addEventListener("change", () => saveMemory("diet", els.memDiet.value));
els.memAllergyForm.addEventListener("submit", addMemoryFromForm);
els.memDislikeForm.addEventListener("submit", addMemoryFromForm);
els.memClear.addEventListener("click", clearMemory);
if (els.memLearnedReset) els.memLearnedReset.addEventListener("click", resetLearned);
els.shopForm.addEventListener("submit", addShoppingItem);
els.shopClear.addEventListener("click", clearBoughtShopping);
if (els.restockAddall) els.restockAddall.addEventListener("click", addAllRestock);
if (els.receiptForm) {
  els.receiptForm.addEventListener("submit", previewReceipt);
  els.receiptClear.addEventListener("click", clearReceipt);
  els.receiptImport.addEventListener("click", importReceipt);
}
els.briefingCheck.addEventListener("click", checkBriefingNow);
els.briefingDismiss.addEventListener("click", dismissBriefing);
els.nutriRefresh.addEventListener("click", refreshNutrition);
els.barcodeForm.addEventListener("submit", lookupBarcode);
els.barcodeScan.addEventListener("click", startBarcodeScan);
els.barcodeStop.addEventListener("click", stopBarcodeScan);
els.analyticsRefresh.addEventListener("click", loadAnalytics);
els.wasteForm.addEventListener("submit", (e) => e.preventDefault());
els.wasteUsed.addEventListener("click", () => logWaste("used"));
els.wasteWasted.addEventListener("click", () => logWaste("wasted"));
// The camera scanner is only offered where the browser can decode barcodes natively.
if ("BarcodeDetector" in window) {
  els.barcodeScan.hidden = false;
}
