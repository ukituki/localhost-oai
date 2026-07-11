const $ = (sel) => document.querySelector(sel);

const statusPill = $("#status-pill");
const lastScan = $("#last-scan");
const frameMeta = $("#frame-meta");
const sceneDetails = $("#scene-details");
const drinkCount = $("#drink-count");
const drinkCountLarge = $("#drink-count-large");
const countSummary = $("#count-summary");
const confidenceBadge = $("#confidence-badge");
const tagsEl = $("#tags");
const tagCount = $("#tag-count");
const toast = $("#toast");
const configForm = $("#config-form");
const targetInput = $("#target-input");
const intervalInput = $("#interval-input");
const detectingToggle = $("#detecting-toggle");
const streamImg = $("#stream");
const scanImage = $("#scan-image");
const scanPlaceholder = $("#scan-placeholder");
const videoOverlay = $("#video-overlay");
const reorderModal = $("#reorder-modal");
const reorderMessage = $("#reorder-message");

const LOW_STOCK_THRESHOLD = 2;
let previousDrinkCount = null;
let reorderDismissedWhileLow = false;

function showToast(message) {
  toast.textContent = message;
  toast.classList.remove("hidden");
  setTimeout(() => toast.classList.add("hidden"), 2800);
}

function formatTime(iso) {
  if (!iso) return "—";
  return new Date(iso).toLocaleTimeString();
}

function renderDrinkCount(count) {
  const display = count === null || count === undefined ? "—" : String(count);
  drinkCount.textContent = display;
  drinkCountLarge.textContent = display;

  drinkCount.classList.remove("count-zero", "count-low", "count-ok");
  drinkCountLarge.classList.remove("count-zero", "count-low", "count-ok");

  if (count === null || count === undefined) return;

  if (count === 0) {
    drinkCount.classList.add("count-zero");
    drinkCountLarge.classList.add("count-zero");
  } else if (count <= 2) {
    drinkCount.classList.add("count-low");
    drinkCountLarge.classList.add("count-low");
  } else {
    drinkCount.classList.add("count-ok");
    drinkCountLarge.classList.add("count-ok");
  }
}

function renderCountSummary(count, details) {
  if (count === null || count === undefined) {
    countSummary.textContent = "Point the camera at your drinks";
    return;
  }
  if (details) {
    countSummary.textContent = details;
    return;
  }
  if (count === 0) countSummary.textContent = "No drinks in view";
  else if (count === 1) countSummary.textContent = "1 drink in view";
  else countSummary.textContent = `${count} drinks in view`;
}

function setStatusPill(status, count) {
  if (count === 0) {
    statusPill.textContent = "Empty";
    statusPill.className = "pill pill-clear";
    return;
  }
  if (typeof count === "number" && count > 0) {
    statusPill.textContent = "Watching";
    statusPill.className = "pill pill-live";
    return;
  }

  statusPill.textContent = status || "Live";
  statusPill.className = "pill";
  if (status === "DETECTED") statusPill.classList.add("pill-detected");
  else if (status === "clear" || status === "Live") statusPill.classList.add("pill-live");
  else if (status === "Error") statusPill.classList.add("pill-error");
  else statusPill.classList.add("pill-clear");
}

function renderTags(objects) {
  tagCount.textContent = objects.length;
  if (!objects.length) {
    tagsEl.innerHTML = '<p class="empty">No drinks identified yet</p>';
    return;
  }

  tagsEl.innerHTML = objects
    .map((obj) => {
      const label = obj.label || "unknown";
      const conf = obj.confidence ? `<small>${obj.confidence}</small>` : "";
      return `<span class="tag tag-drink">${label}${conf}</span>`;
    })
    .join("");
}

function captureUrl(imagePath) {
  if (!imagePath) return null;
  const name = imagePath.split("/").pop();
  return `/captures/${name}?t=${Date.now()}`;
}

function renderScanImage(imagePath) {
  const url = captureUrl(imagePath);
  if (!url) {
    scanImage.classList.add("hidden");
    scanPlaceholder.classList.remove("hidden");
    return;
  }
  scanImage.src = url;
  scanImage.classList.remove("hidden");
  scanPlaceholder.classList.add("hidden");
}

function isLowStock(count) {
  return typeof count === "number" && count <= LOW_STOCK_THRESHOLD;
}

function showReorderModal(count) {
  let message;
  if (count === 0) {
    message = "You're out of drinks. Restock now!";
  } else if (count === 1) {
    message = 'You only have <strong>1</strong> drink left. Time to restock!';
  } else {
    message = `You only have <strong>${count}</strong> drinks left. Time to restock!`;
  }
  reorderMessage.innerHTML =
    `${message}<span class="modal-browser-note">Opening juice store in your browser…</span>`;
  reorderModal.classList.remove("hidden");
}

function hideReorderModal() {
  reorderModal.classList.add("hidden");
}

function maybeShowReorderPopup(count) {
  if (!isLowStock(count)) {
    reorderDismissedWhileLow = false;
    return;
  }

  const crossedThreshold =
    previousDrinkCount === null || previousDrinkCount > LOW_STOCK_THRESHOLD;
  const droppedFurther =
    previousDrinkCount !== null &&
    isLowStock(previousDrinkCount) &&
    count < previousDrinkCount;

  if ((crossedThreshold || droppedFurther) && !reorderDismissedWhileLow) {
    showReorderModal(count);
  }
}

document.querySelectorAll("[data-dismiss='reorder']").forEach((el) => {
  el.addEventListener("click", () => {
    hideReorderModal();
    reorderDismissedWhileLow = true;
  });
});

function applyStatus(data) {
  const count = typeof data.drink_count === "number" ? data.drink_count : null;

  setStatusPill(data.status, count);
  frameMeta.textContent = `${data.video_size || "—"} · ${data.model || ""}`;
  sceneDetails.textContent = data.details || "Point the camera at your drinks";
  lastScan.textContent = data.last_scan ? `Last scan ${formatTime(data.last_scan)}` : "—";

  renderScanImage(data.last_scan_image);
  renderDrinkCount(count);
  renderCountSummary(count, data.details);
  renderTags(data.objects || []);

  if (data.confidence) {
    confidenceBadge.textContent = data.confidence;
    confidenceBadge.className = "badge";
  } else {
    confidenceBadge.textContent = "—";
    confidenceBadge.className = "badge badge-muted";
  }

  if (count !== null && previousDrinkCount !== null && count !== previousDrinkCount) {
    if (count < previousDrinkCount) {
      showToast(`Drink taken — ${count} left`);
    } else {
      showToast(`Count updated — ${count} drinks`);
    }
  }

  maybeShowReorderPopup(count);

  if (count !== null) previousDrinkCount = count;
}

async function fetchStatus() {
  const res = await fetch("/api/status");
  if (!res.ok) throw new Error("Status fetch failed");
  return res.json();
}

async function loadInitial() {
  try {
    const status = await fetchStatus();
    applyStatus(status);
    targetInput.value = status.target || "drink";
    intervalInput.value = status.interval || 3;
    detectingToggle.checked = status.detecting !== false;
  } catch {
    videoOverlay.classList.remove("hidden");
    showToast("Could not connect to server");
  }
}

configForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = {
    target: targetInput.value.trim(),
    interval: Number(intervalInput.value),
    detecting: detectingToggle.checked,
  };

  const res = await fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

  if (!res.ok) {
    showToast("Failed to update config");
    return;
  }

  const status = await res.json();
  applyStatus(status);
  previousDrinkCount = null;
  reorderDismissedWhileLow = false;
  hideReorderModal();
  showToast(`Now counting "${status.target}"`);
});

streamImg.addEventListener("error", () => videoOverlay.classList.remove("hidden"));
streamImg.addEventListener("load", () => videoOverlay.classList.add("hidden"));

function connectSSE() {
  const source = new EventSource("/api/events/stream");

  source.onmessage = (event) => {
    const payload = JSON.parse(event.data);
    if (payload.type === "reorder") {
      const left = payload.data.drink_count;
      showToast(
        left != null ? `Opening juice store — ${left} drinks left` : "Opening juice store…",
      );
    }
    if (payload.type === "count_change") {
      const { drink_count: count, previous } = payload.data;
      if (count < previous) showToast(`Drink taken — ${count} left`);
      else showToast(`Count updated — ${count} drinks`);
    }
    if (payload.type === "scan" || payload.type === "status") {
      applyStatus(payload.data);
    }
  };

  source.onerror = () => {
    source.close();
    setTimeout(connectSSE, 3000);
  };
}

loadInitial();
connectSSE();
setInterval(async () => {
  try {
    const status = await fetchStatus();
    applyStatus(status);
  } catch {
    /* ignore transient errors */
  }
}, 4000);
