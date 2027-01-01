const STORE_LABELS = {
  "shufersal": "שופרסל דיל (יבנה 122)",
  "rami-levy": "רמי לוי (יבנה 040)",
  "victory": "ויקטורי (יבנה 056)",
};

const DEFAULT_SUPPLY = [
  { id: "tabasco", name: "רוטב טבסקו", category: "מזווה ויבשים", barcode: "11210000094", stock: 0, min_stock: 1 },
  { id: "nature-valley", name: "חטיף נייטשר וואלי", category: "מזווה ויבשים", barcode: "16000548404", stock: 1, min_stock: 3 },
  { id: "fiber-one", name: "דגני פייבר וואן", category: "מזווה ויבשים", barcode: "16000185517", stock: 0, min_stock: 1 },
  { id: "milk", name: "חלב", category: "מוצרי חלב וביצים", barcode: "", stock: 1, min_stock: 2 },
  { id: "toilet-paper", name: "נייר טואלט", category: "ניקיון ופארם", barcode: "", stock: 2, min_stock: 2 },
];

const STORAGE_KEY = "il_basket_supply_v1";
const API_KEY_STORAGE = "il_basket_gemini_key";

let supply = loadSupply();
let mediaStream = null;
let scanLoopId = null;

const el = (id) => document.getElementById(id);
const statusMsg = el("status-msg");

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/static/sw.js").catch(() => {});
}

function loadSupply() {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) return JSON.parse(raw);
  } catch (_) {}
  return structuredClone(DEFAULT_SUPPLY);
}

function saveSupply() {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(supply));
}

function setStatus(text) {
  statusMsg.textContent = text;
}

async function initFeatureFlags() {
  try {
    const resp = await fetch("/config/features");
    if (!resp.ok) return;
    const data = await resp.json();
    if (data.premium_enabled) {
      document.querySelectorAll('[data-feature="premium"]').forEach((node) => {
        node.classList.remove("hidden");
      });
    }
    for (const [flag, enabled] of Object.entries(data.flags || {})) {
      if (!enabled) continue;
      document.querySelectorAll(`[data-feature="${flag}"]`).forEach((node) => {
        node.classList.remove("hidden");
      });
    }
  } catch (_) {}
}

function getNeededItems() {
  return supply
    .map((item) => ({ ...item, needed: Math.max(0, item.min_stock - item.stock) }))
    .filter((item) => item.needed > 0);
}

function updateStock(id, nextVal) {
  const item = supply.find((i) => i.id === id);
  if (!item) return;
  item.stock = Math.max(0, Math.min(999, Number(nextVal) || 0));
  saveSupply();
  renderAll();
}

function renderAll() {
  renderSupply();
  renderShoppingSummary();
}

function renderSupply() {
  const container = el("supply-container");
  container.innerHTML = "";
  const groups = new Map();
  for (const item of supply) {
    if (!groups.has(item.category)) groups.set(item.category, []);
    groups.get(item.category).push(item);
  }

  for (const [category, items] of groups.entries()) {
    const groupDiv = document.createElement("div");
    const title = document.createElement("h3");
    title.className = "category-title";
    title.textContent = category;
    groupDiv.appendChild(title);

    for (const item of items) {
      const needed = Math.max(0, item.min_stock - item.stock);
      const row = document.createElement("div");
      row.className = `supply-item${needed > 0 ? " low" : ""}`;

      const meta = document.createElement("div");
      meta.className = "item-meta";
      const nameEl = document.createElement("span");
      nameEl.className = "item-name";
      nameEl.textContent = item.name;
      const subEl = document.createElement("span");
      subEl.className = "item-sub";
      subEl.textContent = needed > 0
        ? `יעד מינימום: ${item.min_stock} • חסר לקנות: ${needed}`
        : `יעד מינימום: ${item.min_stock} • במלאי תקין`;
      meta.append(nameEl, subEl);

      const controls = document.createElement("div");
      controls.className = "qty-controls";

      const minusBtn = document.createElement("button");
      minusBtn.type = "button";
      minusBtn.className = "qty-btn";
      minusBtn.textContent = "−";
      minusBtn.setAttribute("aria-label", `הפחת ${item.name}`);
      minusBtn.onclick = () => updateStock(item.id, item.stock - 1);

      const numInput = document.createElement("input");
      numInput.type = "number";
      numInput.min = "0";
      numInput.max = "999";
      numInput.value = String(item.stock);
      numInput.className = "qty-input";
      numInput.setAttribute("aria-label", `כמות בבית עבור ${item.name}`);
      numInput.onchange = () => updateStock(item.id, numInput.value);

      const plusBtn = document.createElement("button");
      plusBtn.type = "button";
      plusBtn.className = "qty-btn";
      plusBtn.textContent = "+";
      plusBtn.setAttribute("aria-label", `הוסף ${item.name}`);
      plusBtn.onclick = () => updateStock(item.id, item.stock + 1);

      controls.append(minusBtn, numInput, plusBtn);
      row.append(meta, controls);
      groupDiv.appendChild(row);
    }
    container.appendChild(groupDiv);
  }
}

function renderShoppingSummary() {
  const list = el("shopping-list");
  const subtitle = el("summary-subtitle");
  const compareBtn = el("compare-btn");
  list.innerHTML = "";

  const needed = getNeededItems();
  const comparable = needed.filter((i) => i.barcode);

  if (needed.length === 0) {
    subtitle.textContent = "המלאי מלא! אין כרגע מוצרים שצריך לקנות.";
    compareBtn.disabled = true;
    el("whatsapp-btn").disabled = true;
    return;
  }

  subtitle.textContent = `${needed.length} מוצרים חסרים (${comparable.length} עם ברקוד להשוואה בסופרים).`;
  for (const item of needed) {
    const li = document.createElement("li");
    const left = document.createElement("span");
    left.textContent = `${item.name} (${item.category})`;
    const right = document.createElement("strong");
    right.textContent = `לקנות ×${item.needed}`;
    li.append(left, right);
    list.appendChild(li);
  }
  compareBtn.disabled = comparable.length === 0;
  el("whatsapp-btn").disabled = false;
}

el("whatsapp-btn").onclick = () => {
  const needed = getNeededItems();
  if (needed.length === 0) return;
  const lines = needed.map((i) => `• ${i.name} ×${i.needed}`);
  const msg = `🛒 רשימת קניות מהמזווה החכם:\n${lines.join("\n")}`;
  window.open(`https://wa.me/?text=${encodeURIComponent(msg)}`, "_blank", "noopener");
};

el("search-name-btn").onclick = async () => {
  const q = el("new-name").value.trim();
  if (q.length < 2) {
    setStatus("הקלד לפחות 2 אותיות בשם המוצר כדי לחפש.");
    return;
  }
  setStatus("מחפש מוצרים בסופרים...");
  try {
    const resp = await fetch(`/search?q=${encodeURIComponent(q)}`);
    const hits = await resp.json();
    const list = el("search-results");
    list.innerHTML = "";
    if (!hits.length) {
      list.classList.add("hidden");
      setStatus("לא נמצאו מוצרים תואמים.");
      return;
    }
    list.classList.remove("hidden");
    for (const hit of hits) {
      const li = document.createElement("li");
      li.style.cursor = "pointer";
      li.textContent = `${hit.name} (${hit.sample_price.toFixed(2)} ₪) — ${hit.barcode}`;
      li.onclick = () => {
        el("new-name").value = hit.name;
        el("new-barcode").value = hit.barcode;
        list.classList.add("hidden");
        setStatus(`נבחר: ${hit.name} (${hit.barcode})`);
      };
      list.appendChild(li);
    }
    setStatus(`נמצאו ${hits.length} תוצאות — לחץ על מוצר לבחירה.`);
  } catch (err) {
    setStatus(`שגיאה בחיפוש: ${err.message}`);
  }
};

el("settings-toggle").onclick = () => {
  el("settings-card").classList.toggle("hidden");
  el("gemini-key-input").value = localStorage.getItem(API_KEY_STORAGE) || "";
};

el("save-key-btn").onclick = () => {
  const val = el("gemini-key-input").value.trim();
  if (val) localStorage.setItem(API_KEY_STORAGE, val);
  else localStorage.removeItem(API_KEY_STORAGE);
  el("settings-card").classList.add("hidden");
  setStatus(val ? "מפתח Gemini נשמר בדפדפן." : "המפתח הוסר (חזרה למצב מקומי).");
};

el("toggle-add-btn").onclick = () => el("add-item-form").classList.toggle("hidden");

el("add-item-form").onsubmit = (e) => {
  e.preventDefault();
  const name = el("new-name").value.trim();
  if (!name) return;
  supply.push({
    id: `item-${Date.now()}`,
    name,
    category: el("new-category").value,
    barcode: el("new-barcode").value.trim(),
    stock: 0,
    min_stock: 1,
  });
  saveSupply();
  renderAll();
  el("add-item-form").reset();
  el("add-item-form").classList.add("hidden");
  setStatus(`נוסף למלאי: ${name}`);
};

el("reset-demo-btn").onclick = () => {
  supply = structuredClone(DEFAULT_SUPPLY);
  saveSupply();
  renderAll();
  setStatus("רשימת הדוגמה אופסה.");
};

el("ai-btn").onclick = async () => {
  const text = el("ai-input").value.trim();
  if (!text) return;
  el("ai-btn").disabled = true;
  setStatus("מעדכן מלאי...");
  try {
    const user_api_key = localStorage.getItem(API_KEY_STORAGE) || null;
    const resp = await fetch("/ai/update-stock", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, items: supply, user_api_key }),
    });
    const data = await resp.json();
    for (const upd of data.updates || []) {
      const target = supply.find((i) => i.id === upd.item_id);
      if (!target) continue;
      if (upd.set_stock !== null && upd.set_stock !== undefined) {
        target.stock = Math.max(0, upd.set_stock);
      } else if (upd.delta) {
        target.stock = Math.max(0, target.stock + upd.delta);
      }
    }
    saveSupply();
    renderAll();
    el("ai-input").value = "";
    setStatus(data.message);
  } catch (err) {
    setStatus(`שגיאה בעדכון: ${err.message}`);
  } finally {
    el("ai-btn").disabled = false;
  }
};

async function stopScanner() {
  if (scanLoopId) cancelAnimationFrame(scanLoopId);
  scanLoopId = null;
  if (mediaStream) {
    mediaStream.getTracks().forEach((t) => t.stop());
    mediaStream = null;
  }
  el("scanner-box").classList.add("hidden");
}

el("stop-scan-btn").onclick = stopScanner;

el("scan-btn").onclick = async () => {
  if (!("BarcodeDetector" in window)) {
    setStatus("סריקת מצלמה מובנית זמינה ב-Chrome/Android. ניתן להקליד ברקוד ידנית.");
    return;
  }
  try {
    const detector = new BarcodeDetector({ formats: ["ean_13", "ean_8", "upc_a", "code_128"] });
    mediaStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
    el("scanner-video").srcObject = mediaStream;
    el("scanner-box").classList.remove("hidden");
    const tick = async () => {
      if (!mediaStream) return;
      try {
        const codes = await detector.detect(el("scanner-video"));
        if (codes.length > 0) {
          el("new-barcode").value = codes[0].rawValue;
          setStatus(`נסרק ברקוד: ${codes[0].rawValue}`);
          await stopScanner();
          return;
        }
      } catch (_) {}
      scanLoopId = requestAnimationFrame(tick);
    };
    scanLoopId = requestAnimationFrame(tick);
  } catch (err) {
    setStatus(`לא ניתן לפתוח מצלמה: ${err.message}`);
  }
};

el("fridge-input").onchange = async (event) => {
  const file = event.target.files?.[0];
  if (!file) return;
  setStatus("מנתח צילום מקרר...");
  const form = new FormData();
  form.append("file", file);
  try {
    const resp = await fetch("/scan-fridge", { method: "POST", body: form });
    const data = await resp.json();
    setStatus(data.message || "הצילום התקבל.");
  } catch (err) {
    setStatus(`שגיאה בצילום: ${err.message}`);
  } finally {
    el("fridge-input").value = "";
  }
};

el("compare-btn").onclick = async () => {
  const items = getNeededItems()
    .filter((i) => i.barcode)
    .map((i) => ({ barcode: i.barcode, quantity: i.needed }));
  if (items.length === 0) return;

  el("compare-btn").disabled = true;
  setStatus("משווה מחירים מול שופרסל, רמי לוי וויקטורי (יבנה)...");
  try {
    const resp = await fetch("/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items }),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    renderResults(await resp.json());
    setStatus("ההשוואה הושלמה.");
  } catch (err) {
    setStatus(`שגיאה בהשוואה: ${err.message}`);
  } finally {
    el("compare-btn").disabled = false;
  }
};

function renderResults(data) {
  el("results-section").classList.remove("hidden");
  const grid = el("stores-grid");
  const banner = el("winner-banner");
  grid.innerHTML = "";

  const winner = data.cheapest_complete_store;
  const completeTotals = data.stores.filter((s) => !s.error && s.missing_barcodes.length === 0).map((s) => s.total_ils);
  const maxTotal = completeTotals.length ? Math.max(...completeTotals) : 0;

  if (winner) {
    const winnerQuote = data.stores.find((s) => s.chain === winner.chain && s.store_id === winner.store_id);
    const saved = winnerQuote ? Math.max(0, maxTotal - winnerQuote.total_ils) : 0;
    const label = STORE_LABELS[winner.chain] || winner.chain;
    banner.textContent = saved > 0
      ? `🏆 הכי זול לסל המלא: ${label} (חיסכון של ${saved.toFixed(2)} ₪!)`
      : `🏆 הכי זול לסל המלא: ${label}`;
    banner.classList.remove("hidden");
  } else {
    banner.classList.add("hidden");
  }

  for (const store of data.stores) {
    const card = document.createElement("div");
    const isWinner = winner && winner.chain === store.chain && winner.store_id === store.store_id;
    card.className = `store-card${isWinner ? " cheapest" : ""}`;

    const header = document.createElement("div");
    header.className = "store-header";
    const nameEl = document.createElement("span");
    nameEl.textContent = STORE_LABELS[store.chain] || store.chain;
    const totalEl = document.createElement("span");
    totalEl.textContent = store.error ? "שגיאה" : `${store.total_ils.toFixed(2)} ₪`;
    header.append(nameEl, totalEl);
    card.appendChild(header);

    for (const item of store.items || []) {
      const line = document.createElement("div");
      line.textContent = `• ${item.name} (×${item.quantity}): ${item.line_total.toFixed(2)} ₪`;
      for (const hint of item.promo_hints || []) {
        const badge = document.createElement("span");
        badge.className = "promo-badge";
        badge.textContent = hint;
        line.appendChild(badge);
      }
      card.appendChild(line);
    }

    if (store.missing_barcodes?.length) {
      const miss = document.createElement("p");
      miss.className = "hint";
      miss.textContent = `חסר בסניף: ${store.missing_barcodes.join(", ")}`;
      card.appendChild(miss);
    }
    grid.appendChild(card);
  }
}

initFeatureFlags();
renderAll();
