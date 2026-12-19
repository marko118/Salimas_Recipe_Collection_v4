// === Planner v3 — Recipes in Planner (Interactive) ===
console.log("planner_recipes.js loaded");

const container = document.getElementById("recipesContainer");
const EXCLUDE_KEY = "salimaPlannerV3_excluded";  // shared with planner_v3.js

// --- Helpers to persist exclusions ---
function loadExcluded() {
  try { return JSON.parse(localStorage.getItem(EXCLUDE_KEY)) || {}; }
  catch { return {}; }
}
function saveExcluded(obj) {
  localStorage.setItem(EXCLUDE_KEY, JSON.stringify(obj));
}

// --- Load selected recipes from shared Raspberry Pi database ---
async function loadSelectedRecipes(force = false) {
  if (!container) return;
  try {
    const stored = window.SelectedRecipesStore
      ? await window.SelectedRecipesStore.load(force)
      : JSON.parse(localStorage.getItem("selectedRecipes") || "[]");

    if (!stored.length) {
      container.innerHTML = "<p>No recipes selected yet.</p>";
      return;
    }

    const ids = stored.map(r => (r.id ? r.id : r)).filter(Boolean);
    const resp = await fetch(`/api/selected?ids=${ids.join(",")}`, { cache: "no-store" });
    const json = await resp.json();
    if (!json.meals || !json.meals.length) {
      container.innerHTML = "<p>No recipe data available.</p>";
      return;
    }
    renderRecipes(json.meals);
  } catch (err) {
    console.error("Error loading recipes:", err);
    container.innerHTML = "<p>Error loading recipes.</p>";
  }
}

function escapeHTML(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// --- Render recipes with links, close buttons, and drag support ---
function renderRecipes(meals) {
  const excluded = loadExcluded();

  container.innerHTML = meals
    .map(meal => {
      const entries = (meal.shopping_ingredients && meal.shopping_ingredients.length)
        ? meal.shopping_ingredients
        : (meal.ingredients || []).map(i => ({ raw: i, item: i, amount: "", skip_default: false }));

      const list = entries
        .map(entry => {
          const item = entry.item || entry.raw || "";
          const amt = entry.amount || "";
          const raw = entry.raw || item;
          const key = `${meal.id}:${item}`;
          const checked = entry.skip_default ? (excluded[key] === false) : !excluded[key];
          const safeItem = escapeHTML(item);
          const safeAmt = escapeHTML(amt);
          const safeRaw = escapeHTML(raw);
          const amtBadge = safeAmt ? ` <span class="ing-amt-chip">${safeAmt}</span>` : "";
          return `
            <li title="${safeRaw}">
              <input type="checkbox" data-meal="${escapeHTML(meal.id)}" data-ing="${safeItem}" data-amt="${safeAmt}" ${checked ? "checked" : ""}>
              <span class="ing-label">${safeItem}</span>${amtBadge}
            </li>
          `;
        })
        .join("");

      // --- Build recipe title and external link ---
      const externalLink = escapeHTML(meal.url || meal.recipe_link || `/recipe/${meal.id}`);
      const safeName = escapeHTML(meal.name);
      const safeId = escapeHTML(meal.id);
      const safeServings = escapeHTML(meal.servings || "");
      const servingsBadge = safeServings ? ` <span class="planner-servings-badge">${safeServings}</span>` : "";
      const titleHTML = `
        <a href="${externalLink}" target="_blank" rel="noopener noreferrer" class="link-icon" title="Open recipe source">🔗</a>
        <a href="/recipe/${safeId}" class="recipe-title" title="View recipe details">${safeName}</a>${servingsBadge}
      `;

      return `
        <div class="recipe-card" draggable="true" data-id="${safeId}" data-recipe="${safeName}">
          <div class="recipe-header">
            <h4>${titleHTML}</h4>
            <button class="remove-recipe" data-id="${safeId}" title="Remove from planner">✖</button>
          </div>
          <ul>${list}</ul>
        </div>
      `;
    })
    .join("");

  attachRecipeHandlers();

  // --- Enable drag start for cards ---
  container.querySelectorAll(".recipe-card").forEach(card => {
    card.addEventListener("dragstart", e => {
      e.dataTransfer.setData("text/plain", card.dataset.recipe);
      e.dataTransfer.effectAllowed = "copy";
      card.classList.add("dragging");
    });
    card.addEventListener("dragend", () => card.classList.remove("dragging"));
  });

  // --- Handle remove button (synced to Raspberry Pi) ---
  container.querySelectorAll(".remove-recipe").forEach(btn => {
    btn.onclick = async () => {
      const id = btn.dataset.id;
      if (window.SelectedRecipesStore) {
        await window.SelectedRecipesStore.remove(id);
      } else {
        let stored = JSON.parse(localStorage.getItem("selectedRecipes") || "[]");
        stored = stored.filter(r => String(r.id ?? r) !== String(id));
        localStorage.setItem("selectedRecipes", JSON.stringify(stored));
        if (window.updateMealCount) window.updateMealCount();
      }
      btn.closest(".recipe-card").remove();
      if (!container.querySelector(".recipe-card")) {
        container.innerHTML = "<p>No recipes selected yet.</p>";
      }
      showToast("❌ Recipe removed from planner", "warn");
    };
  });
}


// --- Checkbox handler updates localStorage exclusions ---
function attachRecipeHandlers() {
  const excluded = loadExcluded();
  container.querySelectorAll("input[type='checkbox']").forEach(box => {
    box.onchange = () => {
      const key = `${box.dataset.meal}:${box.dataset.ing}`;
      if (box.checked) {
        delete excluded[key];
      } else {
        excluded[key] = true;
      }
      saveExcluded(excluded);
    };
  });
}

// --- Attach Add-to-List handler once (outside renderRecipes so listeners don't stack) ---
const addToListBtn = document.getElementById("importFromRecipesBtn");
if (addToListBtn) {
  addToListBtn.addEventListener("click", async () => {
    const checkedBoxes = document.querySelectorAll(
      "#recipesContainer input[type='checkbox']:checked"
    );

    if (!checkedBoxes.length) {
      showToast("No ingredients selected.");
      return;
    }

    let addedCount = 0;

    for (const box of checkedBoxes) {
      const ingredientName = (box.dataset.ing || "").trim();
      const ingredientAmt = (box.dataset.amt || "").trim();
      if (!ingredientName) continue;

      // 🧠 Detect category but send null for "Other" so backend keeps stored one
      let cat = detectCategory(ingredientName);
      if (!cat || cat === "Other") cat = null;

      await addNewItem(ingredientName, cat, ingredientAmt);
      addedCount++;

      // Visual feedback
      box.checked = false;
      box.disabled = true;
      box.style.opacity = "0.5";
    }

    showToast(`✅ Added ${addedCount} ingredients to shopping list.`);
  });
}

// --- Initial load ---
if (container) loadSelectedRecipes();
