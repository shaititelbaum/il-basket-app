const STORE_LABELS = {
  "shufersal": "שופרסל דיל (יבנה 122)",
  "rami-levy": "רמי לוי (יבנה 040)",
  "victory": "ויקטורי (יבנה 056)",
};

const basket = new Map();
let mediaStream = null;
let scanLoopId = null;

const barcodeInput = document.getElementById("barcode-input");
const qtyInput = document.getElementById("qty-input");
const addBtn = document.getElementById("add-btn");
const scanBtn = document.getElementById("scan-btn");
const stopScanBtn = document.getElementById("stop-scan-btn");
const scannerBox = document.getElementById("scanner-box");
const scannerVideo = document.getElementById("scanner-video");
const fridgeInput = document.getElementById("fridge-input");
const sampleBtn = document.getElementById("sample-btn");
const compareBtn = document.getElementById("compare-btn");
const basketList = document.getElementById("basket-list");
const statusMsg = document.getElementById("status-msg");
const resultsSection = document.getElementById("results-section");
const winnerBanner = document.getElementById("winner-banner");
const storesGrid = document.getElementById("stores-grid");

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/static/sw.js").catch(() => {});
}

function setStatus(text) {
  statusMsg.textContent = text;
}

function addItem(barcode, quantity = 1) {
  const clean = String(barcode || "").trim();
  if (!clean) return;
  const prev = basket.get(clean) || 0;
  basket.set(clean, Math.min(99, prev + Math.max(1, Number(quantity) || 1)));
  renderBasket();
}

function renderBasket() {
  basketList.innerHTML = "";
  for (const [barcode, quantity] of basket.entries()) {
    const li = document.createElement("li");
    const label = document.createElement("span");
    label.textContent = `ברקוד ${barcode} × ${quantity}`;

    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.className = "ghost";
    removeBtn.textContent = "הסר";
    removeBtn.onclick = () => {
      basket.delete(barcode);
      renderBasket();
    };

    li.append(label, removeBtn);
    basketList.appendChild(li);
  }
  compareBtn.disabled = basket.size === 0;
}

addBtn.onclick = () => {
  addItem(barcodeInput.value, qtyInput.value);
  barcodeInput.value = "";
  qtyInput.value = "1";
  barcodeInput.focus();
};

sampleBtn.onclick = () => {
  addItem("11210000094", 1);
  addItem("16000548404", 2);
  setStatus("נטענו 2 מוצרים לדוגמה (טבסקו + חטיף נייטשר וואלי).");
};

async function stopScanner() {
  if (scanLoopId) cancelAnimationFrame(scanLoopId);
  scanLoopId = null;
  if (mediaStream) {
    mediaStream.getTracks().forEach((t) => t.stop());
    mediaStream = null;
  }
  scannerBox.classList.add("hidden");
}

stopScanBtn.onclick = stopScanner;

scanBtn.onclick = async () => {
  if (!("BarcodeDetector" in window)) {
    setStatus("סריקת מצלמה מובנית זמינה ב-Chrome/Android. בדפדפן זה ניתן להקליד ברקוד ידנית.");
    return;
  }
  try {
    const detector = new BarcodeDetector({ formats: ["ean_13", "ean_8", "upc_a", "code_128"] });
    mediaStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
    scannerVideo.srcObject = mediaStream;
    scannerBox.classList.remove("hidden");
    setStatus("כוון את המצלמה לברקוד...");

    const tick = async () => {
      if (!mediaStream) return;
      try {
        const codes = await detector.detect(scannerVideo);
        if (codes.length > 0) {
          const code = codes[0].rawValue;
          addItem(code, 1);
          setStatus(`נסרק ברקוד: ${code}`);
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

fridgeInput.onchange = async (event) => {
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
    setStatus(`שגיאה בניתוח התמונה: ${err.message}`);
  } finally {
    fridgeInput.value = "";
  }
};

compareBtn.onclick = async () => {
  if (basket.size === 0) return;
  compareBtn.disabled = true;
  setStatus("משווה מחירים מול סניפי יבנה (שליפה ראשונה עשויה לקחת כמה שניות)...");
  try {
    const items = Array.from(basket.entries()).map(([barcode, quantity]) => ({ barcode, quantity }));
    const resp = await fetch("/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items }),
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    renderResults(data);
    setStatus("ההשוואה הושלמה.");
  } catch (err) {
    setStatus(`שגיאה בהשוואה: ${err.message}`);
  } finally {
    compareBtn.disabled = basket.size === 0;
  }
};

function renderResults(data) {
  resultsSection.classList.remove("hidden");
  storesGrid.innerHTML = "";

  const winner = data.cheapest_complete_store;
  if (winner) {
    const label = STORE_LABELS[winner.chain] || `${winner.chain} (${winner.store_id})`;
    winnerBanner.textContent = `🏆 הסל המלא הזול ביותר: ${label}`;
    winnerBanner.classList.remove("hidden");
  } else {
    winnerBanner.classList.add("hidden");
  }

  for (const store of data.stores) {
    const card = document.createElement("div");
    const isWinner = winner && winner.chain === store.chain && winner.store_id === store.store_id;
    card.className = `store-card${isWinner ? " cheapest" : ""}`;

    const header = document.createElement("div");
    header.className = "store-header";
    const nameEl = document.createElement("span");
    nameEl.textContent = STORE_LABELS[store.chain] || `${store.chain} (${store.store_id})`;
    const totalEl = document.createElement("span");
    totalEl.textContent = store.error ? "שגיאה" : `${store.total_ils.toFixed(2)} ₪`;
    header.append(nameEl, totalEl);
    card.appendChild(header);

    if (store.error) {
      const errP = document.createElement("p");
      errP.className = "status";
      errP.textContent = store.error;
      card.appendChild(errP);
    } else {
      for (const item of store.items) {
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
      if (store.missing_barcodes.length > 0) {
        const miss = document.createElement("p");
        miss.className = "status";
        miss.textContent = `חסר בסניף: ${store.missing_barcodes.join(", ")}`;
        card.appendChild(miss);
      }
    }
    storesGrid.appendChild(card);
  }
}
