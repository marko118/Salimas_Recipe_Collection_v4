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


@app.template_filter("format_servings")
def _format_servings_filter(raw):
    return format_servings(raw)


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


_SHOP_FRACTION_MAP = {
    "½": "1/2", "¼": "1/4", "¾": "3/4",
    "⅓": "1/3", "⅔": "2/3", "⅛": "1/8",
    "⅜": "3/8", "⅝": "5/8", "⅞": "7/8",
}

_SHOP_UNIT_WORDS = (
    r"tablespoons?|tbsp\.?|teaspoons?|tsp\.?|cups?|grams?|g\b|kilograms?|kg\b|"
    r"millilitres?|milliliters?|ml\b|litres?|liters?|l\b|ounces?|oz\.?|pounds?|lbs?\.?|"
    r"cloves?|rashers?|slices?|sticks?|stalks?|sprigs?|bunches?|bunch|handfuls?|handful|"
    r"cans?|tins?|jars?|packets?|packs?|tubes?|bottles?|bags?|heads?|bulbs?|pieces?|piece|"
    r"fillets?|loins?|breasts?|thighs?|pinch(?:es)?|dash(?:es)?|knobs?|knob|cm\b|mm\b|inch(?:es)?|\""
)

_SHOP_QTY_RE = re.compile(
    r"^(?:"
    r"(?:\d+\s*[x×]\s*)?"
    r"(?:\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)"
    r"(?:\s*(?:-|–|to)\s*(?:\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?))?"
    r"\s*(?:" + _SHOP_UNIT_WORDS + r")?"
    r")(?:\s*/\s*"
    r"(?:\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)"
    r"(?:\s*(?:-|–|to)\s*(?:\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?))?"
    r"\s*(?:" + _SHOP_UNIT_WORDS + r")?"
    r")*\s*",
    re.IGNORECASE,
)

_SHOP_SIZE_ADJ = re.compile(
    r"^(?:small|medium|large|extra[- ]large|big|tiny|chunky|thick|thin|heaped|level|generous|"
    r"thumb[- ]sized|good|fresh|freshly|ripe|dried|dry|raw|cooked|uncooked|cold|hot|warm|"
    r"lukewarm|boiling|chilled|full[- ]fat|low[- ]fat|reduced[- ]fat|fat[- ]free|lean|"
    r"skinless|boneless|wild|organic|free[- ]range|unsalted|salted|plain|fine|coarse|"
    r"good[- ]quality|quality|mild|medium[- ]sized)\s+",
    re.IGNORECASE,
)

_SHOP_PREP_TAIL = re.compile(
    r"\b(?:"
    r"finely|roughly|coarsely|thinly|thickly|lightly|gently|well|very|evenly|"
    r"chopped|diced|sliced|minced|crushed|grated|peeled|halved|quartered|shredded|"
    r"trimmed|deseeded|seeded|stoned|pitted|cored|deveined|shelled|drained|rinsed|"
    r"washed|scrubbed|bashed|bruised|beaten|whisked|melted|softened|chilled|thawed|"
    r"defrosted|toasted|roasted|blanched|cooked|jointed|cubed|torn|snipped|picked|"
    r"zested|juiced|squeezed|crumbled|cut\s+into|broken\s+into|"
    r"plus\s+extra|plus\s+more|extra\s+for|to\s+serve|for\s+serving|to\s+taste|"
    r"to\s+garnish|for\s+garnish|for\s+frying|for\s+drizzling|for\s+dusting|"
    r"if\s+using|if\s+liked|if\s+you\s+like|optional|as\s+needed|at\s+room\s+temp"
    r")\b.*$",
    re.IGNORECASE,
)


_PANTRY_SKIP_RE = re.compile(
    r"^(?:"
    r"(?:cold |hot |warm |boiling |tap |ice |iced )?water|"
    r"(?:sea |kosher |cooking |table |fine |flaky |flaky sea |maldon |rock |coarse )?salt|"
    r"(?:(?:freshly )?(?:ground |cracked )?)?(?:black |white )?pepper|"
    r"(?:sea |kosher |cooking )?salt\s+(?:and|&)\s+(?:(?:freshly )?(?:ground |cracked )?)?(?:black |white )?pepper|"
    r"(?:extra[- ]virgin |virgin |light |pure )?olive oil|"
    r"(?:veg|vegetable|sunflower|rapeseed|canola|cooking|neutral)?\s*oil"
    r")$",
    re.IGNORECASE,
)


def simplify_ingredient_for_shopping(raw: str) -> dict:
    """Simplify a verbose recipe ingredient into a short shopping-list item + optional amount."""
    original = (raw or "").strip()
    if not original:
        return {"raw": "", "item": "", "amount": "", "skip_default": False}

    s = original
    for sym, frac in _SHOP_FRACTION_MAP.items():
        s = s.replace(sym, f" {frac} ")
    s = re.sub(r"\s+", " ", s).strip()

    metric_in_paren = re.search(r"\((\d+(?:\.\d+)?\s*(?:g|kg|ml|l))\)", s, re.IGNORECASE)
    prev = None
    while prev != s:
        prev = s
        s = re.sub(r"\([^()]*\)", " ", s)
    s = re.sub(r"\s+", " ", s.replace("(", " ").replace(")", " ")).strip()

    if "," in s:
        head = s.split(",", 1)[0].strip()
        if len(re.sub(r"[^a-zA-Z]", "", head)) >= 3:
            s = head

    amount = ""
    m = _SHOP_QTY_RE.match(s)
    if m and m.group(0).strip():
        raw_amt = m.group(0).strip()
        rest = s[m.end():].strip()
        m_cont = re.match(
            r"^(?:cans?|tins?|jars?|packs?|packets?|tubes?|bottles?|bags?|bunches?|bunch|cloves?|sticks?|stalks?|rashers?|slices?|pieces?|piece)\b\s*(?:of\s+)?",
            rest,
            re.IGNORECASE,
        )
        if m_cont:
            cont_txt = re.sub(r"\s+of$", "", m_cont.group(0).strip(), flags=re.IGNORECASE)
            raw_amt = f"{raw_amt} {cont_txt}".strip()
            rest = rest[m_cont.end():].strip()
        dual_parts = [p.strip() for p in re.split(r"(?<=[a-zA-Z\"'])\s*/\s*|\s+/\s+", raw_amt) if p.strip()]
        if len(dual_parts) > 1:
            metric = [p for p in dual_parts if re.search(r"\d\s*(?:g|kg|ml|l|cm)\b", p, re.I)]
            raw_amt = metric[0] if metric else dual_parts[0]
        amount = raw_amt
        s = rest
    else:
        m_word = re.match(
            r"^(?:a\s+|an\s+)?(?:(?:small|large|big|good|generous)\s+)?"
            r"(?:handful|bunch|knob|pinch|dash|splash|drizzle|glug|squeeze|tube|can|tin|jar|pack|packet|head|bulb|clove|sprig|stalk|stick|thumb[- ]sized\s+piece)s?\s+(?:of\s+)?",
            s,
            re.IGNORECASE,
        )
        if m_word:
            amount = re.sub(r"\s+of$", "", m_word.group(0).strip(), flags=re.IGNORECASE)
            s = s[m_word.end():].strip()

    s = re.sub(r"^(?:of\s+|[-–/:]+\s*)", "", s, flags=re.IGNORECASE).strip()
    if " / " in s:
        s = s.split(" / ", 1)[0].strip()

    s = re.sub(r"\s+\d+\s+(?:sliced|chopped|juiced|halved|diced).*$", "", s, flags=re.IGNORECASE)
    # Strip leading prep adjectives first (e.g. "Finely sliced red chilli" -> "red chilli")
    for _ in range(2):
        s_new = re.sub(
            r"^(?:(?:finely|roughly|coarsely|thinly|thickly|freshly|lightly|gently|well)\s+)?"
            r"(?:chopped|diced|sliced|minced|crushed|grated|peeled|halved|quartered|shredded|"
            r"trimmed|deseeded|melted|softened|beaten|whisked|toasted|roasted|cooked|cracked|squeezed|torn|snipped|picked)\s+",
            "",
            s,
            flags=re.IGNORECASE,
        ).strip()
        if s_new and s_new != s:
            s = s_new
        else:
            break

    # Strip trailing prep clauses only when meaningful ingredient text precedes them
    m_tail = _SHOP_PREP_TAIL.search(s)
    if m_tail and len(re.sub(r"[^a-zA-Z]", "", s[:m_tail.start()])) >= 3:
        s = s[:m_tail.start()].strip()

    for _ in range(3):
        m_adj = _SHOP_SIZE_ADJ.match(s)
        if m_adj and len(s[m_adj.end():].strip()) >= 3:
            word = m_adj.group(0).strip().lower()
            rest_low = s[m_adj.end():].strip().lower()
            if word == "plain" and rest_low.startswith(("flour", "yogurt", "yoghurt")):
                break
            s = s[m_adj.end():].strip()
        else:
            break

    s = re.sub(r"^freshly\s+(?:ground|cracked|grated|squeezed)\s+", "", s, flags=re.IGNORECASE).strip()
    s = re.sub(r"^piece\s+(?:of\s+)?", "", s, flags=re.IGNORECASE).strip()
    s = re.sub(r"\bgarlic\s+cloves?\b", "garlic", s, flags=re.IGNORECASE).strip()
    s = re.sub(r"^cloves?\s+(?:of\s+)?garlic\b", "garlic", s, flags=re.IGNORECASE).strip()
    s = re.sub(r"^(?:a\s+|an\s+|the\s+|some\s+)", "", s, flags=re.IGNORECASE).strip()
    s = re.sub(r"\s*(?:,|;|:|-|–|&|and|or|\+)\s*$", "", s).strip()
    s = re.sub(r"\s+", " ", s).strip()

    if len(s) < 2:
        s = re.sub(r"[()]+", "", original).strip()[:40]

    item = s[0].upper() + s[1:] if s else ""
    amount = re.sub(r"\s+", " ", amount or (metric_in_paren.group(1) if metric_in_paren else "")).strip()
    skip_default = bool(_PANTRY_SKIP_RE.match(item.strip()))
    return {"raw": original, "item": item, "amount": amount, "skip_default": skip_default}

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
            ("servings", "ALTER TABLE recipes ADD COLUMN servings TEXT"),
            ("created_at", "ALTER TABLE recipes ADD COLUMN created_at DATETIME"),
            ("updated_at", "ALTER TABLE recipes ADD COLUMN updated_at DATETIME"),
        ]:
            if col not in cols:
                try:
                    c.execute(ddl)
                    conn.commit()
                except Exception as e:
                    print(f"⚠️ Skipped adding {col}: {e}")

        # --- selected_recipes table (shared across family devices) ---
        c.execute("""
            CREATE TABLE IF NOT EXISTS selected_recipes (
                recipe_id INTEGER PRIMARY KEY,
                added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        conn.commit()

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




def format_servings(raw: str) -> str:
    """Format stored servings/portions cleanly for display (e.g. '4' -> 'Serves 4')."""
    s = re.sub(r"\s+", " ", (raw or "").strip())
    if not s:
        return ""
    if re.match(r"^(serves|makes|feeds|yields?)\b", s, re.IGNORECASE):
        return s[0].upper() + s[1:]
    m = re.match(r"^(\d+(?:\s*(?:-|–|to)\s*\d+)?)\s*(?:servings?|portions?|people|persons?)?$", s, re.IGNORECASE)
    if m:
        num = re.sub(r"\s*(?:-|–|to)\s*", "–", m.group(1).strip())
        return f"Serves {num}"
    return s


def update_recipe(recipe_id, name, ingredients, method, image_url, tags, linked_recipe, notes, servings=""):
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
                servings = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (name, ingredients, method, image_url, tags, linked_recipe, notes, servings, recipe_id))
        conn.commit()




def get_recipe(recipe_id: int):
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("""
            SELECT id, name, ingredients, method, tags,
                   category, source, linked_recipe, image_url, notes,
                   created_at, updated_at, servings
            FROM recipes
            WHERE id = ?
        """, (recipe_id,))
        row = c.fetchone()
        return row

def delete_recipe(recipe_id: int):
    """Delete a recipe by ID."""
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("DELETE FROM selected_recipes WHERE recipe_id = ?", (recipe_id,))
        c.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
        conn.commit()


def add_recipe_to_db(name, ingredients, method, image_url, tags, linked_recipe="", notes="", servings=""):
    with get_conn() as conn:
        c = conn.cursor()
        c.execute(
            """
            INSERT INTO recipes (name, ingredients, method, image_url, tags, linked_recipe, notes, servings, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            (name, ingredients, method, image_url, tags, linked_recipe, notes, servings),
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


def get_grouped_tags():
    """Return [(group_label, [(tag, count), ...]), ...] ordered by tags.json headings."""
    counts = dict(get_tag_cloud())
    counts_lower = {k.lower(): (k, v) for k, v in counts.items()}
    tags_data = load_tags_json()

    groups = []
    used = set()
    for group_name, tag_list in tags_data.items():
        if group_name == "Quick Access" or not isinstance(tag_list, list):
            continue
        label = "Source" if group_name.lower() == "chef" else group_name
        entries = []
        for t in tag_list:
            t_clean = str(t).strip()
            if not t_clean:
                continue
            key = t_clean.lower()
            _, cnt = counts_lower.get(key, (t_clean, 0))
            entries.append((t_clean, cnt))
            used.add(key)
        if entries:
            groups.append((label, entries))

    # Any custom tags in DB not listed in tags.json
    extras = [(tag, cnt) for key, (tag, cnt) in sorted(counts_lower.items()) if key not in used and cnt > 0]
    if extras:
        groups.append(("More", extras))

    return groups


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
        created_at, updated_at, servings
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
        notes=notes or "",
        servings=servings or "",
    )


@app.route("/api/recipe/<int:recipe_id>/preview")
def api_recipe_preview(recipe_id):
    """Lightweight JSON preview for desktop hover quick-view cards."""
    row = get_recipe(recipe_id)
    if not row:
        return jsonify({"error": "Not found"}), 404

    (
        rid, name, ingredients, method, tags,
        category, source, linked_recipe, image_url, notes,
        created_at, updated_at, servings
    ) = row

    # Clean tag list
    tag_list = []
    if tags:
        raw_t = tags.strip()
        if raw_t.startswith("["):
            try:
                decoded = json.loads(raw_t)
                tag_list = [str(t).strip() for t in decoded if str(t).strip()]
            except Exception:
                tag_list = [t.strip().strip("'\"") for t in re.split(r"[,;]", raw_t.strip("[]")) if t.strip()]
        else:
            tag_list = [t.strip() for t in re.split(r"[,;]", raw_t) if t.strip()]

    ing_lines = [line.strip() for line in parse_recipe_ingredients(ingredients or "") if line.strip()]

    method_clean = re.sub(r"\s+", " ", (method or "").strip())
    method_snippet = (method_clean[:150].rsplit(" ", 1)[0] + "…") if len(method_clean) > 150 else method_clean

    notes_clean = re.sub(r"\s+", " ", (notes or "").strip())
    notes_snippet = (notes_clean[:120].rsplit(" ", 1)[0] + "…") if len(notes_clean) > 120 else notes_clean

    return jsonify({
        "id": rid,
        "name": name or "",
        "image_url": (image_url or "").strip(),
        "servings": format_servings(servings or ""),
        "tags": tag_list[:8],
        "ingredients": ing_lines[:8],
        "ingredients_total": len(ing_lines),
        "has_method": bool(method_clean),
        "method_snippet": method_snippet,
        "notes": notes_snippet,
    })




@app.route("/add", methods=["GET", "POST"])
def add_recipe():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        ingredients = request.form.get("ingredients", "").strip()
        method = request.form.get("method", "").strip()
        image_url = request.form.get("image_url", "").strip()
        linked_recipe = request.form.get("linked_recipe", "").strip()
        notes = request.form.get("notes", "").strip()
        servings = request.form.get("servings", "").strip()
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
            new_id = add_recipe_to_db(name, ingredients, method, image_url, tags, linked_recipe, notes, servings)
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
        notes, created_at, updated_at, servings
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
        servings = request.form.get("servings", "").strip()

        update_recipe(
            recipe_id,
            name,
            ingredients,
            method,
            image_url,
            tags,
            linked_recipe,
            notes,
            servings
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
    servings=servings or "",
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
        c.execute("SELECT id, name, ingredients, COALESCE(servings, '') FROM recipes ORDER BY id DESC")
        recipes = c.fetchall()

        # Load grouped tags for the "Show All Tags" panel
        grouped_tags = get_grouped_tags()

    # ✅ Load Quick Access tags from tags.json
    quick_access = load_tags_json().get("Quick Access", [])

    return render_template(
        "index.html",
        recipes=recipes,
        grouped_tags=grouped_tags,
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
                SELECT id, name, ingredients, COALESCE(servings, ''), tags
                FROM recipes
                WHERE name LIKE ? OR ingredients LIKE ? OR tags LIKE ?
                ORDER BY name
            """, (f"%{q}%", f"%{q}%", f"%{q}%"))
        elif tag:
            c.execute("""
                SELECT id, name, ingredients, COALESCE(servings, ''), tags
                FROM recipes
                WHERE tags LIKE ?
                ORDER BY name
            """, (f"%{tag}%",))
        else:
            c.execute("SELECT id, name, ingredients, COALESCE(servings, ''), tags FROM recipes ORDER BY name")
        results = c.fetchall()

        # Grouped tags for the "Show All Tags" panel on search pages
        grouped_tags = get_grouped_tags()

    # ✅ Load Quick Access tags (so they persist after search)
    quick_access = load_tags_json().get("Quick Access", [])

    return render_template(
        "index.html",
        recipes=results,
        grouped_tags=grouped_tags,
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




def _get_selected_recipes_list():
    with get_conn() as conn:
        c = conn.cursor()
        c.execute("""
            SELECT r.id, r.name
            FROM selected_recipes s
            JOIN recipes r ON r.id = s.recipe_id
            ORDER BY s.added_at ASC, s.recipe_id ASC
        """)
        return [{"id": r[0], "name": r[1]} for r in c.fetchall()]


@app.route("/api/selected_recipes", methods=["GET", "POST", "PUT", "DELETE"])
def api_selected_recipes():
    """Shared Selected Recipes list synced across devices."""
    if request.method == "GET":
        return jsonify(_get_selected_recipes_list())

    if request.method == "DELETE":
        with get_conn() as conn:
            conn.execute("DELETE FROM selected_recipes")
        return jsonify([])

    data = request.get_json(silent=True) or {}

    if request.method == "POST":
        rid = data.get("id")
        try:
            rid_int = int(rid)
        except (TypeError, ValueError):
            return jsonify({"error": "Invalid recipe id"}), 400
        with get_conn() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO selected_recipes (recipe_id, added_at) VALUES (?, CURRENT_TIMESTAMP)",
                (rid_int,),
            )
        return jsonify(_get_selected_recipes_list())

    if request.method == "PUT":
        raw_ids = data.get("ids", [])
        clean_ids = []
        seen = set()
        for item in raw_ids:
            val = item.get("id") if isinstance(item, dict) else item
            try:
                iv = int(val)
                if iv not in seen:
                    clean_ids.append(iv)
                    seen.add(iv)
            except (TypeError, ValueError):
                continue
        with get_conn() as conn:
            conn.execute("DELETE FROM selected_recipes")
            for iv in clean_ids:
                conn.execute(
                    "INSERT OR IGNORE INTO selected_recipes (recipe_id, added_at) VALUES (?, CURRENT_TIMESTAMP)",
                    (iv,),
                )
        return jsonify(_get_selected_recipes_list())


@app.route("/api/selected_recipes/<int:recipe_id>", methods=["DELETE"])
def api_selected_recipes_delete_one(recipe_id):
    with get_conn() as conn:
        conn.execute("DELETE FROM selected_recipes WHERE recipe_id = ?", (recipe_id,))
    return jsonify(_get_selected_recipes_list())


@app.route("/api/selected")
def api_selected():
    """Return recipe info + ingredients for given IDs (or all stored selected_recipes)."""
    ids = request.args.get("ids", "").strip()
    if ids:
        id_list = [int(i) for i in ids.split(",") if i.strip().isdigit()]
    else:
        id_list = [r["id"] for r in _get_selected_recipes_list()]

    if not id_list:
        return {"meals": []}

    with get_conn() as conn:
        c = conn.cursor()
        q = f"SELECT id, name, ingredients, linked_recipe, COALESCE(servings, '') FROM recipes WHERE id IN ({','.join(['?'] * len(id_list))})"
        c.execute(q, id_list)
        by_id = {row[0]: row for row in c.fetchall()}

    rows = [by_id[i] for i in id_list if i in by_id]

    meals = []
    for rid, name, ing_text, linked_recipe, servings in rows:
        ingredients = parse_recipe_ingredients(ing_text)

        # ✅ Prefer external link if available
        if linked_recipe and linked_recipe.startswith("http"):
            recipe_url = linked_recipe
        else:
            recipe_url = url_for("recipe_detail", recipe_id=rid)

        shopping_ingredients = [simplify_ingredient_for_shopping(i) for i in ingredients]

        meals.append({
            "id": rid,
            "name": name,
            "servings": format_servings(servings),
            "url": recipe_url,
            "ingredients": ingredients,
            "shopping_ingredients": shopping_ingredients,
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


@app.route("/feed/mealplan.html")
def feed_mealplan_html():
    """Styled HTML meal plan widget for DAKboard Website/iFrame blocks."""
    with get_conn() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT slot, recipe FROM meal_plan ORDER BY id;").fetchall()

    start_val = "sun"
    by_day = {}
    for r in rows:
        slot = str(r["slot"] or "").strip()
        recipe = str(r["recipe"] or "").strip()
        if slot == "_meta_start" and recipe in ("sun", "wed"):
            start_val = recipe
            continue
        if not recipe or "_" not in slot:
            continue
        day_raw, meal_raw = slot.split("_", 1)
        day_name = day_raw.title()
        meal_key = meal_raw.lower()
        if meal_key in ("lunch", "dinner"):
            by_day.setdefault(day_name, {"lunch": "", "dinner": ""})[meal_key] = recipe

    ordered_days = (
        ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
        if start_val == "sun"
        else ["Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "Monday", "Tuesday"]
    )
    today_name = datetime.now().strftime("%A")

    days = []
    for day_name in ordered_days:
        entry = by_day.get(day_name)
        if entry and (entry["lunch"] or entry["dinner"]):
            days.append({
                "day": day_name,
                "lunch": entry["lunch"],
                "dinner": entry["dinner"],
                "is_today": day_name == today_name,
            })

    theme = "light" if request.args.get("theme", "").lower() == "light" else "dark"
    transparent = request.args.get("bg", "").lower() == "transparent"

    layout_raw = request.args.get("layout", "auto").lower().strip()
    if layout_raw in ("grid", "row", "horizontal"):
        layout = "grid"
    elif layout_raw in ("stack", "list", "vertical"):
        layout = "stack"
    else:
        layout = "auto"

    size_raw = request.args.get("size", "md").lower().strip()
    if size_raw in ("sm", "small", "compact"):
        size = "sm"
    elif size_raw in ("lg", "large", "big"):
        size = "lg"
    else:
        size = "md"

    range_label = "Sun – Wed" if start_val == "sun" else "Wed – Sun"

    return render_template(
        "feed_mealplan.html",
        days=days,
        theme=theme,
        transparent=transparent,
        layout=layout,
        size=size,
        range_label=range_label,
    )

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

    # --- safer name + category + amount extraction ---
    name = (data.get("name") or "").strip()
    category = data.get("category") or None
    amount = (data.get("amount") or "").strip()

    if not name:
        return jsonify({"error": "Missing item name"}), 400

    with get_conn() as conn:
        c = conn.cursor()

        # 🔍 Check if item already exists (case-insensitive)
        c.execute("""
            SELECT id, category, active, amount
              FROM shopping_list
             WHERE LOWER(name) = LOWER(?)
             LIMIT 1
        """, (name,))
        existing = c.fetchone()

        if existing:
            existing_id, prev_cat, prev_active, prev_amount = existing
            prev_amount = (prev_amount or "").strip()

            if prev_active:
                # Already on the active list: combine distinct amounts if provided
                if amount and prev_amount and amount.lower() != prev_amount.lower():
                    final_amount = f"{prev_amount} + {amount}"
                else:
                    final_amount = amount or prev_amount
            else:
                # Reactivating from history: fresh amount and uncrossed
                final_amount = amount

            c.execute("""
                UPDATE shopping_list
                   SET active = 1,
                       crossed = CASE WHEN active = 0 THEN 0 ELSE crossed END,
                       category = COALESCE(?, category),
                       amount = ?,
                       updated_at = ?
                 WHERE id = ?
            """, (category or prev_cat, final_amount, now, existing_id))
            conn.commit()
            return jsonify({
                "id": existing_id,
                "name": name,
                "category": category or prev_cat,
                "amount": final_amount,
            })

        # ➕ Otherwise, insert brand new
        c.execute("""
            INSERT INTO shopping_list (name, category, amount, active, crossed, updated_at)
            VALUES (?, ?, ?, 1, 0, ?)
        """, (name, category, amount, now))
        conn.commit()
        new_id = c.lastrowid

    return jsonify({"id": new_id, "name": name, "category": category, "amount": amount})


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



