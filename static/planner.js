/* ===============================
   Planner v3 – Persistent Version (Revised for Planner.html)
   Uses /api/shopping_list backend
   =============================== */

console.log("Planner v3 – API-linked mode loaded (Planner.html).");

/* --- DOM references (updated IDs) --- */
const listContainer = document.getElementById("categoryGrid");   // ✅ updated
const ingredientInput = document.getElementById("ingredientInput");
const clearBtn = document.getElementById("clearListBtn");        // ✅ updated
const generateBtn = document.getElementById("exportBtn");        // ✅ updated
const saveBtn = document.getElementById("savePlannerBtn");       // ✅ new
const loadBtn = document.getElementById("loadPlannerBtn"); // ✅ new
const clearMealPlanBtn = document.getElementById("clearMealPlanBtn"); // ✅ new

/* --- Category list --- */
const categories = [
  "Dairy & Eggs",
  "Meat & Fish",
  "Chilled",
  "Frozen",
  "Produce",
  "Pantry",
  "Snacks & Drinks",
  "Toiletries",
  "Household",
  "Other"
];


let items = [];
let pendingWrites = 0;

function getListSignature(list) {
  return (list || [])
    .filter(i => i.active === true)
    .map(i => `${i.id}|${i.category || "Other"}|${i.name || ""}|${(i.amount || "").trim()}|${i.crossed ? 1 : 0}`)
    .sort()
    .join("\n");
}

// Prevent double add when selecting from suggestions
window.selectingSuggestion = false;

/* ===============================
   1. Fetch & Render
   =============================== */
async function loadShoppingList() {
  try {
    const res = await fetch("/api/shopping_list", { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    items = await res.json();   // <— replaces the array, not append
  } catch (err) {
    console.error("Failed to load shopping list:", err);
    showToast("⚠️ Couldn't load shopping list", "warn");
  }
  renderShoppingList();
}

async function syncShoppingListIfChanged() {
  if (document.visibilityState !== "visible") return;
  if (pendingWrites > 0) return;
  if (document.activeElement && document.activeElement.classList.contains("amount-input")) return;

  try {
    const res = await fetch("/api/shopping_list", { cache: "no-store" });
    if (!res.ok) return;
    const latest = await res.json();
    // Re-check guards after async fetch in case user started typing/writing
    if (pendingWrites > 0) return;
    if (document.activeElement && document.activeElement.classList.contains("amount-input")) return;

    if (getListSignature(latest) !== getListSignature(items)) {
      items = latest;
      renderShoppingList();
      if (dunnesBar && !dunnesBar.hidden) renderDunnesBar(false);
      showToast("🔄 Shopping list updated");
    }
  } catch (err) {
    // silent retry on next poll
  }
}

function renderShoppingList() {
  listContainer.innerHTML = "";

  categories.forEach(cat => {
    const box = document.createElement("div");
    box.className = "category";
    box.dataset.cat = cat;

    const title = document.createElement("h3");
    title.textContent = cat;
    box.appendChild(title);

    const ul = document.createElement("ul");
    ul.className = "item-list";

    const catItems = items.filter(
      i => (i.category || "Other") === cat && i.active === true
    );

    // ✅ Add .empty class if no items in this category
if (catItems.length === 0) {
  box.classList.add("empty");
  // ⛔ no placeholder text — keep box empty for drag/drop
} else {
  catItems.forEach(i => {

        const li = document.createElement("li");
        li.className = "item-row";
        li.draggable = true;
        li.dataset.id = i.id;
        li.dataset.category = cat;

        const nameSpan = document.createElement("span");
        nameSpan.className = "item-name";
        nameSpan.textContent = i.name || "";
        if (i.crossed) {
          nameSpan.style.textDecoration = "line-through";
          nameSpan.style.opacity = "0.6";
        }

        const amountInput = document.createElement("input");
        amountInput.type = "text";
        amountInput.className = "amount-input";
        amountInput.dataset.id = i.id;
        amountInput.value = i.amount ? i.amount.trim() : "";
        amountInput.placeholder = "qty";

        const dunnesLink = document.createElement("a");
        dunnesLink.className = "dunnes-item-link";
        dunnesLink.href = `https://www.dunnesstoresgrocery.com/results?q=${encodeURIComponent(i.name || "")}`;
        dunnesLink.target = "dunnesShopWindow";
        dunnesLink.title = `Search "${i.name}" on Dunnes Stores Grocery`;
        dunnesLink.textContent = "🛒";
        dunnesLink.onclick = e => {
          e.preventDefault();
          openDunnesSearch(i.name || "");
        };

        li.appendChild(nameSpan);
        li.appendChild(amountInput);
        li.appendChild(dunnesLink);
        ul.appendChild(li);
      });
    }

    box.appendChild(ul);
    listContainer.appendChild(box);
  });

  attachHandlers();
  enableDragDrop();
}


/* ===============================
   2. Handlers & Updates
   =============================== */
function attachHandlers() {
  // --- strike-through toggle (ordered/purchased) ---
  document.querySelectorAll(".item-name").forEach(span => {
    span.onclick = async () => {
      const id = span.closest(".item-row").dataset.id;
      const crossed = !span.style.textDecoration.includes("line-through");

      // update UI & local cache immediately
      span.style.textDecoration = crossed ? "line-through" : "none";
      span.style.opacity = crossed ? "0.6" : "1";
      const localItem = items.find(x => String(x.id) === String(id));
      if (localItem) localItem.crossed = crossed;

      pendingWrites++;
      try {
        const res = await fetch(`/api/shopping_list/${id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ crossed })
        });
        if (!res.ok) throw new Error(await res.text());
      } catch (err) {
        console.error("Cross toggle failed:", err);
      } finally {
        pendingWrites = Math.max(0, pendingWrites - 1);
      }
    };

    // --- delete on double-click (single confirm with red flash) ---
    span.ondblclick = async () => {
      const id = span.closest(".item-row").dataset.id;
      const name = span.textContent.trim();
      const li = span.closest(".item-row");

      // brief red flash to signal delete
      li.style.transition = "color 0.3s ease";
      li.style.color = "#b71c1c";

      const confirmDelete = confirm(`Delete "${name}" from list?`);
      if (!confirmDelete) {
        // cancelled → reset colour
        li.style.color = "";
        return;
      }

      try {
        const res = await fetch(`/api/shopping_list/${id}`, { method: "DELETE" });
        if (res.ok) {
          showToast(`🗑️ "${name}" removed`, "warn");
          await loadShoppingList();
        } else {
          showToast("⚠️ Delete failed", "warn");
          li.style.color = "";
        }
      } catch (err) {
        console.error("Delete failed:", err);
        showToast("⚠️ Delete error", "warn");
        li.style.color = "";
      }
    };
  });

  // --- update amount field (debounced to avoid hammering SQLite per keystroke) ---
  document.querySelectorAll(".amount-input").forEach(inp => {
    let saveTimer = null;
    const saveAmount = async () => {
      if (saveTimer) {
        clearTimeout(saveTimer);
        saveTimer = null;
      }
      const id = inp.dataset.id;
      const amount = inp.value.trim();
      const localItem = items.find(x => String(x.id) === String(id));
      if (localItem) localItem.amount = amount;
      pendingWrites++;
      try {
        const res = await fetch(`/api/shopping_list/${id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ amount })
        });
        if (!res.ok) throw new Error(await res.text());
      } catch (err) {
        console.error("Amount update failed:", err);
      } finally {
        pendingWrites = Math.max(0, pendingWrites - 1);
      }
    };

    inp.oninput = () => {
      if (saveTimer) clearTimeout(saveTimer);
      saveTimer = setTimeout(saveAmount, 350);
    };
    inp.onblur = () => {
      if (saveTimer) saveAmount();
    };
  });
}


/* ===============================
   3. Clear List button
   =============================== */
/* ===============================
   Clear List (double-tap confirm with red flash)
   =============================== */
if (clearBtn) {
  let confirmTimeout = null;

  clearBtn.onclick = async () => {
    if (clearBtn.dataset.confirm === "true") {
      // --- Second tap confirmed ---
      clearBtn.textContent = "Clearing...";
      clearBtn.disabled = true;
      clearBtn.classList.remove("warn");

      try {
        await fetch("/api/shopping_list/clear", { method: "POST" });
        showToast("🧹 Shopping list cleared", "success");
        await loadShoppingList();
      } catch (err) {
        console.error("Clear failed:", err);
        showToast("⚠️ Couldn't clear list", "warn");
      } finally {
        clearBtn.textContent = "Clear";
        clearBtn.disabled = false;
        clearBtn.dataset.confirm = "false";
      }
      return;
    }

    // --- First tap: ask for confirmation ---
    clearBtn.dataset.confirm = "true";
    clearBtn.classList.add("warn");             // 🔴 turn red
    const originalText = clearBtn.textContent;
    clearBtn.textContent = "Confirm Clear";

    // Reset after 3 seconds if not tapped again
    confirmTimeout = setTimeout(() => {
      clearBtn.textContent = originalText;
      clearBtn.dataset.confirm = "false";
      clearBtn.classList.remove("warn");        // reset color
    }, 3000);
  };
}


/* ===============================
   4. Drag & Drop between categories
   =============================== */
function enableDragDrop() {
  const allCats = document.querySelectorAll(".category");
  let dragged = null;

  document.querySelectorAll(".item-row").forEach(row => {
    row.addEventListener("dragstart", () => {
      dragged = row;
      row.classList.add("dragging");
    });
    row.addEventListener("dragend", () => {
      row.classList.remove("dragging");
      dragged = null;
    });
  });

  allCats.forEach(catBox => {
    // ✅ highlight while dragging over
    catBox.addEventListener("dragover", e => {
      e.preventDefault();
      catBox.classList.add("drag-over");
    });

    // ✅ remove highlight when leaving
    catBox.addEventListener("dragleave", () => {
      catBox.classList.remove("drag-over");
    });

    // ✅ handle drop + cleanup
    catBox.addEventListener("drop", async e => {
      e.preventDefault();
      catBox.classList.remove("drag-over");
      if (!dragged) return;

      const newCat = catBox.dataset.cat;
      const id = dragged.dataset.id;

      try {
        const res = await fetch(`/api/shopping_list/${id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ category: newCat })
        });
        if (!res.ok) throw new Error(await res.text());
        await loadShoppingList();
      } catch (err) {
        console.error("Category move failed:", err);
      }
    });
  });
}


/* ===============================
   5. Ingredient input → add on Enter (manual only)
   =============================== */
if (ingredientInput) {
  ingredientInput.addEventListener("keydown", async e => {
    const suggestBox = document.getElementById("suggestBox");

    // --- Enter pressed ---
    if (e.key === "Enter") {
      e.preventDefault();

      // If we're selecting or a suggestion is highlighted, skip manual add
      const activeItem = suggestBox.querySelector(".active");
      if (window.selectingSuggestion || (!suggestBox.hidden && activeItem)) {
        return; // let Section 6B handle it
      }

      // Otherwise add the manually typed text
      const name = ingredientInput.value.trim();
      if (!name) return;

      const detected = detectCategory(name);
      const cat = detected === "Other" ? null : detected;

      await addNewItem(name, cat);
      ingredientInput.value = "";
      suggestBox.hidden = true; // close suggestions
    }
  });
}



/* ===============================
   6. Add new item (de-dupe safe + optional amount)
   =============================== */
async function addNewItem(name, category, amount = "") {
  try {
    // Normalize name
    const lower = name.toLowerCase().trim();

    // 🔒 If the item already exists in the current list, reuse its stored category
    const existing = items.find(i => i.name.toLowerCase() === lower);
    if (existing) {
      category = existing.category || category || "Other";
    }

    pendingWrites++;
    try {
      const res = await fetch("/api/shopping_list", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, category, amount })
      });

      if (!res.ok) {
        console.error("Add item failed:", await res.text());
        return;
      }

      const data = await res.json();
      if (!data || !data.id) {
        console.warn("No valid item data returned:", data);
        return;
      }

      const exists = items.some(
        i => i.id === data.id || i.name.toLowerCase() === lower
      );

      if (!exists) {
        items.push({
          id: data.id,
          name: data.name || name,
          category: data.category || category || "Other",
          crossed: false,
          amount: data.amount ?? amount ?? "",
          active: true
        });
      } else {
        items = items.map(i =>
          i.id === data.id
            ? {
                ...i,
                category: data.category || i.category,
                amount: data.amount !== undefined ? data.amount : i.amount
              }
            : i
        );
      }

      renderShoppingList();

      // 🎨 Highlight the newly added list item
      const targetCat = data.category || category || "Other";
      const catBox = document.querySelector(`.category[data-cat="${targetCat}"]`);

      if (catBox) {
        const listItems = catBox.querySelectorAll("li.item-row");
        const newestItem = listItems[listItems.length - 1];
        if (newestItem) {
          newestItem.classList.add("flash");
          setTimeout(() => newestItem.classList.remove("flash"), 700);
        }
      }

      console.log(`✅ Added/updated '${name}' in category '${targetCat}'.`);
    } finally {
      pendingWrites = Math.max(0, pendingWrites - 1);
    }
  } catch (err) {
    console.error("addNewItem() failed:", err);
  }
}



/* ===============================
   6B. Suggestion dropdown with keyboard navigation
   =============================== */
if (ingredientInput) {
  const suggestBox = document.getElementById("suggestBox");
  let activeIndex = -1;

  async function showSuggestions(query) {
    if (!query) {
      suggestBox.hidden = true;
      return;
    }

    try {
      const res = await fetch(`/api/shopping_list/suggestions?q=${encodeURIComponent(query)}`);
      if (!res.ok) throw new Error(await res.text());
      const suggestions = await res.json();

      suggestBox.innerHTML = "";
      activeIndex = -1;

      // === sort so “starts with” appear first ===
      const startsWith = [];
      const contains = [];
      suggestions.forEach(name => {
        name.toLowerCase().startsWith(query.toLowerCase())
          ? startsWith.push(name)
          : contains.push(name);
      });
      const sorted = [...startsWith, ...contains];

      sorted.forEach(name => {
        const item = document.createElement("div");
        item.className = "suggest-item";
        item.textContent = name;

        item.onclick = async () => {
          window.selectingSuggestion = true;
          const detected = detectCategory(name);
          const cat = detected === "Other" ? null : detected;
          await addNewItem(name, cat);
          ingredientInput.value = "";
          suggestBox.hidden = true;
          window.selectingSuggestion = false;
        };

        suggestBox.appendChild(item);
      });

      // hide if perfect match already typed
      const exactMatch = sorted.some(s => s.toLowerCase() === query.toLowerCase());
      suggestBox.hidden = sorted.length === 0 || exactMatch;
    } catch (err) {
      console.error("Suggestion fetch failed:", err);
      suggestBox.hidden = true;
    }
  }

  let suggestTimer = null;
  ingredientInput.addEventListener("input", e => {
    const query = e.target.value.trim();
    if (suggestTimer) clearTimeout(suggestTimer);
    if (!query) {
      suggestBox.hidden = true;
      return;
    }
    suggestTimer = setTimeout(() => showSuggestions(query), 180);
  });

  ingredientInput.addEventListener("keydown", async e => {
    const items = suggestBox.querySelectorAll(".suggest-item");
    if (suggestBox.hidden || items.length === 0) return;

    if (e.key === "ArrowDown") {
      e.preventDefault();
      activeIndex = (activeIndex + 1) % items.length;
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      activeIndex = (activeIndex - 1 + items.length) % items.length;
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (activeIndex >= 0 && activeIndex < items.length) {
        window.selectingSuggestion = true;
        const name = items[activeIndex].textContent;
        const detected = detectCategory(name);
        const cat = detected === "Other" ? null : detected;
        await addNewItem(name, cat);
        ingredientInput.value = "";
        suggestBox.hidden = true;
        window.selectingSuggestion = false;
      }
      return;
    } else {
      return;
    }

    items.forEach((item, idx) =>
      item.classList.toggle("active", idx === activeIndex)
    );
  });

  // hide box when clicking outside or clearing field
  document.addEventListener("click", e => {
    if (!suggestBox.contains(e.target) && e.target !== ingredientInput) {
      suggestBox.hidden = true;
    }
  });
}


/* ===============================
   7. Clear meal plan (independent)
   =============================== */
/* ===============================
   Clear Meal Plan (double-tap confirm)
   =============================== */
if (clearMealPlanBtn) {
  let confirmTimeout = null;

  clearMealPlanBtn.onclick = async () => {
    if (clearMealPlanBtn.dataset.confirm === "true") {
      // --- Second tap confirmed ---
      clearMealPlanBtn.textContent = "Clearing...";
      clearMealPlanBtn.disabled = true;

      // 1️⃣ Remove saved plan from localStorage & shared DB
      localStorage.removeItem("salimaMealPlan");
      if (typeof window.clearMealPlanRemote === "function") {
        await window.clearMealPlanRemote();
      }

      // 2️⃣ Clear the visual grid
      const grid = document.getElementById("mealGridContainer");
      if (grid) grid.innerHTML = "";

      // 3️⃣ Rebuild empty grid (respect current toggle)
      const startDay = document.getElementById("dayToggle")?.value || "sun";
      if (typeof buildMealGrid === "function") {
        buildMealGrid(startDay);
      }

      // 4️⃣ Show feedback
      showToast("🧽 Meal plan cleared");

      // 5️⃣ Reset button
      clearMealPlanBtn.textContent = "Clear Meal Plan";
      clearMealPlanBtn.disabled = false;
      clearMealPlanBtn.dataset.confirm = "false";

      return;
    }

    // --- First tap: ask for confirmation ---
    clearMealPlanBtn.dataset.confirm = "true";
    const originalText = clearMealPlanBtn.textContent;
    clearMealPlanBtn.textContent = "Tap again to confirm";

    confirmTimeout = setTimeout(() => {
      clearMealPlanBtn.textContent = originalText;
      clearMealPlanBtn.dataset.confirm = "false";
    }, 3000);
  };
}




/* ===============================
   8. Save Planner (combined snapshot)
   =============================== */
if (saveBtn) {
  saveBtn.onclick = async () => {
    const plannerData = {
      timestamp: new Date().toISOString(),
      shopping_list: items,
      recipes: window.SelectedRecipesStore
        ? window.SelectedRecipesStore.getCached()
        : JSON.parse(localStorage.getItem("selectedRecipes") || "[]"),
      meal_plan: document.getElementById("mealGridContainer").innerHTML
    };
    await fetch("/api/planner/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(plannerData)
    });
    showToast("💾 Planner saved successfully.");
  };
}


/* ===============================
   Load Planner modal (clickable list + delete)
   =============================== */
const loadPlanModal = document.getElementById("loadPlanModal");
const loadPlanList = document.getElementById("loadPlanList");
const closeLoadModalBtn = document.getElementById("closeLoadModalBtn");

function closeLoadPlanModal() {
  if (loadPlanModal) loadPlanModal.hidden = true;
}

async function applySavedPlan(planId) {
  try {
    const loadRes = await fetch(`/api/planner/load/${planId}`);
    if (!loadRes.ok) throw new Error(await loadRes.text());
    const planData = await loadRes.json();

    await fetch(`/api/planner/apply/${planId}`, { method: "POST" });
    await loadShoppingList();

    if (!planData || Object.keys(planData).length === 0) {
      showToast("⚠️ This saved plan is empty", "warn");
      return;
    }

    localStorage.removeItem("salimaPlannerV3_excluded");

    const shoppingList = planData.shoppingList || planData.shopping_list || [];
    const mealHTML = planData.mealPlanHTML || planData.meal_plan || "";
    const recipes = planData.recipes || [];

    if (Array.isArray(shoppingList) && shoppingList.length > 0) {
      await loadShoppingList();
    }

    if (Array.isArray(recipes) && recipes.length > 0) {
      if (window.SelectedRecipesStore) {
        await window.SelectedRecipesStore.replace(recipes);
      } else {
        localStorage.setItem("selectedRecipes", JSON.stringify(recipes));
      }
      if (typeof loadSelectedRecipes === "function") {
        await loadSelectedRecipes(true);
      }
      if (window.updateMealCount) window.updateMealCount();
    }

    if (mealHTML) {
      const grid = document.getElementById("mealGridContainer");
      if (grid) {
        grid.innerHTML = mealHTML;
        if (typeof window.syncMealPlanFromDOM === "function") {
          await window.syncMealPlanFromDOM();
        }
      }
    }

    localStorage.setItem("lastLoadedPlan", JSON.stringify(planData));
    closeLoadPlanModal();
    showToast(`✅ "${planData.planName || planData.name || "Meal Plan"}" loaded`, "success");
  } catch (err) {
    console.error("Load failed:", err);
    showToast("⚠️ Couldn't load plan", "warn");
  }
}

async function openLoadPlanModal() {
  if (!loadPlanModal || !loadPlanList) return;
  loadPlanList.innerHTML = '<p class="modal-empty">Loading saved plans…</p>';
  loadPlanModal.hidden = false;

  try {
    const res = await fetch("/api/planner/list");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const plans = await res.json();

    loadPlanList.innerHTML = "";
    if (!plans.length) {
      loadPlanList.innerHTML = '<p class="modal-empty">No saved plans yet. Click "Save Planner" to create one.</p>';
      return;
    }

    plans.forEach(p => {
      const row = document.createElement("div");
      row.className = "saved-plan-row";

      const info = document.createElement("div");
      info.className = "saved-plan-info";

      const title = document.createElement("strong");
      title.textContent = p.name || `Plan #${p.id}`;

      const date = document.createElement("span");
      date.className = "saved-plan-date";
      date.textContent = (p.created || "").slice(0, 16);

      info.appendChild(title);
      info.appendChild(date);

      const actions = document.createElement("div");
      actions.className = "saved-plan-actions";

      const loadOneBtn = document.createElement("button");
      loadOneBtn.type = "button";
      loadOneBtn.className = "plan-load-btn";
      loadOneBtn.textContent = "Load";
      loadOneBtn.onclick = () => applySavedPlan(p.id);

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "plan-delete-btn";
      delBtn.textContent = "🗑️";
      delBtn.title = "Delete saved plan";
      delBtn.onclick = async () => {
        if (!confirm(`Delete saved plan "${p.name}"?`)) return;
        try {
          const dres = await fetch(`/api/planner/${p.id}`, { method: "DELETE" });
          if (!dres.ok) throw new Error(await dres.text());
          row.remove();
          showToast(`🗑️ Deleted "${p.name}"`, "warn");
          if (!loadPlanList.children.length) {
            loadPlanList.innerHTML = '<p class="modal-empty">No saved plans remaining.</p>';
          }
        } catch (err) {
          console.error("Delete plan failed:", err);
          showToast("⚠️ Couldn't delete plan", "warn");
        }
      };

      actions.appendChild(loadOneBtn);
      actions.appendChild(delBtn);

      row.appendChild(info);
      row.appendChild(actions);
      loadPlanList.appendChild(row);
    });
  } catch (err) {
    console.error("Failed to list plans:", err);
    loadPlanList.innerHTML = '<p class="modal-empty">⚠️ Could not load saved plans.</p>';
  }
}

if (loadBtn) {
  loadBtn.onclick = openLoadPlanModal;
}
if (closeLoadModalBtn) {
  closeLoadModalBtn.onclick = closeLoadPlanModal;
}
if (loadPlanModal) {
  loadPlanModal.addEventListener("click", e => {
    if (e.target === loadPlanModal) closeLoadPlanModal();
  });
  document.addEventListener("keydown", e => {
    if (e.key === "Escape" && !loadPlanModal.hidden) closeLoadPlanModal();
  });
}





/* ===============================
   9. Copy / Share current shopping list
   =============================== */
if (generateBtn) {
  generateBtn.onclick = () => {
    const lines = [];
    categories.forEach(cat => {
      const catItems = items.filter(i => i.category === cat && i.active === true);
      if (!catItems.length) return;

      lines.push(`${cat.toUpperCase()}:`);
      catItems.forEach(i => {
        const symbol = i.crossed ? "✗" : "•";
        const name = i.amount ? `${i.name} (${i.amount})` : i.name;
        lines.push(`${symbol} ${name}`);
      });
      lines.push(""); // blank line between categories
    });

    const plainText = lines.join("\n");
    navigator.clipboard.writeText(plainText)
      .then(() => showToast("📋 Shopping list copied to clipboard"))
      .catch(() => showToast("⚠️ Copy failed", "warn"));
  };
}




/* ===============================
   10. Category detection
   =============================== */
const KEYMAP = {
  "Dairy & Eggs": [
    "milk","cheese","cream","butter","yogurt","yoghurt","egg","eggs","parmesan",
    "cheddar","mozzarella","feta","ricotta","paneer","halloumi","mascarpone","buttermilk"
  ],
  "Produce": [
    "apple","apples","banana","bananas","tomato","tomatoes","onion","onions","shallot","shallots",
    "eschallot","eschallots","pepper","peppers","chilli","chillies","chili","carrot","carrots",
    "potato","potatoes","garlic","lettuce","spinach","herb","herbs","lemon","lemons","lime","limes",
    "clementine","clementines","orange","mushroom","mushrooms","broccoli","cauliflower","cabbage",
    "celery","courgette","courgettes","celeriac","cucumber","avocado","ginger","galangal",
    "lemongrass","coriander","basil","parsley","thyme","rosemary","mint","dill","sage","spring onion",
    "salad","leaves","beans","peas","asparagus","aubergine","eggplant","butternut","squash","kale",
    "sprouts","samphire","sweet potato","radish"
  ],
  "Meat & Fish": [
    "chicken","beef","steak","lamb","ham","bacon","pork","turkey","fish","salmon","tuna",
    "sausage","sausages","mince","cod","haddock","tilapia","trout","prawn","prawns","shrimp",
    "crab","salami","chorizo","ribs","kofta","seafood"
  ],
  "Frozen": ["frozen","peas","ice","chips","sweetcorn","berries","pizza"],
  "Pantry": [
    "bread","breadcrumbs","rice","pasta","spaghetti","pappardelle","risoni","orzo","noodles","gnocchi",
    "oil","salt","black pepper","flour","spice","sugar","sauce","paste","purée","puree","tin","jar",
    "stock","broth","cereal","oats","oatmeal","lentil","lentils","chickpea","chickpeas","black bean",
    "butter beans","kidney beans","pinto","coconut milk","vinegar","honey","mustard","paprika",
    "cumin","turmeric","cinnamon","cloves","oregano","fenugreek","fennel","garam masala","curry",
    "soy","tamari","tahini","sesame","couscous","freekeh","quinoa","tortilla","wraps","pitta",
    "bagels","crackers","baking powder","bicarbonate","vanilla","cocoa","chocolate","almonds",
    "pistachio","peanuts","raisins","prunes","capers","olives","wine","passata","cornflour"
  ],
  "Snacks & Drinks": ["crisps","bar","sweet","biscuit","snack","juice","soda","cola","drink","coffee","tea"],
  "Toiletries": ["soap","toothpaste","tooth","colgate","aquafresh","shampoo","roll","tissue","toilet"],
  "Household": ["bin bag","compost","washing powder","dishwasher","softener","kitchen roll","foil"],
  "Other": []
};

function detectCategory(name) {
  const lower = name.toLowerCase();
  for (const [cat, words] of Object.entries(KEYMAP)) {
    for (const w of words) {
      const regex = new RegExp(`\\b${w}\\b`, "i"); // match whole word only
      if (regex.test(lower)) return cat;
    }
  }
  return "Other";
}

/* ===============================
   11. Toast Notifications
   =============================== */
function showToast(message, type = "info") {
  const container = document.getElementById("toastContainer");
  if (!container) return;

  const toast = document.createElement("div");
  toast.className = `toast ${type}`;
  toast.textContent = message;

  container.appendChild(toast);

  // fade out
  setTimeout(() => {
    toast.style.opacity = "0";
    toast.style.transform = "translateY(10px)";
  }, 2200);

  // remove from DOM
  setTimeout(() => toast.remove(), 3000);
}

// === SAVE PLANNER SNAPSHOT ===
async function maybeSavePlanner() {
  const confirmSave = confirm("Would you like to save this meal plan for later?");
  if (!confirmSave) return;

  const snapshot = collectPlannerSnapshot();

  try {
    const response = await fetch("/api/planner/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ plan: snapshot, name: snapshot.planName })
    });
    const result = await response.json();

    if (result.status === "ok") {
      showToast(`Meal Plan Saved (${result.name})`, "success");
    } else {
      showToast("Error saving meal plan", "error");
    }
  } catch (err) {
    console.error("Save failed:", err);
    showToast("Network error saving plan", "error");
  }
}

/* ===============================
   SNAPSHOT COLLECTOR
   =============================== */
function collectPlannerSnapshot() {
  const gridHTML = document.getElementById("mealGridContainer")?.innerHTML || "";
  const recipes = window.SelectedRecipesStore
    ? window.SelectedRecipesStore.getCached()
    : JSON.parse(localStorage.getItem("selectedRecipes") || "[]");
  const shoppingList = items || [];

  const { cycle, startDay, gridDates } = determinePlannerCycle();

  return {
    timestamp: new Date().toISOString(),
    planName: `Week of ${gridDates[startDay]}`,
    startDay,
    cycle,
    gridDates,
    mealPlanHTML: gridHTML,
    recipes,
    shoppingList
  };
}

function determinePlannerCycle() {
  const today = new Date();
  const day = today.getDay(); // 0=Sun ... 6=Sat
  let cycle, startDay;

  if (day >= 1 && day <= 3) { // Mon–Wed → mid-week plan
    cycle = "Wed–Sun";
    startDay = "Wednesday";
  } else {
    cycle = "Sun–Wed";
    startDay = "Sunday";
  }

  const gridDates = getGridDates(startDay, today);
  return { cycle, startDay, gridDates };
}

function getGridDates(startDay, refDate) {
  const gridDays = startDay === "Sunday"
    ? ["Sunday", "Monday", "Tuesday", "Wednesday"]
    : ["Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

  const dates = {};
  let base = new Date(refDate);
  base.setDate(base.getDate() + ((7 + gridDays.indexOf(startDay) - base.getDay()) % 7));

  gridDays.forEach((day, i) => {
    const d = new Date(base);
    d.setDate(base.getDate() + i);
    dates[day] = d.toISOString().split("T")[0];
  });

  return dates;
}

/* ===============================
   Toggle Checklist Mode (persisted across refresh)
   =============================== */
const CHECKLIST_MODE_KEY = "salimaChecklistMode";
const checklistToggleBtn = document.getElementById("checklistToggleBtn");

function applyChecklistMode(enabled, notify = false) {
  document.body.classList.toggle("checklist-mode", enabled);
  localStorage.setItem(CHECKLIST_MODE_KEY, enabled ? "1" : "0");
  if (checklistToggleBtn) {
    checklistToggleBtn.textContent = enabled ? "📋 Back to Planner" : "🗒️ Checklist Mode";
  }
  if (enabled && ingredientInput && document.activeElement === ingredientInput) {
    ingredientInput.blur();
  }
  if (notify) {
    showToast(enabled ? "🛒 Checklist Mode enabled" : "📋 Planner restored");
  }
}

if (checklistToggleBtn) {
  checklistToggleBtn.onclick = () => {
    const enabled = !document.body.classList.contains("checklist-mode");
    applyChecklistMode(enabled, true);
  };
}


/* ===============================
   12. Shop on Dunnes Stepper (Demo)
   =============================== */
const dunnesShopBtn = document.getElementById("dunnesShopBtn");
const dunnesBar = document.getElementById("dunnesBar");
const dunnesProgress = document.getElementById("dunnesProgress");
const dunnesCurrentItem = document.getElementById("dunnesCurrentItem");
const dunnesOpenBtn = document.getElementById("dunnesOpenBtn");
const dunnesNextDoneBtn = document.getElementById("dunnesNextDoneBtn");
const dunnesSkipBtn = document.getElementById("dunnesSkipBtn");
const dunnesCloseBtn = document.getElementById("dunnesCloseBtn");

let dunnesIndex = 0;
let dunnesWin = null;

function getUncrossedItems() {
  return items.filter(i => i.active === true && !i.crossed);
}

function openDunnesSearch(itemName) {
  const url = `https://www.dunnesstoresgrocery.com/results?q=${encodeURIComponent(itemName)}`;
  // Reuse existing Dunnes window if still open
  if (dunnesWin && !dunnesWin.closed) {
    try {
      dunnesWin.location.href = url;
      dunnesWin.focus();
      return;
    } catch (err) {
      // Cross-origin fallback: reuse by name WITHOUT features string
      dunnesWin = window.open(url, "dunnesShopWindow");
      if (dunnesWin) dunnesWin.focus();
      return;
    }
  }
  // First open: separate window on the right half of the screen
  const w = Math.min(960, Math.round(window.screen.availWidth * 0.55));
  const h = Math.round(window.screen.availHeight * 0.92);
  const left = Math.max(0, window.screen.availWidth - w);
  const features = `width=${w},height=${h},left=${left},top=30,resizable=yes,scrollbars=yes`;
  dunnesWin = window.open(url, "dunnesShopWindow", features);
  if (dunnesWin) dunnesWin.focus();
}

function renderDunnesBar(autoOpen = false) {
  if (!dunnesBar) return;
  const remaining = getUncrossedItems();
  if (!remaining.length) {
    dunnesProgress.textContent = "🎉 All done!";
    dunnesCurrentItem.textContent = "Every item on your list is crossed off.";
    if (dunnesOpenBtn) dunnesOpenBtn.disabled = true;
    if (dunnesNextDoneBtn) dunnesNextDoneBtn.disabled = true;
    if (dunnesSkipBtn) dunnesSkipBtn.disabled = true;
    return;
  }
  if (dunnesIndex >= remaining.length) dunnesIndex = 0;
  const cur = remaining[dunnesIndex];
  const amtText = cur.amount && cur.amount.trim() ? ` (${cur.amount.trim()})` : "";
  dunnesProgress.textContent = `Item ${dunnesIndex + 1} of ${remaining.length} · ${cur.category || "Other"}`;
  dunnesCurrentItem.textContent = `${cur.name}${amtText}`;
  if (dunnesOpenBtn) dunnesOpenBtn.disabled = false;
  if (dunnesNextDoneBtn) dunnesNextDoneBtn.disabled = false;
  if (dunnesSkipBtn) dunnesSkipBtn.disabled = false;

  // Highlight current item on the grid
  document.querySelectorAll(".item-row.dunnes-active").forEach(el => el.classList.remove("dunnes-active"));
  const rowEl = document.querySelector(`.item-row[data-id="${cur.id}"]`);
  if (rowEl) {
    rowEl.classList.add("dunnes-active");
    rowEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  if (autoOpen) openDunnesSearch(cur.name);
}

if (dunnesShopBtn && dunnesBar) {
  dunnesShopBtn.onclick = () => {
    const opening = dunnesBar.hidden;
    dunnesBar.hidden = !opening;
    if (opening) {
      dunnesIndex = 0;
      renderDunnesBar(false);
    } else {
      document.querySelectorAll(".item-row.dunnes-active").forEach(el => el.classList.remove("dunnes-active"));
    }
  };
}

if (dunnesOpenBtn) {
  dunnesOpenBtn.onclick = () => {
    const remaining = getUncrossedItems();
    const cur = remaining[dunnesIndex];
    if (cur) openDunnesSearch(cur.name);
  };
}

if (dunnesNextDoneBtn) {
  dunnesNextDoneBtn.onclick = () => {
    const remaining = getUncrossedItems();
    const cur = remaining[dunnesIndex];
    if (!cur) return;

    // Mark current crossed & determine next item SYNCHRONOUSLY so Brave keeps the user-gesture token
    cur.crossed = true;
    const nextRemaining = getUncrossedItems();
    if (dunnesIndex >= nextRemaining.length) dunnesIndex = 0;
    const nextItem = nextRemaining[dunnesIndex];
    if (nextItem) {
      openDunnesSearch(nextItem.name);
    }

    renderShoppingList();
    renderDunnesBar(false);

    // Persist crossed state in the background
    pendingWrites++;
    fetch(`/api/shopping_list/${cur.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ crossed: true })
    })
      .catch(err => console.error("Failed to mark crossed:", err))
      .finally(() => {
        pendingWrites = Math.max(0, pendingWrites - 1);
      });
  };
}

if (dunnesSkipBtn) {
  dunnesSkipBtn.onclick = () => {
    const remaining = getUncrossedItems();
    if (!remaining.length) return;
    dunnesIndex = (dunnesIndex + 1) % remaining.length;
    renderDunnesBar(true);
  };
}

if (dunnesCloseBtn && dunnesBar) {
  dunnesCloseBtn.onclick = () => {
    dunnesBar.hidden = true;
    document.querySelectorAll(".item-row.dunnes-active").forEach(el => el.classList.remove("dunnes-active"));
  };
}

/* ===============================
   13. Init + Lightweight Auto-Sync
   =============================== */
document.addEventListener("DOMContentLoaded", () => {
  // Restore persisted Checklist Mode (or ?mode=checklist)
  const urlMode = new URLSearchParams(window.location.search).get("mode");
  const wantChecklist = urlMode === "checklist" || localStorage.getItem(CHECKLIST_MODE_KEY) === "1";
  applyChecklistMode(wantChecklist, false);

  loadShoppingList();

  const wakeBtn = document.getElementById("wakeLockBtn");
  if (wakeBtn && typeof window.setupWakeLockButton === "function") {
    window.setupWakeLockButton(wakeBtn);
  }

  // Gentle auto-sync every 8s while tab is visible + instant sync on return
  setInterval(syncShoppingListIfChanged, 8000);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      syncShoppingListIfChanged();
      if (typeof loadSelectedRecipes === "function") {
        loadSelectedRecipes(true);
      }
    }
  });
});
