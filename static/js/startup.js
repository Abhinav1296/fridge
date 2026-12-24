/* Frost frontend — Startup sequence (loaded last).
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

// --- Startup ----------------------------------------------------------------
// Restore the saved theme, start the ambient frost, and prime the shopping list so the
// Cart badges are live from the first paint. Fridge is the home view: it loads the current
// inventory (and Chef's briefing). Then subscribe to live updates.
initTheme();
initFrost();
initCookMode();
loadShopping();
activateDest("fridge");
initRealtime();
