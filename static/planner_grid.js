// === Planner v4 — Cross-Device Synced Meal Plan Grid ===
console.log("planner_grid.js loaded");

const mealContainer = document.getElementById("mealGridContainer");
const dayToggle = document.getElementById("dayToggle");
const PLAN_KEY = "salimaMealPlan";
const START_KEY = "salimaMealPlanStart";

const DAY_ORDER = [
  "Sunday",
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday"
];

let mealSyncTimer = null;

// --- Local cache helpers ---
function loadPlan() {
  try { return JSON.parse(localStorage.getItem(PLAN_KEY)) || {}; }
  catch { return {}; }
}

function savePlanLocal(plan) {
  localStorage.setItem(PLAN_KEY, JSON.stringify(plan));
}

function getStartDay() {
  return dayToggle ? dayToggle.value : (localStorage.getItem(START_KEY) || "sun");
}

function planToPayload(plan, startVal) {
  const rows = [{ slot: "_meta_start", recipe: startVal || "sun", link: "" }];
  DAY_ORDER.forEach(day => {
    const entry = plan[day];
    if (!entry) return;
    ["lunch", "dinner"].forEach(meal => {
      const val = (entry[meal] || "").trim();
      if (val) {
        rows.push({
          slot: `${day.toLowerCase()}_${meal}`,
          recipe: val,
          link: ""
        });
      }
    });
  });
  return rows;
}

function payloadToPlan(rows) {
  const plan = {};
  let startVal = null;
  (rows || []).forEach(r => {
    const slot = String(r.slot || "").trim();
    const recipe = String(r.recipe || "").trim();
    if (slot === "_meta_start" && (recipe === "sun" || recipe === "wed")) {
      startVal = recipe;
      return;
    }
    const parts = slot.split("_");
    if (parts.length !== 2) return;
    const dayName = DAY_ORDER.find(d => d.toLowerCase() === parts[0].toLowerCase());
    const mealType = parts[1].toLowerCase();
    if (!dayName || (mealType !== "lunch" && mealType !== "dinner")) return;
    if (!plan[dayName]) plan[dayName] = {};
    plan[dayName][mealType] = recipe;
  });
  return { plan, startVal };
}

async function syncPlanToServerNow(plan, startVal) {
  if (mealSyncTimer) {
    clearTimeout(mealSyncTimer);
    mealSyncTimer = null;
  }
  try {
    const res = await fetch("/api/meal_plan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(planToPayload(plan, startVal))
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
  } catch (err) {
    console.error("Failed to sync meal plan:", err);
    if (typeof showToast === "function") {
      showToast("⚠️ Couldn't sync meal plan to server", "warn");
    }
  }
}

function scheduleMealPlanSync(plan, startVal) {
  savePlanLocal(plan);
  if (startVal) localStorage.setItem(START_KEY, startVal);
  if (mealSyncTimer) clearTimeout(mealSyncTimer);
  mealSyncTimer = setTimeout(() => syncPlanToServerNow(plan, startVal || getStartDay()), 400);
}

// --- Expose helpers for planner.js (Clear / Load Plan) ---
window.clearMealPlanRemote = async function () {
  localStorage.removeItem(PLAN_KEY);
  await syncPlanToServerNow({}, getStartDay());
};

window.syncMealPlanFromDOM = async function () {
  if (!mealContainer) return;
  const plan = {};
  mealContainer.querySelectorAll("[contenteditable]").forEach(cell => {
    const day = cell.dataset.day;
    const slot = cell.dataset.slot;
    const val = cell.textContent.trim();
    if (day && slot && val) {
      if (!plan[day]) plan[day] = {};
      plan[day][slot] = val;
    }
  });
  savePlanLocal(plan);
  await syncPlanToServerNow(plan, getStartDay());
  attachMealHandlers();
  enableDragAndDrop();
};

// --- Build grid ---
function buildMealGrid(start = "sun") {
  if (!mealContainer) return;
  const plan = loadPlan();
  mealContainer.innerHTML = "";

  const days = start === "sun"
    ? ["Sunday", "Monday", "Tuesday", "Wednesday"]
    : ["Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

  const table = document.createElement("table");
  table.className = "meal-grid-table";

  const thead = document.createElement("thead");
  thead.innerHTML = "<tr><th>Day</th><th>Lunch</th><th>Dinner</th></tr>";
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  days.forEach(day => {
    const tr = document.createElement("tr");

    const tdDay = document.createElement("td");
    tdDay.textContent = day;
    tr.appendChild(tdDay);

    ["lunch", "dinner"].forEach(slot => {
      const td = document.createElement("td");
      td.contentEditable = "true";
      td.dataset.day = day;
      td.dataset.slot = slot;
      td.textContent = plan[day]?.[slot] || "";
      tr.appendChild(td);
    });

    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  mealContainer.appendChild(table);

  attachMealHandlers();
  enableDragAndDrop();
}

// --- Handle typing / saving ---
function attachMealHandlers() {
  if (!mealContainer) return;
  mealContainer.querySelectorAll("[contenteditable]").forEach(cell => {
    cell.oninput = () => {
      const day = cell.dataset.day;
      const slot = cell.dataset.slot;
      const plan = loadPlan();
      if (!plan[day]) plan[day] = {};
      plan[day][slot] = cell.textContent.trim();
      scheduleMealPlanSync(plan, getStartDay());
    };
    cell.onblur = () => {
      if (mealSyncTimer) {
        syncPlanToServerNow(loadPlan(), getStartDay());
      }
    };
  });
}

// --- Drag & Drop support ---
function enableDragAndDrop() {
  if (!mealContainer) return;
  mealContainer.querySelectorAll("[contenteditable]").forEach(cell => {
    cell.ondragover = e => {
      e.preventDefault();
      cell.classList.add("drag-over");
    };

    cell.ondragleave = () => {
      cell.classList.remove("drag-over");
    };

    cell.ondrop = e => {
      e.preventDefault();
      const text = e.dataTransfer.getData("text/plain");
      cell.classList.remove("drag-over");
      if (!text) return;

      cell.textContent = text;
      const day = cell.dataset.day;
      const slot = cell.dataset.slot;
      const plan = loadPlan();
      if (!plan[day]) plan[day] = {};
      plan[day][slot] = text;
      scheduleMealPlanSync(plan, getStartDay());
    };
  });
}

// --- Listen to toggle changes ---
if (dayToggle) {
  dayToggle.addEventListener("change", e => {
    const startVal = e.target.value;
    localStorage.setItem(START_KEY, startVal);
    buildMealGrid(startVal);
    scheduleMealPlanSync(loadPlan(), startVal);
  });
}

// --- Initial load from shared SQLite backend (with localStorage fallback) ---
async function initMealPlanGrid() {
  if (!mealContainer) return;
  let startVal = localStorage.getItem(START_KEY) || (dayToggle ? dayToggle.value : "sun");
  try {
    const res = await fetch("/api/meal_plan");
    if (res.ok) {
      const rows = await res.json();
      if (Array.isArray(rows) && rows.length > 0) {
        const parsed = payloadToPlan(rows);
        savePlanLocal(parsed.plan);
        if (parsed.startVal) {
          startVal = parsed.startVal;
          localStorage.setItem(START_KEY, startVal);
        }
      }
    }
  } catch (err) {
    console.warn("Using cached local meal plan:", err);
  }
  if (dayToggle) dayToggle.value = startVal;
  buildMealGrid(startVal);
}

initMealPlanGrid();
