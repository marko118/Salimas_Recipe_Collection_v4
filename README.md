# 🍲 Salima’s Recipe Collection (v4)

A self-hosted Flask + SQLite web app for managing family recipes, tag groups, a 4-day meal planner, and a persistent categorized shopping list. Hosted on a Raspberry Pi 4 behind Caddy and a Cloudflare Tunnel.

*(Supersedes the older v3 notes in `readme_041125.md`.)*

---

## 📁 Project Structure

```text
Salimas_Recipe_Collection_v4/
├── app.py              # Main Flask application (routes, search, planner & shopping list APIs)
├── recipes_v2.db       # SQLite database (recipes, shopping_list, meal_plan, planner_saves)
├── tags.json           # Tag groups and Quick Access tags (editable at /admin/tags)
├── requirements.txt    # Python dependencies
├── templates/          # Jinja2 HTML templates
│   ├── base.html
│   ├── index.html
│   ├── add.html
│   ├── edit.html
│   ├── recipe_detail.html
│   ├── admin_tags.html
│   └── planner.html
└── static/             # CSS and client-side JS
    ├── style.css
    ├── planner.css
    ├── planner.js
    ├── planner_recipes.js
    └── planner_grid.js
```

---

## 🧩 Core Features

- **Recipe Library (`/`, `/search`, `/recipe/<id>`, `/add`, `/edit/<id>`):**
  - Live as-you-type title filter on the homepage (pressing **Enter** runs full server search across ingredients & tags), plus a desktop-only hover quick-view pop-out card (`/api/recipe/<id>/preview`) showing the photo, tags, and key ingredients without leaving the list.
  - Detailed recipe view with portions/servings badges (`Serves 4`, `Makes 12`, etc.), preserved multiline ingredients, step-by-step methods, photos, notes, external recipe links, and a **🌙 Keep Awake** screen wake-lock toggle for hands-free cooking.
  - Safe `POST`-only delete (`/delete/<id>`).
- **Grouped Tag System (`/admin/tags`):**
  - Managed via `tags.json` (`Quick Access`, `Ingredients`, `Type`, `Cuisine`, `Other`, `Chef`/`Source`).
  - Homepage **Quick Access** bar (`Favourites`, `Quick`, `One-Pot / Traybake`, `Slow cooker`, `Vegetarian`, `To try...`, `Shopping List`) plus a tidy **🏷️ Show All Tags** grouped panel with live recipe counts (including `Needs Recipe` and `Meal Idea`).
- **Meal Planner & Supermarket Shopping List (`/planner`):**
  - **Smart Ingredient Simplifier:** Automatically strips prep notes and parentheticals from recipe ingredients when importing into the shopping list, separates quantities into the amount box, combines amounts across multiple recipes, and auto-unchecks everyday pantry staples (water, salt, pepper, and olive/veg/sunflower/rapeseed/canola oils).
  - **🛒 Shop on Dunnes:** Side-by-side reusable Dunnes Stores Grocery search window (`dunnesstoresgrocery.com/results?q=...`) with per-item trolley buttons and a step-through bar (**Open on Dunnes ↗**, **✓ In Basket → Next**, **Skip →**).
  - **Cross-Device Synced Planner:** Selected Recipes (`selected_recipes` via `/api/selected_recipes`), Shopping List (`shopping_list`, with gentle 8s live auto-sync + Checklist Mode persistence & inline quantities), and 4/5-day Meal Plan grid (`meal_plan` via `/api/meal_plan`) all sync to SQLite so every family device sees the exact same planner.
  - **Saved Plans Modal:** Clickable Load Plan modal with load and delete (`DELETE /api/planner/<id>`), plus **Checklist Mode** with **🌙 Keep Awake**, drag-and-drop recategorization, and copy-to-clipboard export.
- **Health & Feeds:** `/health` JSON health check, `/feed/mealplan` plain-text feed, and `/feed/mealplan.html` styled DAKboard Website/iFrame widget (supports `?theme=light`, `?bg=transparent`, `?layout=auto|grid|stack`, and `?size=sm|md|lg`).

---

## 💻 Local Development

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python3 app.py
```

Default local dev URL: `http://127.0.0.1:5050`

---

## 🍓 Raspberry Pi Production Setup (`recipepi`)

### Architecture

```text
Internet
  └─▶ Cloudflare Tunnel (cloudflared, protocol: http2)
        └─▶ Caddy (:80, gzip/zstd reverse proxy)
              └─▶ Gunicorn (recipes.service, 127.0.0.1:8000)
                    └─▶ Flask (app.py) + SQLite (recipes_v2.db)
```

- **Host / SSH:** `ssh admin@recipepi.local` (username: `admin` — Mark will know the password; key-based auth also configured via `ssh-copy-id`)
- **Hardware:** Raspberry Pi 4 Model B (4 GB), Raspberry Pi OS (Ethernet preferred; Wi-Fi power save disabled as fallback)
- **Live app path:** `/home/admin/Salimas_Recipe_Collection`

### 1. Gunicorn Systemd Service (`/etc/systemd/system/recipes.service`)

```ini
[Unit]
Description=Salima Recipe App (Gunicorn)
After=network.target

[Service]
User=admin
Group=admin
WorkingDirectory=/home/admin/Salimas_Recipe_Collection
Environment="PATH=/home/admin/Salimas_Recipe_Collection/venv/bin"
ExecStart=/home/admin/Salimas_Recipe_Collection/venv/bin/gunicorn app:app \
    --bind 127.0.0.1:8000 \
    --workers 1 \
    --threads 2 \
    --timeout 60

Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Drop-in override (`/etc/systemd/system/recipes.service.d/override.conf`) so systemd never stops retrying after transient bursts:
```ini
[Unit]
StartLimitIntervalSec=0
```

### 2. Caddy Reverse Proxy (`/etc/caddy/Caddyfile`)

```caddyfile
:80 {
    encode zstd gzip
    reverse_proxy 127.0.0.1:8000
}
```

### 3. Cloudflare Tunnel (`/etc/cloudflared/config.yml`)

```yaml
tunnel: <tunnel-id>
credentials-file: /root/.cloudflared/<tunnel-id>.json
protocol: http2

ingress:
  - hostname: <your-domain>
    service: http://127.0.0.1:80
  - service: http_status:404
```

Drop-in override (`/etc/systemd/system/cloudflared.service.d/override.conf`):
```ini
[Unit]
StartLimitIntervalSec=0

[Service]
Restart=always
RestartSec=5
```

---

## 🛡️ Connection Stability & Hardening Lessons Learned

If the hosted site occasionally loses connection on a Raspberry Pi, these fixes address the main causes:

1. **Use Ethernet when possible, and disable Wi-Fi power saving:**
   Raspberry Pi OS enables Wi-Fi power save (`Power save: on`) by default on `wlan0`, causing idle disconnects. Disable it permanently via NetworkManager:
   ```bash
   sudo iw dev wlan0 set power_save off
   sudo tee /etc/NetworkManager/conf.d/99-wifi-powersave-off.conf <<'EOF'
   [connection]
   wifi.powersave = 2
   EOF
   sudo nmcli connection modify preconfigured 802-11-wireless.powersave 2
   ```
   Verify with `iw dev wlan0 get power_save` → `Power save: off`.

2. **Force `cloudflared` to `protocol: http2` instead of default `quic` (UDP):**
   QUIC/UDP tunnels frequently stall or drop on home routers and Wi-Fi when UDP NAT state expires. Adding `protocol: http2` to `/etc/cloudflared/config.yml` switches the tunnel to TCP.

3. **Remove systemd restart burst limits (`StartLimitIntervalSec=0`):**
   Prevents `cloudflared.service` or `recipes.service` from permanently giving up after a brief internet or router outage.

4. **Enable persistent capped `journald` logs:**
   Without `/var/log/journal` + `Storage=persistent`, logs vanish on reboot. Persist logs (capped at 100 MB to protect the SD card):
   ```bash
   sudo mkdir -p /etc/systemd/journald.conf.d
   sudo tee /etc/systemd/journald.conf.d/persistent.conf <<'EOF'
   [Journal]
   Storage=persistent
   SystemMaxUse=100M
   EOF
   sudo systemctl restart systemd-journald
   ```

5. **Always shut down cleanly before unplugging power:**
   ```bash
   ssh admin@recipepi.local "sudo poweroff"
   ```

---

## 💾 Automated SQLite Backups

A daily systemd timer (`recipes-backup.timer`, 03:15) runs `recipes-backup.service` → `/home/admin/backup_recipes.sh`, using SQLite's online `.backup` command and keeping the 7 newest `.db.gz` archives in `/var/backups/recipes/`.

> **Important:** Ensure `DB` in `/home/admin/backup_recipes.sh` points to **`recipes_v2.db`** (not `recipes.db` — backing up a nonexistent filename silently creates empty 129-byte `.db.gz` files).

Verify backups:
```bash
sudo systemctl start recipes-backup.service
ls -lh /var/backups/recipes/
```

---

## 🔁 Updating the Pi from GitHub

> **Caution:** `recipes_v2.db` is tracked in git, while the Raspberry Pi holds the live database. Always back up before pulling and avoid overwriting the Pi's live `recipes_v2.db` with an older copy from git.

```bash
ssh admin@recipepi.local
sudo systemctl start recipes-backup.service
cd /home/admin/Salimas_Recipe_Collection
git status
# If recipes_v2.db has local live edits, keep them safe before pulling code updates:
git stash push recipes_v2.db
git pull origin main
git stash pop   # or restore from /var/backups/recipes/ if there's a conflict
sudo systemctl restart recipes.service
```

---

## 🩺 Quick Diagnostics & Recovery

### Health & Log Checks on the Pi
```bash
# Service logs
sudo journalctl -u recipes -n 50 --no-pager
sudo journalctl -u cloudflared -n 50 --no-pager
sudo journalctl -u NetworkManager -n 30 --no-pager

# Local HTTP check through Caddy -> Gunicorn
curl -s http://127.0.0.1:80/health && echo ""
curl -sI http://127.0.0.1:80 | head -n 5

# Hardware & network checks
vcgencmd get_throttled          # 0x0 = healthy power/thermals
iw dev wlan0 get power_save     # should be: Power save: off
free -h
```

### Emergency Password Recovery (SD Card on Mac)
If locked out of SSH on the Pi:
1. Plug the SD card into a Mac and append `systemd.debug-shell=1` to the end of the **single line** in `/Volumes/bootfs/cmdline.txt` (prefer `systemd.debug-shell=1` over `init=/bin/sh`, since `init=/bin/sh` skips `udev` and can leave USB keyboards unresponsive).
2. Boot the Pi with a monitor and keyboard attached.
3. Switch to `tty9` using **`Alt + Right Arrow`** (on a Mac keyboard, `Option + Right Arrow`) or `Ctrl + Alt + F9` (with `Fn` if needed), and press `Enter` to get the `root@recipepi:/#` prompt.
4. Reset the password:
   ```bash
   passwd admin
   ```
5. **Immediately remove `systemd.debug-shell=1`** from `/boot/firmware/cmdline.txt` (security risk if left enabled) and run `reboot`.

---

## 🔒 Optional Access Control (Cloudflare Access)

To make the site private to family email addresses with zero app code changes:
1. Open [Cloudflare Zero Trust](https://one.dash.cloudflare.com) → **Access → Applications → Add an application → Self-hosted**.
2. Set the application domain to your site domain and **Session Duration** to `1 month`.
3. Add an **Allow** policy with **Include → Emails** listing whitelisted family emails (using default **One-time PIN** login).
4. If using DAKboard with `/feed/mealplan`, add a separate Self-hosted app for `/feed/mealplan` with policy **Bypass → Everyone**.

---

## 📝 Maintenance Notes

- **SQLite Reliability:** `app.py` enables `PRAGMA journal_mode = WAL`, `PRAGMA busy_timeout = 5000`, absolute DB/`tags.json` paths, and guaranteed connection closing via a context manager.
- **Testing locally against an isolated DB:** Set `RECIPE_DB_PATH=/path/to/copy.db` before running `python3 app.py` to test without modifying `recipes_v2.db`.
- **Filling remaining recipes:** Open **🏷️ Show All Tags → `Needs Recipe`** on the homepage, edit a recipe to fill in its ingredients/method, and uncheck the `Needs Recipe` pill.
