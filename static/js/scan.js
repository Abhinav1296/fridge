/* Frost frontend — Scan: upload, webcam, analyze and rendering scan results.
 * Plain classic script: shares globals with the other files in static/js/, which
 * templates/index.html loads in a fixed order (see the <script> tags there). */

"use strict";

// --- Upload: drag & drop + file picker --------------------------------------
els.dropzone.addEventListener("click", () => els.fileInput.click());
els.dropzone.addEventListener("keydown", (e) => {
  if (e.key === "Enter" || e.key === " ") {
    e.preventDefault();
    els.fileInput.click();
  }
});

els.fileInput.addEventListener("change", () => {
  if (els.fileInput.files && els.fileInput.files[0]) {
    handleFile(els.fileInput.files[0]);
  }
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
  const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
  if (file) {
    handleFile(file);
  }
});

function handleFile(file) {
  if (!file.type.startsWith("image/")) {
    showError("That file isn't an image. Please choose a JPEG or PNG.");
    return;
  }
  clearResults();
  hideError();

  // Reset any previous source.
  releaseObjectUrl();
  state.source = "file";
  state.file = file;
  state.dataUrl = null;
  state.objectUrl = URL.createObjectURL(file);

  els.preview.src = state.objectUrl;
  els.previewSection.hidden = false;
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
    els.webcamHint.textContent = "Point the camera at your fridge/box contents, then press Capture.";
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
  const w = els.video.videoWidth;
  const h = els.video.videoHeight;
  if (!w || !h) {
    showError("The camera isn't ready yet. Give it a moment and try again.");
    return;
  }
  els.canvas.width = w;
  els.canvas.height = h;
  const ctx = els.canvas.getContext("2d");
  // Downscale big camera frames so the upload stays well under the host's size limit.
  const scale = Math.min(1, MAX_IMAGE_SIDE / Math.max(w, h));
  els.canvas.width = Math.round(w * scale);
  els.canvas.height = Math.round(h * scale);
  ctx.drawImage(els.video, 0, 0, els.canvas.width, els.canvas.height);

  clearResults();
  hideError();

  releaseObjectUrl();
  state.source = "camera";
  state.dataUrl = els.canvas.toDataURL("image/jpeg", JPEG_QUALITY);
  state.file = null;

  els.preview.src = state.dataUrl;
  els.previewSection.hidden = false;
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

async function analyze() {
  if (!state.source) {
    showError("Choose or capture an image first.");
    return;
  }

  hideError();
  clearResults();
  setLoading(true);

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

    renderResults(payload || { items: [], unidentified: [] });
  } catch (_err) {
    showError("Couldn't reach the server. Check that the app is running and try again.");
  } finally {
    setLoading(false);
  }
}

// Phone photos are often 4-10 MB, but the hosting platform (Vercel) rejects request
// bodies over ~4.5 MB before the app ever sees them. The scan model doesn't need more
// than ~1600 px, so big photos are shrunk in the browser before upload.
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

async function shrinkImage(file) {
  let img;
  try {
    img = await loadImage(file);
  } catch (_e) {
    return file; // let the server give its usual message
  }
  const longest = Math.max(img.naturalWidth, img.naturalHeight);
  if (file.size <= SHRINK_ABOVE_BYTES && longest <= MAX_IMAGE_SIDE) {
    return file; // already small: send as-is
  }
  const scale = Math.min(1, MAX_IMAGE_SIDE / longest);
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(img.naturalWidth * scale);
  canvas.height = Math.round(img.naturalHeight * scale);
  canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", JPEG_QUALITY));
  return blob && blob.size < file.size ? blob : file;
}

async function sendForAnalysis() {
  if (state.source === "file") {
    const image = await shrinkImage(state.file);
    const form = new FormData();
    form.append("image", image, "photo.jpg");
    return fetch("/analyze", { method: "POST", body: form });
  }
  // camera path
  return fetch("/analyze", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ image_base64: state.dataUrl }),
  });
}

function clearAll() {
  clearResults();
  hideError();
  releaseObjectUrl();
  state.source = null;
  state.file = null;
  state.dataUrl = null;
  els.preview.removeAttribute("src");
  els.previewSection.hidden = true;
  els.fileInput.value = "";
}

// --- Rendering --------------------------------------------------------------
function renderResults(data) {
  const items = Array.isArray(data.items) ? data.items : [];
  const unidentified = Array.isArray(data.unidentified) ? data.unidentified : [];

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

  els.resultsSection.hidden = false;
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

  card.append(head, meta);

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
