/* Frost frontend — Scan: upload/webcam (up to 4 photos), analyze with live progress steps,
 * render results, edit the list (renames are learned), and run Chef's check afterwards.
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

const MAX_PHOTOS = 4;

// --- Upload: drag & drop + file picker --------------------------------------
els.dropzone.addEventListener("click", () => els.fileInput.click());
els.dropzone.addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === " ") {
    e.preventDefault();
    els.fileInput.click();
  }
});

els.fileInput.addEventListener("change", () => {
  if (els.fileInput.files && els.fileInput.files.length) {
    handleFiles(Array.from(els.fileInput.files));
  }
  els.fileInput.value = ""; // allow re-picking the same file
});

["dragenter", "dragover"].forEach((evt) =>
  els.dropzone.addEventListener(evt, (e) => {
    e.preventDefault();
    els.dropzone.classList.add("dragover");
  })
);
["dragleave", "drop"].forEach((evt) =>
  els.dropzone.addEventListener(evt, (e) => {
    e.preventDefault();
    els.dropzone.classList.remove("dragover");
  })
);
els.dropzone.addEventListener("drop", (e) => {
  const files = e.dataTransfer && e.dataTransfer.files ? Array.from(e.dataTransfer.files) : [];
  if (files.length) handleFiles(files);
});

els.addPhoto.addEventListener("click", () => {
  if (scanMode === "webcam") {
    captureFrame();
  } else {
    els.fileInput.click();
  }
});

// Backwards-compatible single-file entry point (used by older callers).
function handleFile(file) {
  handleFiles([file]);
}

function handleFiles(files) {
  const images = files.filter((f) => f && f.type && f.type.startsWith("image/"));
  if (!images.length) {
    showError("That file isn't an image. Please choose a JPEG or PNG.");
    return;
  }
  clearResults();
  hideError();
  const room = MAX_PHOTOS - state.photos.length;
  if (room <= 0) {
    showError(`You can scan up to ${MAX_PHOTOS} photos at once. Remove one to add another.`);
    return;
  }
  for (const file of images.slice(0, room)) {
    state.photos.push({ file, dataUrl: null, url: URL.createObjectURL(file) });
  }
  if (images.length > room) {
    showError(`Only the first ${MAX_PHOTOS} photos are used.`);
  }
  renderPreview();
}

function renderPreview() {
  els.previewStrip.innerHTML = "";
  state.photos.forEach((photo, index) => {
    const tile = document.createElement("figure");
    tile.className = "preview-tile";
    const img = document.createElement("img");
    img.className = "preview-img";
    img.src = photo.url;
    img.alt = `Photo ${index + 1} of ${state.photos.length}`;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "preview-remove";
    remove.setAttribute("aria-label", `Remove photo ${index + 1}`);
    remove.textContent = "×";
    remove.addEventListener("click", () => removePhoto(index));
    tile.append(img, remove);
    els.previewStrip.appendChild(tile);
  });
  const n = state.photos.length;
  els.previewSection.hidden = n === 0;
  els.photoCount.textContent = n > 1 ? `${n} photos` : "";
  els.analyze.textContent = n > 1 ? `Analyze ${n} photos` : "Analyze image";
  els.addPhoto.hidden = n >= MAX_PHOTOS;
  els.addPhoto.textContent = scanMode === "webcam" ? "+ Capture another" : "+ Add another photo";
}

function removePhoto(index) {
  const [photo] = state.photos.splice(index, 1);
  if (photo && photo.file) URL.revokeObjectURL(photo.url);
  clearResults();
  renderPreview();
}

function releasePhotos() {
  for (const photo of state.photos) {
    if (photo.file) URL.revokeObjectURL(photo.url);
  }
  state.photos = [];
}

// --- Webcam -----------------------------------------------------------------
els.startCamera.addEventListener("click", startCamera);
els.capture.addEventListener("click", captureFrame);

async function startCamera() {
  hideError();
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    showError("This browser doesn't support webcam capture. Try the Upload tab instead.");
    return;
  }
  try {
    state.stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: "environment" },
      audio: false,
    });
    els.video.srcObject = state.stream;
    els.capture.disabled = false;
    els.startCamera.textContent = "Restart camera";
    els.webcamHint.textContent = "Point the camera at your fridge, then press Capture. You can capture up to 4 angles.";
  } catch (err) {
    if (err && (err.name === "NotAllowedError" || err.name === "SecurityError")) {
      showError("Camera permission was denied. Allow camera access, or use the Upload tab.");
    } else if (err && err.name === "NotFoundError") {
      showError("No camera was found on this device. Use the Upload tab instead.");
    } else {
      showError("Couldn't start the camera. Use the Upload tab instead.");
    }
  }
}

function captureFrame() {
  if (!state.stream) {
    showError("Start the camera first, then press Capture.");
    return;
  }
  if (state.photos.length >= MAX_PHOTOS) {
    showError(`You can scan up to ${MAX_PHOTOS} photos at once. Remove one to add another.`);
    return;
  }
  const w = els.video.videoWidth;
  const h = els.video.videoHeight;
  if (!w || !h) {
    showError("The camera isn't ready yet. Give it a moment and try again.");
    return;
  }
  const ctx = els.canvas.getContext("2d");
  // Downscale big camera frames so the upload stays well under the host's size limit.
  const scale = Math.min(1, MAX_IMAGE_SIDE / Math.max(w, h));
  els.canvas.width = Math.round(w * scale);
  els.canvas.height = Math.round(h * scale);
  ctx.drawImage(els.video, 0, 0, els.canvas.width, els.canvas.height);

  clearResults();
  hideError();
  const dataUrl = els.canvas.toDataURL("image/jpeg", JPEG_QUALITY);
  state.photos.push({ file: null, dataUrl, url: dataUrl });
  renderPreview();
}

function stopCamera() {
  if (state.stream) {
    state.stream.getTracks().forEach((track) => track.stop());
    state.stream = null;
    els.video.srcObject = null;
    els.capture.disabled = true;
    els.startCamera.textContent = "Start camera";
  }
}

// --- Analyze / clear --------------------------------------------------------
els.analyze.addEventListener("click", analyze);
els.clear.addEventListener("click", clearAll);

// Live progress: the steps advance on a gentle timer while the request runs (the server
// does them in one go), and all tick off when the answer arrives.
let stepTimer = null;

function startSteps(photoCount) {
  const steps = Array.from(els.scanSteps.querySelectorAll("li"));
  const first = steps[0];
  if (first) first.textContent = photoCount > 1 ? `Preparing your ${photoCount} photos` : "Preparing your photo";
  const second = steps[1];
  if (second) {
    second.textContent = photoCount > 1
      ? `Sending ${photoCount} photos to the vision model (in parallel)`
      : "Sending it to the vision model";
  }
  steps.forEach((li) => li.classList.remove("done", "active"));
  let i = 0;
  const advance = () => {
    if (i > 0 && steps[i - 1]) {
      steps[i - 1].classList.remove("active");
      steps[i - 1].classList.add("done");
    }
    if (steps[i]) steps[i].classList.add("active");
    i += 1;
  };
  advance();
  const delays = [700, 1800, 6000, 4000];
  let k = 0;
  const schedule = () => {
    if (k >= delays.length || i >= steps.length) return;
    stepTimer = setTimeout(() => {
      advance();
      k += 1;
      schedule();
    }, delays[k]);
  };
  schedule();
}

function stopSteps(success) {
  clearTimeout(stepTimer);
  stepTimer = null;
  if (!success) return;
  els.scanSteps.querySelectorAll("li").forEach((li) => {
    li.classList.remove("active");
    li.classList.add("done");
  });
}

async function analyze() {
  if (!state.photos.length) {
    showError("Choose or capture an image first.");
    return;
  }

  hideError();
  clearResults();
  setLoading(true);
  startSteps(state.photos.length);
  let ok = false;

  try {
    const response = await sendForAnalysis();
    let payload;
    try {
      payload = await response.json();
    } catch (_e) {
      payload = null;
    }

    if (!response.ok) {
      const message =
        (payload && payload.error) ||
        `The server returned an error (HTTP ${response.status}).`;
      showError(message);
      return;
    }

    ok = true;
    renderResults(payload || { items: [], unidentified: [] });
    runChefAfterScan();
  } catch (_err) {
    showError("Couldn't reach the server. Check that the app is running and try again.");
  } finally {
    stopSteps(ok);
    setLoading(false);
  }
}

// Phone photos are often 4-10 MB, but the hosting platform (Vercel) rejects request
// bodies over ~4.5 MB before the app ever sees them. The scan model doesn't need more
// than ~1600 px, so big photos are shrunk in the browser before upload. With several
// photos the budget is shared, so each one is shrunk harder.
const MAX_IMAGE_SIDE = 1600;
const JPEG_QUALITY = 0.85;
const SHRINK_ABOVE_BYTES = 1.5 * 1024 * 1024;

function loadImage(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(url);
      resolve(img);
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      reject(new Error("unreadable image"));
    };
    img.src = url;
  });
}

async function shrinkImage(file, maxSide = MAX_IMAGE_SIDE, shrinkAbove = SHRINK_ABOVE_BYTES) {
  let img;
  try {
    img = await loadImage(file);
  } catch (_e) {
    return file; // let the server give its usual message
  }
  const longest = Math.max(img.naturalWidth, img.naturalHeight);
  if (file.size <= shrinkAbove && longest <= maxSide) {
    return file; // already small: send as-is
  }
  const scale = Math.min(1, maxSide / longest);
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(img.naturalWidth * scale);
  canvas.height = Math.round(img.naturalHeight * scale);
  canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", JPEG_QUALITY));
  return blob && blob.size < file.size ? blob : file;
}

function dataUrlToBlob(dataUrl) {
  const [head, b64] = dataUrl.split(",");
  const mime = (head.match(/data:([^;]+)/) || [])[1] || "image/jpeg";
  const bytes = atob(b64);
  const arr = new Uint8Array(bytes.length);
  for (let i = 0; i < bytes.length; i += 1) arr[i] = bytes.charCodeAt(i);
  return new Blob([arr], { type: mime });
}

async function sendForAnalysis() {
  const many = state.photos.length > 1;
  // Keep the whole request under the host's body limit: smaller per-photo budget for batches.
  const maxSide = many ? 1280 : MAX_IMAGE_SIDE;
  const shrinkAbove = many ? 700 * 1024 : SHRINK_ABOVE_BYTES;
  const form = new FormData();
  let n = 0;
  for (const photo of state.photos) {
    const blob = photo.file ? await shrinkImage(photo.file, maxSide, shrinkAbove) : dataUrlToBlob(photo.dataUrl);
    n += 1;
    form.append("image", blob, `photo-${n}.jpg`);
  }
  if (els.deepCheck.checked) form.append("deep", "1");
  return fetch("/analyze", { method: "POST", body: form });
}

function clearAll() {
  clearResults();
  hideError();
  releaseObjectUrl();
  releasePhotos();
  els.previewStrip.innerHTML = "";
  els.previewSection.hidden = true;
  els.fileInput.value = "";
  state.lastScan = null;
}

// --- Rendering --------------------------------------------------------------
function renderResults(data) {
  const items = Array.isArray(data.items) ? data.items : [];
  const unidentified = Array.isArray(data.unidentified) ? data.unidentified : [];
  state.lastScan = { items: items.map((i) => ({ ...i })), unidentified };

  els.cards.innerHTML = "";
  els.unidentifiedCards.innerHTML = "";

  els.itemCount.textContent = `${items.length} ${items.length === 1 ? "item" : "items"}`;
  els.noItems.hidden = items.length !== 0;

  for (const item of items) {
    els.cards.appendChild(buildItemCard(item));
  }

  if (unidentified.length > 0) {
    for (const entry of unidentified) {
      els.unidentifiedCards.appendChild(buildUnidentifiedCard(entry));
    }
    els.unidentifiedSection.hidden = false;
  } else {
    els.unidentifiedSection.hidden = true;
  }

  // What happened, in one line: merged photos, deep check, auto-fixes, partial failures.
  const notes = [];
  if (data.photos > 1) notes.push(`Merged ${data.photos} photos`);
  if (data.deep) notes.push("deep freshness check on");
  if (data.auto_corrected) {
    notes.push(`${data.auto_corrected} name${data.auto_corrected === 1 ? "" : "s"} fixed from your earlier edits`);
  }
  if (Array.isArray(data.warnings)) notes.push(...data.warnings);
  els.scanMeta.textContent = notes.join(" · ");
  els.scanMeta.hidden = notes.length === 0;
  renderScanChecks(data);

  els.editScan.hidden = false;
  els.resultsSection.hidden = false;
}

// Chef's checks on this scan: the second look at unsure items, and anything that
// contradicts what was cooked or thrown out since the last scan (with a fix to confirm).
function renderScanChecks(data) {
  let box = document.getElementById("scan-checks");
  if (!box) {
    box = document.createElement("div");
    box.id = "scan-checks";
    box.className = "scan-checks";
    els.scanMeta.insertAdjacentElement("afterend", box);
  }
  box.innerHTML = "";
  const look = data.second_look;
  const mismatches = Array.isArray(data.mismatches) ? data.mismatches : [];
  if (look) {
    const section = document.createElement("div");
    section.className = "scan-check";
    const head = document.createElement("p");
    head.className = "scan-check-head";
    const reasons = Array.isArray(look.reasons) ? look.reasons.join("; ") : "";
    head.textContent = look.checked
      ? `🔍 Chef double-checked this scan with a second look (${reasons}).`
      : `🔍 Chef wanted a second look (${reasons}) but skipped it: ${look.skipped || "not available"}.`;
    section.appendChild(head);
    const lines = Array.isArray(look.lines) ? look.lines : [];
    if (lines.length) {
      const list = document.createElement("ul");
      list.className = "scan-check-list small";
      for (const text of lines) {
        const li = document.createElement("li");
        li.textContent = text;
        list.appendChild(li);
      }
      section.appendChild(list);
    }
    box.appendChild(section);
  }
  if (mismatches.length) {
    const section = document.createElement("div");
    section.className = "scan-check scan-check-warn";
    const head = document.createElement("p");
    head.className = "scan-check-head";
    head.textContent = "⚠️ This scan doesn't match what you logged:";
    section.appendChild(head);
    const list = document.createElement("div");
    list.className = "action-list";
    for (const m of mismatches) {
      const p = document.createElement("p");
      p.className = "small";
      p.textContent = m.text || m.name;
      section.appendChild(p);
      if (m.action && typeof renderActionCard === "function") {
        if (typeof inlineActionIds !== "undefined") inlineActionIds.add(m.action.id);
        list.appendChild(renderActionCard(m.action));
      }
    }
    section.appendChild(list);
    box.appendChild(section);
  }
  box.hidden = !look && !mismatches.length;
}

function buildItemCard(item) {
  const freshness = FRESHNESS_LABELS[item.freshness] ? item.freshness : "unknown";
  const confidence = item.freshness_confidence || "low";

  const card = document.createElement("div");
  card.className = "card";

  const head = document.createElement("div");
  head.className = "card-head";
  const name = document.createElement("h3");
  name.className = "card-name";
  name.textContent = item.name || "Unknown item";
  const count = document.createElement("span");
  count.className = "card-count";
  count.textContent = `×${Number.isFinite(item.count) ? item.count : 1}`;
  head.append(name, count);

  const meta = document.createElement("div");
  meta.className = "card-meta";

  const badge = document.createElement("span");
  badge.className = `badge badge-${freshness}${confidence === "low" ? " conf-low" : ""}`;
  badge.textContent = FRESHNESS_LABELS[freshness];
  meta.appendChild(badge);

  if (item.category) {
    const cat = document.createElement("span");
    cat.className = "chip";
    cat.textContent = item.category;
    meta.appendChild(cat);
  }

  const conf = document.createElement("span");
  conf.className = "chip";
  conf.textContent = `${confidence} confidence`;
  meta.appendChild(conf);

  if (Number(item.seen_in) > 1) {
    const seen = document.createElement("span");
    seen.className = "chip";
    seen.textContent = `seen in ${item.seen_in} photos`;
    meta.appendChild(seen);
  }

  card.append(head, meta);

  if (item.corrected_from) {
    const fixed = document.createElement("p");
    fixed.className = "card-notes";
    fixed.textContent = `Model said "${item.corrected_from}", fixed from your earlier edit.`;
    card.appendChild(fixed);
  }

  if (item.notes && String(item.notes).trim()) {
    const notes = document.createElement("p");
    notes.className = "card-notes";
    notes.textContent = item.notes;
    card.appendChild(notes);
  }

  return card;
}

function buildUnidentifiedCard(entry) {
  const card = document.createElement("div");
  card.className = "card";

  const name = document.createElement("h3");
  name.className = "card-name";
  name.textContent = entry.description || "Unidentified object";
  card.appendChild(name);

  if (entry.reason && String(entry.reason).trim()) {
    const reason = document.createElement("p");
    reason.className = "card-notes";
    reason.textContent = entry.reason;
    card.appendChild(reason);
  }
  return card;
}

// --- Edit the scanned list (renames are learned server-side) ------------------
els.editScan.addEventListener("click", enterEditMode);
els.cancelEdit.addEventListener("click", exitEditMode);
els.saveEdit.addEventListener("click", saveEdits);
els.editAdd.addEventListener("click", () => els.editList.appendChild(buildEditRow({ name: "", count: 1, freshness: "fresh" }, true)));

function enterEditMode() {
  if (!state.lastScan) return;
  els.editList.innerHTML = "";
  for (const item of state.lastScan.items) els.editList.appendChild(buildEditRow(item, false));
  els.cards.hidden = true;
  els.editList.hidden = false;
  els.editAdd.hidden = false;
  els.editHint.hidden = false;
  els.editScan.hidden = true;
  els.saveEdit.hidden = false;
  els.cancelEdit.hidden = false;
  const first = els.editList.querySelector("input");
  if (first) first.focus();
}

function exitEditMode() {
  if (!els.editList) return;
  els.editList.hidden = true;
  els.editList.innerHTML = "";
  els.editAdd.hidden = true;
  els.editHint.hidden = true;
  els.cards.hidden = false;
  els.saveEdit.hidden = true;
  els.cancelEdit.hidden = true;
  els.editScan.hidden = !state.lastScan;
}

function buildEditRow(item, isNew) {
  const row = document.createElement("div");
  row.className = "edit-row";
  row.dataset.original = isNew ? "" : (item.corrected_from || item.name || "");
  row.dataset.category = item.category || "other";

  const name = document.createElement("input");
  name.type = "text";
  name.className = "edit-name";
  name.value = item.name || "";
  name.maxLength = 60;
  name.placeholder = "Item name";
  name.setAttribute("aria-label", "Item name");

  const count = document.createElement("input");
  count.type = "number";
  count.className = "edit-count";
  count.min = "1";
  count.max = "99";
  count.value = String(Number.isFinite(item.count) ? item.count : 1);
  count.setAttribute("aria-label", "Count");

  const fresh = document.createElement("select");
  fresh.className = "edit-fresh";
  fresh.setAttribute("aria-label", "Freshness");
  for (const [value, label] of Object.entries(FRESHNESS_LABELS)) {
    const opt = document.createElement("option");
    opt.value = value;
    opt.textContent = label;
    if (value === (item.freshness || "unknown")) opt.selected = true;
    fresh.appendChild(opt);
  }

  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "btn btn-ghost btn-sm edit-remove";
  remove.textContent = "Remove";
  remove.setAttribute("aria-label", `Remove ${item.name || "item"}`);
  remove.addEventListener("click", () => row.remove());

  row.dataset.startName = name.value;
  row.dataset.startCount = count.value;
  row.dataset.startFresh = fresh.value;
  row.append(name, count, fresh, remove);
  return row;
}

async function saveEdits() {
  const rows = Array.from(els.editList.querySelectorAll(".edit-row"));
  const items = rows
    .map((row) => {
      const name = row.querySelector(".edit-name").value.trim();
      const count = Number(row.querySelector(".edit-count").value) || 1;
      const freshness = row.querySelector(".edit-fresh").value;
      const edited = name !== row.dataset.startName
        || String(count) !== row.dataset.startCount
        || freshness !== row.dataset.startFresh;
      const before = (state.lastScan.items || []).find((i) => i.name === row.dataset.startName) || {};
      return {
        name, count, freshness, edited,
        category: row.dataset.category,
        // Only a real rename teaches a correction.
        original_name: name !== row.dataset.startName ? (row.dataset.original || null) : null,
        freshness_confidence: before.freshness_confidence,
        notes: before.notes,
      };
    })
    .filter((i) => i.name);
  els.saveEdit.disabled = true;
  hideError();
  try {
    const response = await fetch("/api/scan/edit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items, unidentified: state.lastScan.unidentified || [] }),
    });
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      showError((payload && payload.error) || "Couldn't save your changes.");
      return;
    }
    exitEditMode();
    renderResults({ items: payload.items, unidentified: state.lastScan.unidentified });
    const learned = payload.learned || 0;
    els.scanMeta.textContent = learned
      ? `Saved. Learned ${learned} name fix${learned === 1 ? "" : "es"} for future scans.`
      : "Saved. Your fridge is updated.";
    els.scanMeta.hidden = false;
    runChefAfterScan();
  } catch (_err) {
    showError("Couldn't reach the server to save your changes.");
  } finally {
    els.saveEdit.disabled = false;
  }
}

// --- Chef's check, automatically after every scan ----------------------------------
async function runChefAfterScan() {
  const box = els.chefAfterScan;
  box.hidden = false;
  box.className = "chef-after-scan";
  box.textContent = "Chef is checking what needs using first…";
  try {
    const response = await fetch("/api/agent/briefing", { method: "POST" });
    const payload = await response.json().catch(() => null);
    const briefing = payload && payload.briefing;
    if (!response.ok || !briefing) {
      box.textContent = response.ok
        ? "Chef checked: nothing urgent right now."
        : "Chef couldn't check right now. Try Check now on My Fridge.";
      return;
    }
    if (typeof renderBriefing === "function") renderBriefing(briefing);
    box.textContent = "";
    const strong = document.createElement("strong");
    strong.textContent = "Chef: ";
    const text = document.createElement("span");
    text.textContent = briefing.headline || "Checked your fridge.";
    const go = document.createElement("button");
    go.type = "button";
    go.className = "btn btn-ghost btn-sm";
    go.textContent = "See on My Fridge →";
    go.addEventListener("click", () => {
      if (typeof activateDest === "function") activateDest("fridge");
    });
    box.append(strong, text, " ", go);
    box.classList.add("ready");
  } catch (_err) {
    box.textContent = "Chef couldn't check right now. Try Check now on My Fridge.";
  }
}
