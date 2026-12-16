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

- **Recipe Library (`/`, `/search`, `/recipe/<id>`, `/add`, `/edit/<id>`):** Searchable by name, ingredients, or tags, with optional notes, images, and external source links.
- **Tag System (`/admin/tags`):** Managed via `tags.json` with Quick Access buttons and a toggleable tag cloud on the homepage.
- **Meal Planner & Persistent Shopping List (`/planner`):**
  - Import checked ingredients from selected recipes into an auto-categorized shopping list stored in `shopping_list` (`recipes_v2.db`).
  - Save, list, load, and apply planner snapshots (`/api/planner/save`, `/list`, `/load/<id>`, `/apply/<id>`).
  - Checklist mode, drag-and-drop recategorization, and copy-to-clipboard export.
- **DAKboard Meal Plan Feed (`/feed/mealplan`):** Plain-text meal plan endpoint.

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

## 🔧 Known Future App Improvements

Identified during code review (safe to tackle in a future code update):
- **SQLite connection hygiene (`app.py`):** `with sqlite3.connect(...) as conn:` commits/rolls back transactions but does not close connections; switch to `contextlib.closing(...)` or Flask's `g._database` teardown, enable `PRAGMA journal_mode=WAL`, set `busy_timeout`, and use `Path(__file__).resolve().parent` for `recipes_v2.db` and `tags.json`.
- **Remove unused `spaCy` import (`app.py`):** `nlp = spacy.load("en_core_web_sm")` runs at startup (~145 MB RAM/worker) even though no route calls it; removing/lazy-loading it makes restarts instant and allows bumping Gunicorn to `--workers 2 --threads 4`.
- **Debounce frontend keystroke calls (`static/planner.js`):** Debounce `.amount-input` `PATCH` writes and suggestion `GET` requests to reduce SQLite write contention.
- **Health endpoint:** Add a lightweight `/health` route returning `200 OK`.
