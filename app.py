from collections import Counter
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sqlite3

from flask import Flask, abort, g, jsonify, redirect, render_template, request, url_for

BASE_DIR = Path(__file__).resolve().parent
TAGS_PATH = BASE_DIR / "tags.json"
DB_PATH = Path(os.environ.get("RECIPE_DB_PATH", BASE_DIR / "recipes_v2.db"))
DATABASE = str(DB_PATH)


def load_tags_json():
    if TAGS_PATH.exists():
        try:
            with TAGS_PATH.open("r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"⚠️ Error loading tags.json: {e}")
    return {}


def save_tags_json(data: dict):
    with TAGS_PATH.open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


app = Flask(__name__)


def _connect_db():
    conn = sqlite3.connect(DATABASE, timeout=10.0)
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def get_db():
    db = getattr(g, "_database", None)
    if db is None:
        db = g._database = _connect_db()
        db.row_factory = sqlite3.Row
    return db


@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, "_database", None)
    if db is not None:
        db.close()


def query_db(query, args=(), one=False):
    cur = get_db().execute(query, args)
    rv = cur.fetchall()
    cur.close()
    return (rv[0] if rv else None) if one else rv


# ---------------------------
# Database helpers
# ---------------------------
@contextmanager
def get_conn():
    """Open a SQLite connection, commit on success, rollback on error, and always close."""
    conn = _connect_db()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def parse_recipe_ingredients(ing_text: str) -> list[str]:
    """Parse stored ingredients (JSON array, newline-separated, or legacy comma-separated)."""
    if not ing_text:
        return []
    raw = ing_text.strip()
    if raw.startswith("["):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, str):
                parsed = json.loads(parsed)
            if isinstance(parsed, list):
                return [str(i).strip() for i in parsed if str(i).strip()]
            return [str(parsed).strip()] if str(parsed).strip() else []
        except Exception:
            cleaned = raw.replace("[", "").replace("]", "").replace('"', "")
            parts = cleaned.splitlines() if ("\n" in cleaned or "\r" in cleaned) else cleaned.split(",")
            return [i.strip() for i in parts if i.strip()]

    # Preserve commas inside multiline ingredients (e.g. "1 onion, finely sliced")
    if "\n" in raw or "\r" in raw:
        return [i.strip() for i in raw.splitlines() if i.strip()]
    return [i.strip() for i in raw.split(",") if i.strip()]

# === JSON field helpers ===
import json

def parse_json_field(value):
    """Return a Python list from a JSON string, or empty list."""
    if not value:
        return []
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return []

def to_json(value):
    """Ensure Python lists are safely stored as JSON strings."""
    if isinstance(value, list):
        return json.dumps(value)
    return value or "[]"


def init_db():
    """Ensure all required tables, columns, and WAL journal mode exist."""
    with get_conn() as conn:
        c = conn.cursor()
        try:
            c.execute("PRAGMA journal_mode = WAL")
        except Exception as e:
            print(f"⚠️ Could not enable WAL mode: {e}")

        # --- recipes table ---
        c.execute("""
            CREATE TABLE IF NOT EXISTS recipes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                ingredients TEXT,
                method TEXT
            )
        """)
        c.execute("PRAGMA table_info(recipes)")
        cols = [r[1] for r in c.fetchall()]
        for col, ddl in [
            ("method", "ALTER TABLE recipes ADD COLUMN method TEXT"),
            ("image_url", "ALTER TABLE recipes ADD COLUMN image_url TEXT"),
            ("tags", "ALTER TABLE recipes ADD COLUMN tags TEXT"),
            ("linked_recipe", "ALTER TABLE recipes ADD COLUMN linked_recipe TEXT"),
            ("notes", "ALTER TABLE recipes ADD COLUMN notes TEXT"),
            ("created_at", "ALTER TABLE recipes ADD COLUMN created_at DATETIME"),
            ("updated_at", "ALTER TABLE recipes ADD COLUMN updated_at DATETIME"),
        ]:
            if col not in cols:
                try:
                    c.execute(ddl)
                    conn.commit()
                except Exception as e:
                    print(f"⚠️ Skipped adding {col}: {e}")

        # --- meal_plan table ---
        c.execute("""
            CREATE TABLE IF NOT EXISTS meal_plan (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                slot TEXT,
                recipe TEXT,
                link TEXT,
                updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()
        c.execute("""
            CREATE TABLE IF NOT EXISTS shopping_list (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT,
                amount TEXT,
                checked INTEGER DEFAULT 1,
                crossed INTEGER DEFAULT 0,
                active INTEGER DEFAULT 1,
                updated_at TIMESTAMP
            )
        """)
        conn.commit()

        # --- Patch older shopping_list schemas ---
        c.execute("PRAGMA table_info(shopping_list)")
        cols = [r[1] for r in c.fetchall()]
        for col, ddl in [
            ("amount", "ALTER TABLE shopping_list ADD COLUMN amount TEXT"),
            ("crossed", "ALTER TABLE shopping_list ADD COLUMN crossed INTEGER DEFAULT 0"),
            ("active", "ALTER TABLE shopping_list ADD COLUMN active INTEGER DEFAULT 1"),
            ("updated_at", "ALTER TABLE shopping_list ADD COLUMN updated_at TIMESTAMP"),
        ]:
            if col not in cols:
                try:
                    c.execute(ddl)
                    conn.commit()
                    if col == "updated_at":
                        c.execute("UPDATE shopping_list SET updated_at = CURRENT_TIMESTAMP")
                        conn.commit()
                except Exception as e:
                    print(f"⚠️ Skipped adding {col}: {e}")




def update_recipe(recipe_id, name, ingredients, method, image_url, tags, linked_recipe, notes):
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("""
            UPDATE recipes
            SET
                name = ?,
                ingredients = ?,
                method = ?,
                image_url = ?,
                tags = ?,
                linked_recipe = ?,
                notes = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (name, ingredients, method, image_url, tags, linked_recipe, notes, recipe_id))
        conn.commit()




def get_recipe(recipe_id: int):
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("""
            SELECT id, name, ingredients, method, tags,
                   category, source, linked_recipe, image_url, notes,
                   created_at, updated_at
            FROM recipes
            WHERE id = ?
        """, (recipe_id,))
        row = c.fetchone()
        return row

def delete_recipe(recipe_id: int):
    """Delete a recipe by ID."""
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
        conn.commit()


def add_recipe_to_db(name, ingredients, method, image_url, tags, linked_recipe="", notes=""):
    with get_conn() as conn:
        c = conn.cursor()
        c.execute(
            """
            INSERT INTO recipes (name, ingredients, method, image_url, tags, linked_recipe, notes, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (name, ingredients, method, image_url, tags, linked_recipe, notes),
        )
        conn.commit()
        return c.lastrowid

# ---------------------------
# Ingredient parsing helpers
# ---------------------------
FRACTION_MAP = {
    "½": "1/2", "¼": "1/4", "¾": "3/4",
    "⅓": "1/3", "⅔": "2/3",
    "⅛": "1/8", "⅜": "3/8", "⅝": "5/8", "⅞": "7/8",
}

UNITS = {
    "g","kg","mg","ml","l","tbsp","tsp","cup","cups","oz","fl oz","lb","lbs","pound","pounds",
    "clove","cloves","slice","slices","can","cans","tin","tins","pack","packs"
}

def _normalize_fractions(s: str) -> str:
    for sym, ascii_frac in FRACTION_MAP.items():
        s = s.replace(sym, ascii_frac)
    return s

def parse_ingredient_line(line: str):
    """
    Parse lines like:
      '200 g penne'
      '1 1/2 cups milk'
      '2 cloves garlic, crushed'
      'penne'          (no amount)
    Returns dict: {amount, unit, item, note}
    """
    original = line.strip()
    if not original:
        return None
    s = _normalize_fractions(original)

    # Try to capture amount (number or fraction), optional unit, then item
    # amount can be: 200 | 1/2 | 1 1/2 | 0.5
    m = re.match(
        r"""^\s*
        (?P<amount>(\d+(?:\.\d+)?)|(\d+\s+\d+/\d+)|(\d+/\d+))?
        \s*
        (?P<unit>[a-zA-Z]+(?:\s*oz)?)?
        \s*
        (?P<rest>.+?)
        \s*$""",
        s, re.VERBOSE
    )

    amount = unit = item = note = ""

    if m:
        amount = (m.group("amount") or "").strip()
        unit = (m.group("unit") or "").strip().lower()
        rest = (m.group("rest") or "").strip()
        # If unit isn't a known unit and we have an amount, maybe unit actually part of item
        if unit and unit not in UNITS and amount:
            rest = (unit + " " + rest).strip()
            unit = ""
        # Split item vs note on comma
        parts = [p.strip() for p in rest.split(",", 1)]
        item = parts[0]
        if len(parts) == 2:
            note = parts[1]
    else:
        item = original  # fallback

    return {"amount": amount, "unit": unit, "item": item, "note": note}

def parse_ingredients_block(block: str):
    """Split on newlines, parse each non-empty line."""
    lines = (block or "").splitlines()
    parsed = []
    for ln in lines:
        p = parse_ingredient_line(ln)
        if p:
            parsed.append(p)
    return parsed

# ---------------------------
# Search helpers
# ---------------------------
def _normalize(s: str) -> str:
    """Lowercase, keep letters/numbers, collapse whitespace."""
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _tokenize(s: str) -> list[str]:
    """Normalized word list for prefix/substring checks."""
    t = _normalize(s)
    return t.split() if t else []


def lexical_hit(query: str, name: str, ingredients: str, method: str) -> bool:
    """Lexical partial matching across NAME + INGREDIENTS + METHOD."""
    q = _normalize(query)
    text = " ".join([_normalize(name), _normalize(ingredients), _normalize(method)]).strip()

    if not q or not text:
        return False

    words = text.split()
    if any(w.startswith(q) for w in words):
        return True
    if q in text:
        return True
    if q.endswith("s") and q[:-1] in text:
        return True
    if q.endswith("'s") and q[:-2] in text:
        return True
    return False


def recipe_score(query: str, name: str, ingredients: str, method: str) -> float:
    """Lexical relevance score (0..1) without loading heavy NLP models."""
    return 1.0 if lexical_hit(query, name, ingredients, method) else 0.0

def get_tag_cloud():
    """Return sorted [(tag, count), ...] for all recipes, preserving canonical tag names."""
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("SELECT tags FROM recipes")
        rows = c.fetchall()

    # Map lowercase -> canonical display casing from tags.json
    canonical = {}
    for group_tags in load_tags_json().values():
        if isinstance(group_tags, list):
            for t in group_tags:
                t_clean = str(t).strip()
                if t_clean:
                    canonical[t_clean.lower()] = t_clean

    all_tags = []
    for (raw,) in rows:
        if not raw:
            continue
        raw_s = raw.strip()
        if raw_s.startswith("["):
            try:
                decoded = json.loads(raw_s)
                tags = decoded if isinstance(decoded, list) else [str(decoded)]
            except Exception:
                tags = re.split(r"[,;]", raw_s.strip("[]'\" "))
        else:
            tags = re.split(r"[,;]", raw_s)

        for t in tags:
            t_clean = str(t).strip().strip("'\"")
            if not t_clean:
                continue
            display = canonical.get(t_clean.lower(), t_clean)
            all_tags.append(display)

    counts = Counter(all_tags)
    return sorted(counts.items(), key=lambda x: x[0].lower())


# ---------------------------
# Routes
# ---------------------------

@app.route("/health")
def health():
    try:
        with get_conn() as conn:
            conn.execute("SELECT 1").fetchone()
        return jsonify({"status": "ok"}), 200
    except Exception as e:
        return jsonify({"status": "error", "detail": str(e)}), 500


@app.route("/recipes")
def recipe_list_home():
    return redirect(url_for("index"))






@app.route("/recipe/<int:recipe_id>")
def recipe_detail(recipe_id):
    row = get_recipe(recipe_id)
    if not row:
        abort(404)

    (
        rid, name, ingredients, method, tags,
        category, source, linked_recipe, image_url, notes,
        created_at, updated_at
    ) = row

    ingredients_parsed = parse_recipe_ingredients(ingredients)

    return render_template(
        "recipe_detail.html",
        id=rid,
        name=name,
        ingredients=ingredients_parsed,
        raw_ingredients=ingredients or "",
        method=method or "",
        image_url=image_url or "",
        tags=tags or "",
        linked_recipe=linked_recipe or "",
        notes=notes or ""
    )




@app.route("/add", methods=["GET", "POST"])
def add_recipe():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        ingredients = request.form.get("ingredients", "").strip()
        method = request.form.get("method", "").strip()
        image_url = request.form.get("image_url", "").strip()
        linked_recipe = request.form.get("linked_recipe", "").strip()
        notes = request.form.get("notes", "").strip()
        # gather tags from checkboxes + free text (deduplicated)
        chosen = request.form.getlist("tags")
        extras = request.form.get("extra_tags", "").strip()
        if extras:
            chosen.extend([t.strip() for t in extras.split(",") if t.strip()])
        deduped = []
        seen = set()
        for t in chosen:
            t_clean = t.strip()
            if t_clean and t_clean.lower() not in seen:
                deduped.append(t_clean)
                seen.add(t_clean.lower())
        tags = ",".join(deduped)

        if name:
            new_id = add_recipe_to_db(name, ingredients, method, image_url, tags, linked_recipe, notes)
            return redirect(url_for("recipe_detail", recipe_id=new_id))


    # ✅ This part runs when we need to show the form (GET request)
    tags_dict = load_tags_json()
    return render_template(
        "add.html",
        tags_dict=tags_dict
    )



@app.route("/edit/<int:recipe_id>", methods=["GET", "POST"])
def edit_recipe(recipe_id):
    row = get_recipe(recipe_id)
    if not row:
        abort(404)

    # Unpack all fields (in your DB order)
    (
        rid, name, ingredients, method, tags,
        category, source, linked_recipe, image_url,
        notes, created_at, updated_at
    ) = row

    # --- Handle save (POST) ---
    if request.method == "POST":
        name = request.form["name"]
        ingredients = request.form["ingredients"]
        method = request.form["method"]
        image_url = request.form.get("image_url", "")
        chosen = request.form.getlist("tags")
        deduped = []
        seen = set()
        for t in chosen:
            t_clean = t.strip()
            if t_clean and t_clean.lower() not in seen:
                deduped.append(t_clean)
                seen.add(t_clean.lower())
        tags = ",".join(deduped)
        linked_recipe = request.form.get("linked_recipe", "")
        notes = request.form.get("notes", "")

        update_recipe(
            recipe_id,
            name,
            ingredients,
            method,
            image_url,
            tags,
            linked_recipe,
            notes
        )
        return redirect(url_for("recipe_detail", recipe_id=recipe_id, saved="1"))

    # --- When page is loaded normally (GET) ---
    tags_dict = load_tags_json()  # load all groups from tags.json dynamically

    return render_template(
    "edit.html",
    id=rid,
    name=name,
    ingredients=ingredients or "",
    method=method or "",
    image_url=image_url or "",
    tags=tags or "",
    linked_recipe=linked_recipe or "",
    notes=notes or "",
    tags_dict=tags_dict
)





@app.route("/delete/<int:recipe_id>", methods=["POST"])
def delete_recipe_route(recipe_id):
    delete_recipe(recipe_id)
    return redirect(url_for("index"))



@app.route("/admin/tags", methods=["GET", "POST"])
def admin_tags():
    tags_dict = load_tags_json()

    if request.method == "POST":
        new_data = {}

        # Each group is a textarea like group_Ingredients, group_Quick_Access, etc.
        for key, val in request.form.items():
            if key.startswith("group_"):
                group_name = key[len("group_"):].replace("_", " ")
                items = [t.strip() for t in val.replace(",", "\n").splitlines() if t.strip()]
                new_data[group_name] = list(dict.fromkeys(items))

        # ✅ Handle creation of an entirely new tag group
        new_group = request.form.get("new_group_name", "").strip()
        if new_group and new_group not in new_data:
            new_data[new_group] = []

        save_tags_json(new_data)
        return redirect(url_for("admin_tags"))

    # --- GET: display all existing groups ---
    return render_template("admin_tags.html", tags_dict=tags_dict)


@app.route("/")
def index():
    with get_conn() as conn:
        c = conn.cursor()
        default_tag = None
        # Show all recipes, newest first
        c.execute("SELECT id, name, ingredients FROM recipes ORDER BY id DESC")
        recipes = c.fetchall()

        # Load tag counts for the tag cloud
        tag_cloud = get_tag_cloud()

    # ✅ Load Quick Access tags from tags.json
    quick_access = load_tags_json().get("Quick Access", [])

    return render_template(
        "index.html",
        recipes=recipes,
        tag_cloud=tag_cloud,
        default_tag=default_tag,
        quick_access=quick_access
    )


@app.route("/search")
def search():
    q = request.args.get("q", "").strip()
    tag = request.args.get("tag", "").strip()
    results = []

    with get_conn() as conn:
        c = conn.cursor()
        # Decide what to filter by
        if q:
            c.execute("""
                SELECT id, name, ingredients, tags
                FROM recipes
                WHERE name LIKE ? OR ingredients LIKE ? OR tags LIKE ?
                ORDER BY name
            """, (f"%{q}%", f"%{q}%", f"%{q}%"))
        elif tag:
            c.execute("""
                SELECT id, name, ingredients, tags
                FROM recipes
                WHERE tags LIKE ?
                ORDER BY name
            """, (f"%{tag}%",))
        else:
            c.execute("SELECT id, name, ingredients, tags FROM recipes ORDER BY name")
        results = c.fetchall()

        # For the tag cloud on search pages
        tag_cloud = get_tag_cloud()

    # ✅ Load Quick Access tags (so they persist after search)
    quick_access = load_tags_json().get("Quick Access", [])

    return render_template(
        "index.html",
        recipes=results,
        tag_cloud=tag_cloud,
        default_tag=tag or q or "Results",
        quick_access=quick_access
    )


@app.route("/planner")
def planner():
    return render_template("planner.html")


# ============================================================
#  🧠 Auto-suggest for ingredient input (prefix-biased)
# ============================================================
@app.route("/api/shopping_list/suggestions")
def api_shopping_list_suggestions():
    """Return distinct item names that begin with (or contain) the query."""
    q = request.args.get("q", "").strip().lower()

    with get_conn() as conn:
        c = conn.cursor()
        if q:
            # 1️⃣ Names that start with query (highest priority)
            c.execute("""
                SELECT DISTINCT name
                  FROM shopping_list
                 WHERE LOWER(name) LIKE ?
                 ORDER BY name
                 LIMIT 10
            """, (f"{q}%",))
            start_matches = [r[0] for r in c.fetchall()]

            # 2️⃣ Names that contain query (secondary)
            remaining_slots = max(0, 10 - len(start_matches))
            contain_matches = []
            if remaining_slots > 0:
                c.execute("""
                    SELECT DISTINCT name
                      FROM shopping_list
                     WHERE LOWER(name) LIKE ?
                       AND LOWER(name) NOT LIKE ?
                     ORDER BY name
                     LIMIT ?
                """, (f"%{q}%", f"{q}%", remaining_slots))
                contain_matches = [r[0] for r in c.fetchall()]

            names = start_matches + contain_matches

        else:
            # Default: first few active names alphabetically
            c.execute("""
                SELECT DISTINCT name
                  FROM shopping_list
                 WHERE active = 1
                 ORDER BY name
                 LIMIT 10
            """)
            names = [r[0] for r in c.fetchall()]

    return jsonify(names)




@app.route("/api/selected")
def api_selected():
    """Return recipe info + ingredients for given IDs (used by planner_v3)."""
    import json

    ids = request.args.get("ids", "")
    if not ids:
        return {"meals": []}

    id_list = [i for i in ids.split(",") if i.isdigit()]
    if not id_list:
        return {"meals": []}

    with get_conn() as conn:
        c = conn.cursor()
        q = f"SELECT id, name, ingredients, linked_recipe FROM recipes WHERE id IN ({','.join(['?'] * len(id_list))})"
        c.execute(q, id_list)
        rows = c.fetchall()

    meals = []
    for rid, name, ing_text, linked_recipe in rows:
        ingredients = parse_recipe_ingredients(ing_text)

        # ✅ Prefer external link if available
        if linked_recipe and linked_recipe.startswith("http"):
            recipe_url = linked_recipe
        else:
            recipe_url = url_for("recipe_detail", recipe_id=rid)

        meals.append({
            "id": rid,
            "name": name,
            "url": recipe_url,
            "ingredients": ingredients
        })

    return {"meals": meals}

# === Shared Shopping List API ===

# @app.route("/api/shopping_list", methods=["GET"])
# def api_get_shopping_list():
#     rows = query_db(
#         "SELECT category, name, checked, note FROM shopping_list ORDER BY category, name;"
#     )
#     return jsonify([dict(r) for r in rows])
#
# @app.route("/api/shopping_list", methods=["POST"])
# def api_save_shopping_list():
#     data = request.get_json(force=True)
#     if not isinstance(data, list):
#         return jsonify({"error": "Invalid data"}), 400
#     if not data:
#         return jsonify({"error": "Empty list received; nothing saved."}), 400
#     db = get_db()
#     for item in data:
#         db.execute(
#             """
#             INSERT INTO shopping_list (category, name, checked, note)
#             VALUES (?, ?, ?, ?)
#             ON CONFLICT(category, name) DO UPDATE SET
#               checked = excluded.checked,
#               note = excluded.note;
#             """,
#             (
#                 item.get("category", ""),
#                 item.get("name", ""),
#                 int(item.get("checked", False)),
#                 item.get("note", ""),
#             ),
#         )
#     db.commit()
#     return jsonify({"ok": True})


# === Shared Meal Plan API ===

@app.route("/api/meal_plan", methods=["GET"])
def api_get_meal_plan():
    with get_conn() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT slot, recipe, link FROM meal_plan ORDER BY id;").fetchall()
    return jsonify([dict(r) for r in rows])

@app.route("/api/meal_plan", methods=["POST"])
def api_save_meal_plan():
    data = request.get_json(force=True)
    if not isinstance(data, list):
        return jsonify({"error": "Invalid data"}), 400

    with get_conn() as conn:
        conn.execute("DELETE FROM meal_plan;")
        for slot in data:
            slot_key = str(slot.get("slot", "")).strip()
            recipe_val = str(slot.get("recipe", "")).strip()
            link_val = str(slot.get("link", "")).strip()
            if not slot_key:
                continue
            conn.execute(
                "INSERT INTO meal_plan (slot, recipe, link, updated) VALUES (?, ?, ?, CURRENT_TIMESTAMP)",
                (slot_key, recipe_val, link_val),
            )
    return jsonify({"ok": True})

# === DAKboard-compatible Meal Plan Feed ===
@app.route("/feed/mealplan")
def feed_mealplan():
    with get_conn() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT slot, recipe FROM meal_plan ORDER BY id;").fetchall()
    visible = [r for r in rows if not str(r["slot"] or "").startswith("_") and (r["recipe"] or "").strip()]
    if not visible:
        return "No meal plan found.", 200, {"Content-Type": "text/plain; charset=utf-8"}

    lines = []
    for r in visible:
        parts = r["slot"].split("_", 1)
        if len(parts) == 2:
            day, meal = parts
            lines.append(f"{day.title()} {meal.title()}: {r['recipe']}")
        else:
            lines.append(f"{r['slot'].title()}: {r['recipe']}")

    text_output = "\n".join(lines)
    return text_output, 200, {"Content-Type": "text/plain; charset=utf-8"}

# ---------------------------
# Shopping List API
# ---------------------------

from flask import jsonify

@app.route("/api/shopping_list", methods=["GET"])
def api_shopping_list_get():
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("""
            SELECT id, name, category, amount, crossed, active
            FROM shopping_list
            WHERE active = 1
            ORDER BY category, name
        """)
        rows = c.fetchall()

    items = [
        {
            "id": r[0],
            "name": r[1],
            "category": r[2] or "Other",
            "amount": r[3] or "",
            "crossed": bool(r[4]),
            "active": bool(r[5])
        }
        for r in rows
    ]
    return jsonify(items)



# ============================================================
#  🧾 Add new shopping list item (de-dupe + category memory)
# ============================================================
@app.route("/api/shopping_list", methods=["POST"])
def api_shopping_list_post():
    data = request.get_json(force=True)
    now = datetime.now().isoformat(timespec="seconds")

    # --- safer name + category extraction ---
    name = (data.get("name") or "").strip()
    category = data.get("category") or None

    if not name:
        return jsonify({"error": "Missing item name"}), 400


    now = datetime.now().isoformat(timespec="seconds")

    with get_conn() as conn:
        c = conn.cursor()

        # 🔍 Check if item already exists (case-insensitive)
        c.execute("""
            SELECT id, category, active
              FROM shopping_list
             WHERE LOWER(name) = LOWER(?)
             LIMIT 1
        """, (name,))
        existing = c.fetchone()

        if existing:
            existing_id, prev_cat, prev_active = existing

            # 🔁 Reactivate + remember category if previously set
            c.execute("""
                UPDATE shopping_list
                   SET active = 1,
                       category = COALESCE(?, category),
                       updated_at = ?
                 WHERE id = ?
            """, (category or prev_cat, now, existing_id))
            conn.commit()
            return jsonify({
                "id": existing_id,
                "name": name,
                "category": category or prev_cat
            })

        # ➕ Otherwise, insert brand new
        c.execute("""
            INSERT INTO shopping_list (name, category, active, updated_at)
            VALUES (?, ?, 1, ?)
        """, (name, category, now))
        conn.commit()
        new_id = c.lastrowid

    return jsonify({"id": new_id, "name": name, "category": category})


# ============================================================
#  🔧 Update existing shopping list item (PATCH)
# ============================================================
@app.route("/api/shopping_list/<int:item_id>", methods=["PATCH"])
def api_shopping_list_patch(item_id):
    """Update one or more fields of a shopping list item."""
    data = request.get_json(force=True)
    now = datetime.now().isoformat(timespec="seconds")

    with get_conn() as conn:
        c = conn.cursor()

        # Update whichever fields are present in the JSON body
        if "category" in data:
            c.execute("""
                UPDATE shopping_list
                   SET category = ?, updated_at = ?
                 WHERE id = ?
            """, (data["category"], now, item_id))

        if "amount" in data:
            c.execute("""
                UPDATE shopping_list
                   SET amount = ?, updated_at = ?
                 WHERE id = ?
            """, (data["amount"], now, item_id))

        if "crossed" in data:
            c.execute("""
                UPDATE shopping_list
                   SET crossed = ?, updated_at = ?
                 WHERE id = ?
            """, (int(data["crossed"]), now, item_id))

        if "active" in data:
            c.execute("""
                UPDATE shopping_list
                   SET active = ?, updated_at = ?
                 WHERE id = ?
            """, (int(data["active"]), now, item_id))

        conn.commit()

    return jsonify({"status": "ok"})


@app.route("/api/shopping_list/<int:item_id>", methods=["DELETE"])
def api_shopping_list_delete(item_id):
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("DELETE FROM shopping_list WHERE id = ?", (item_id,))
        conn.commit()
    return jsonify({"status": "deleted"})


@app.route("/api/shopping_list/clear", methods=["POST"])
def api_shopping_list_clear():
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("UPDATE shopping_list SET active = 0")
        conn.commit()
    return jsonify({"status": "cleared"})



# === PLANNER SAVE / LOAD / LIST ===
def init_planner_table():
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("""
            CREATE TABLE IF NOT EXISTS planner_saves (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                data TEXT NOT NULL,
                created TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)


init_db()
init_planner_table()


# --- SAVE current planner snapshot ---
@app.route("/api/planner/save", methods=["POST"])
def api_planner_save():
    payload = request.get_json(force=True)

    # ✅ Set plan name with European-style DD-MM-YYYY format
    plan_name = payload.get("name") or f"Plan {datetime.now():%d-%m-%Y %H:%M}"

    # ✅ Capture entire payload if "plan" key missing
    plan_json = payload.get("plan") or payload
    plan_data = json.dumps(plan_json)

    with get_conn() as conn:
        c = conn.cursor()
        c.execute("INSERT INTO planner_saves (name, data) VALUES (?, ?)", (plan_name, plan_data))
        plan_id = c.lastrowid

    return jsonify({"status": "ok", "id": plan_id, "name": plan_name})



# --- LIST all saved plans ---
@app.route("/api/planner/list")
def api_planner_list():
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("SELECT id, name, created FROM planner_saves ORDER BY created DESC")
        rows = [{"id": r[0], "name": r[1], "created": r[2]} for r in c.fetchall()]
    return jsonify(rows)


# --- LOAD a specific plan ---
@app.route("/api/planner/load/<int:plan_id>")
def api_planner_load(plan_id):
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("SELECT data FROM planner_saves WHERE id=?", (plan_id,))
        row = c.fetchone()

    if not row:
        return jsonify({"error": "Plan not found"}), 404

    try:
        return jsonify(json.loads(row[0]))
    except Exception as e:
        return jsonify({"error": f"Invalid JSON: {e}"}), 500

# --- DELETE a saved plan ---
@app.route("/api/planner/<int:plan_id>", methods=["DELETE"])
def api_planner_delete(plan_id):
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("DELETE FROM planner_saves WHERE id=?", (plan_id,))
        deleted = c.rowcount
    if not deleted:
        return jsonify({"error": "Plan not found"}), 404
    return jsonify({"status": "deleted", "id": plan_id})


# --- APPLY a saved plan to the live shopping_list table ---
@app.route("/api/planner/apply/<int:plan_id>", methods=["POST"])
def api_planner_apply(plan_id):
    """Replace current shopping_list table with the one from the saved plan."""
    with get_conn() as conn:
        c = conn.cursor()

        # --- 1️⃣ Load saved plan data ---
        c.execute("SELECT data FROM planner_saves WHERE id=?", (plan_id,))
        row = c.fetchone()
        if not row:
            return jsonify({"error": "Plan not found"}), 404

        try:
            plan_data = json.loads(row[0])
            shopping_list = plan_data.get("shoppingList") or plan_data.get("shopping_list") or []
        except Exception as e:
            return jsonify({"error": f"Invalid JSON: {e}"}), 500

        # --- 2️⃣ Clear current list ---
        c.execute("UPDATE shopping_list SET active = 0")

        # --- 3️⃣ Insert all items from saved plan, reset 'crossed' + clear 'amount' ---
        for item in shopping_list:
            name = item.get("name", "").strip()
            if not name:
                continue
            category = item.get("category") or "Other"
            crossed = 0   # reset all to uncrossed
            amount = ""   # ✅ clear units for a fresh start

            c.execute("""
                INSERT OR REPLACE INTO shopping_list (name, category, amount, crossed, active, updated_at)
                VALUES (?, ?, ?, ?, 1, datetime('now'))
            """, (name, category, amount, crossed))

    return jsonify({"status": "applied", "count": len(shopping_list)})


# ---------------------------
# Entrypoint
# ---------------------------
if __name__ == "__main__":
    init_db()
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(debug=debug_mode, port=5050, host="0.0.0.0")



