<div align="center">

# [SpoolBeacon](https://github.com/SytxLabs/SpoolBeacon)

**Self-hosted filament inventory for 3D printing.**
Track spools, purchases and shop prices — get notified when a filament hits your target price.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Docker build](https://github.com/SytxLabs/SpoolBeacon/actions/workflows/docker-publish.yml/badge.svg)](https://github.com/SytxLabs/SpoolBeacon/actions/workflows/docker-publish.yml)
[![Docker Pulls](https://img.shields.io/docker/pulls/sytxlabs/spoolbeacon)](https://hub.docker.com/r/sytxlabs/spoolbeacon)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)

[Quick Start](#quick-start-docker) · [Features](#features) · [Configuration](#configuration) · [Price Monitoring](#price-monitoring) · [Troubleshooting](#troubleshooting)

</div>

---

## Screenshots

| Dashboard                                    | Inventory                                         |
|----------------------------------------------|---------------------------------------------------|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Inventory](docs/screenshots/inventory_list.png) |

| Filament Detail                                           | Spools                                                  |
|-----------------------------------------------------------|---------------------------------------------------------|
| ![Filament Detail](docs/screenshots/inventory_detail.png) | ![Spools](docs/screenshots/inventory_detail_spools.png) |

| Print Board                                       | New Print Job                                     |
|---------------------------------------------------|---------------------------------------------------|
| ![Print Board](docs/screenshots/prints_board.png) | ![New Print Job](docs/screenshots/prints_new.png) |

| 3D Preview                                           |
|------------------------------------------------------|
| ![3D Preview](docs/screenshots/prints_3d_viewer.png) |

| Shop Rules                                     | Manufacturers                                        |
|------------------------------------------------|------------------------------------------------------|
| ![Shop Rules](docs/screenshots/shop_rules.png) | ![Manufacturers](docs/screenshots/manufacturers.png) |

| API Keys                                   |
|--------------------------------------------|
| ![API Keys](docs/screenshots/api_keys.png) |

---

## 📦 Features

|                      |                                                                                                                                                                               |
|----------------------|-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|
| **Inventory**        | Filaments by manufacturer, material, color and diameter — including dual-color/co-extruded filaments. Spools track remaining weight, fill %, storage location and status.     |
| **Print Board**      | Print job overview (list with search, filters, open-job filament and monthly totals, detail page per job) plus a Kanban board (Planned → Printing → Done) — name, notes, filament lines, links to Printables/MakerWorld/Thingiverse or STL/3MF upload with in-browser 3D preview. Filament is only deducted when a job is marked Done, and spool status auto-updates (opened → almost empty → empty). |
| **Manufacturers**    | Dedicated manufacturer pages listing every product from that brand.                                                                                                           |
| **Purchase history** | Price per spool, lot number, currency — spools are auto-created on purchase, or existing stock spools are assigned.                                                                                                  |
| **Price monitoring** | Shop links with manual prices and automated scraping via ShopRules or built-in adapters.                                                                                      |
| **Price alerts**     | Alert when price ≤ target (absolute or per kg) — Discord and SMTP notifications.                                                                                              |
| **Stocktake**        | Year-end inventory count: scan spools, enter net or gross weight, mark missing spools and print a valued inventory report.                                                    |
| **Spool labels**     | Printable QR-code labels per spool for physical tagging.                                                                                                                      |
| **Backup & restore** | Full JSON export/import — additive, safe to re-run.                                                                                                                           |
| **Dashboard**        | Overview, low-stock list, material/color breakdown, active alerts, scheduler status.                                                                                          |
| **User management**  | Admin / Member / Viewer roles — Viewer is fully read-only.                                                                                                                    |
| **REST API**         | Full JSON API with bearer-token auth — read/write inventory, spools and print jobs. Interactive docs at `/api/docs` (Swagger UI).                                             |
| **Scale support**    | Empty-spool (tare) weight per manufacturer, product or spool. Report gross weight from a scale and SpoolBeacon stores the net filament weight, with a configurable tolerance.  |
| **Printers & slots** | Map AMS trays / external spool holders to spools. Print usage reported per slot is deducted automatically (proportionally for cancelled prints), switchable per printer.      |
| **RFID spools**      | Spools carry a vendor RFID id plus an optional second tag (e.g. an NFC sticker). Bambu Lab AMS slots reported via Home Assistant are matched by `tray_uuid`; unknown Bambu spools can be created automatically (switchable). |
| **Home Assistant**   | HACS custom integration: spool weight/fill sensors, slot selects, auto-deduct switches, minimum-stock and scale-tolerance numbers, services. See [docs/home-assistant.md](docs/home-assistant.md). |

---

## 🔧 Requirements

- Docker + Docker Compose

For local development: Python 3.12+

---

## 🚀 Quick Start

### Option A — Docker Hub (recommended, no clone needed)

Create a `compose.yaml`:

```yaml
services:
  web:
    image: sytxlabs/spoolbeacon:latest
    ports:
      - "${APP_PORT:-8080}:${APP_PORT:-8080}"
    env_file: .env
    restart: unless-stopped
    depends_on:
      db:
        condition: service_healthy

  db:
    image: mariadb:11
    restart: unless-stopped
    environment:
      MARIADB_ROOT_PASSWORD: ${DB_PASSWORD}
      MARIADB_DATABASE: ${DB_NAME}
      MARIADB_USER: ${DB_USER}
      MARIADB_PASSWORD: ${DB_PASSWORD}
    volumes:
      - db_data:/var/lib/mysql
    healthcheck:
      test: ["CMD", "healthcheck.sh", "--connect", "--innodb_initialized"]
      interval: 10s
      timeout: 5s
      retries: 5

volumes:
  db_data:
```

Create a `.env` next to it:

```env
SECRET_KEY=       # generate: python -c "import secrets; print(secrets.token_hex(32))"
APP_PORT=8080
DB_HOST=db
DB_PORT=3306
DB_USER=spoolbeacon
DB_PASSWORD=changeme
DB_NAME=spoolbeacon
QUART_AUTH_COOKIE_SECURE=true
```

Pull and start:

```bash
docker compose up -d
```

### Option B — From source (GitHub)

```bash
git clone https://github.com/Sytxlabs/SpoolBeacon.git
cd SpoolBeacon
cp .env.example .env   # edit SECRET_KEY and DB_PASSWORD
docker compose up --build -d
```

---

MariaDB starts automatically, migrations run on container start. The app is exposed on `APP_PORT` (default `8080`) — only that port is mapped to the host, MariaDB stays internal to the compose network.

### First admin account

Open `http://your-host:8080/setup` — only available when no users exist yet.

---

## ⬆️ Updating

**Docker Hub install:**

```bash
docker compose pull
docker compose up -d
```

**From source:**

```bash
git pull
docker compose up --build -d
```

Migrations run automatically on restart.

---

## 🛠️ Local Development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install --with-deps chromium
cp .env.example .env   # fill in DB credentials
python migration.py upgrade head
python main.py         # runs on http://localhost:8080
```

Seed sample data:

```bash
python seed.py           # manufacturers, products, purchases, links, rules (idempotent)
python seed.py --reset   # wipe all tables (except users/settings) and re-seed
python seed_shops.py     # ShopRules only, no inventory data
```

---

## ⚙️ Configuration

All runtime settings are managed on the Settings page (`/settings`, admin only) — not via `.env`.

| Section             | What you can configure                                        |
|---------------------|---------------------------------------------------------------|
| Scheduler           | Enable automatic price checks, set interval in minutes        |
| Fetch engine        | `playwright` (default, JS-capable) or `httpx` (faster, no JS) |
| Discord             | Webhook URL, enable/disable, test message                     |
| Email (SMTP)        | Host, port, credentials, TLS, from/to address, test email     |
| Spool code template | Pattern for auto-generated spool codes                        |
| Backup & Restore    | Export full inventory as JSON, import additively (admin only) |

---

## 📈 Price Monitoring

### Built-in Adapters

These shops work out of the box without any manual configuration:

| Shop                    | Method                         |
|-------------------------|--------------------------------|
| `3djake.de`             | CSS selector                   |
| `prusa3d.com`           | JSON-LD                        |
| `anycubic.com`          | Shopify JSON-LD                |
| `eu.store.bambulab.com` | JSON-LD (cloudscraper)         |
| `esun3dstore.com`       | Shopify JSON-LD (cloudscraper) |
| `esun3dstoreeu.com`     | Shopify JSON-LD (cloudscraper) |
| `elegoo.com`            | Shopify og:price:amount        |

To add a new adapter: subclass `BaseAdapter` in `app/shop_adapters/`, implement `extract(html, url) -> AdapterResult`, register in `registry.py` via `_reg(YourAdapter())`.

### ShopRules (generic)

For any other shop: create a rule at `/shop-rules` with domain, CSS price selector, and optional regex — or use the visual point-and-click picker to build one without touching CSS.

---

## 🖨️ Print Board

Navigate to **Prints** in the nav bar (or `/prints/`) for an overview of your print jobs. The list view shows tiles for planned and printing jobs, the filament reserved by open jobs and this month's completed prints. Search by name, job code, spool or notes, filter by status and period, and sort by date, name, filament or cost. Open jobs that together need more filament than a spool has left are marked **filament short**. Click a job for its detail page. Switch to **Board** for a Kanban view grouped into **Planned → Printing → Done** columns.

Hit **+ New Print Job** to plan a new job:

1. Enter an optional print name and notes.
2. Add one or more filament lines — select a spool from the grouped dropdown, enter planned grams. The live preview shows how much is left on that spool.
3. Optionally attach print files: a link to Printables/MakerWorld/Thingiverse/etc., or upload an STL/3MF directly — uploaded files get an in-browser 3D preview (three.js, no external service).
4. Hit **Add to Board** — the job lands in **Planned** with a generated job code (e.g. `PJ-20260803-002`, template configurable under Settings).

Move a card forward with **Start** / **Mark Done**, or back with the reopen button. **Filament is only deducted from the spool once a job is marked Done** — moving it back out of Done restores the weight. Planned/printing jobs can be edited (name, notes, filament lines, files) via the pencil icon; completed jobs are read-only history (reopen first to edit).

Supports multi-filament prints (e.g. dual-extrusion or colour changes mid-print) by adding multiple lines.

---

## 🔌 REST API

SpoolBeacon exposes a versioned JSON API at `/api/v1/`. Interactive documentation (Swagger UI) is available at
`/api/docs` — no login required, just a bearer token.

### Authentication

API keys are managed at `/api-keys` (admin only). Each key is shown **once** at creation time and stored as a SHA-256
hash.

```http
Authorization: Bearer <your-token>
```

### Endpoints

| Method | Path                         | Description                                                                    |
|--------|------------------------------|--------------------------------------------------------------------------------|
| GET    | `/api/v1/health`             | Health check (no auth required)                                                |
| GET    | `/api/v1/manufacturers`      | List all manufacturers                                                         |
| POST   | `/api/v1/manufacturers`      | Create a manufacturer `{"name": "Anycubic", "empty_spool_weight_g": 180}`      |
| PATCH  | `/api/v1/manufacturers/{id}` | Change `empty_spool_weight_g` or `website`                                     |
| GET    | `/api/v1/materials`          | Suggested materials and variants plus all materials in use                     |
| GET    | `/api/v1/products`           | List products — filter with `?manufacturer=`, `?manufacturer_id=`, `?material=`, `?color=`, `?q=` |
| POST   | `/api/v1/products`           | Create a product; `manufacturer_name` creates the manufacturer when unknown    |
| GET    | `/api/v1/products/{id}`      | Product detail including all spools                                            |
| GET    | `/api/v1/spools`             | List spools — filter with `?status=new\|opened\|almost_empty\|empty\|archived` |
| GET    | `/api/v1/spools/{id}`        | Single spool                                                                   |
| PATCH  | `/api/v1/spools/{id}`        | Update `remaining_g`, `rfid_uid`, `secondary_rfid_uid`, `empty_weight_g`, `storage_location`, `notes`, `status`, `purchase_line_id` |
| GET    | `/api/v1/purchases`          | Purchases with lines and assigned spool ids (`?product_id=`)                   |
| POST   | `/api/v1/purchases`          | Record a purchase; `spool_ids` assigns stock spools, the rest is created       |
| GET    | `/api/v1/prints`             | Paginated print jobs (`?page=`, `?per_page=` max 100)                          |
| POST   | `/api/v1/prints`             | Plan a new print job (status `planned`, no weight deducted yet)                |
| PATCH  | `/api/v1/prints/{id}/status` | Move a job between `planned`/`printing`/`done`                                 |
| GET    | `/api/v1/spools/by-code/{code}` | Look up a spool by its spool code                                           |
| GET    | `/api/v1/spools/by-rfid/{uid}` | Look up a spool by its RFID or NFC tag id (primary or secondary tag)          |
| POST   | `/api/v1/spools`             | Create a spool for a product `{"product_id": 3, "gross_g": 1180}`             |
| POST   | `/api/v1/spools/{id}/weigh`  | Gross scale reading `{"gross_g": 1234.5}` → net weight via empty spool weight |
| POST   | `/api/v1/spools/{id}/consume` | Deduct grams `{"used_g": 12.3}`                                             |
| POST   | `/api/v1/scale/readings`     | Store a gross reading when the scale does not know the spool                   |
| POST   | `/api/v1/scale/assign`       | Apply the latest reading (max. 10 min old) to `{"spool_id": 3}`               |
| GET    | `/api/v1/printers`           | Printers with slot → spool assignments                                         |
| PATCH  | `/api/v1/printers/{id}`      | Toggle `{"auto_deduct": false}`                                               |
| PUT    | `/api/v1/printers/{id}/slots/{slot_key}` | Load a spool into a slot `{"spool_id": 3}` (`null` clears it)    |
| POST   | `/api/v1/printers/{id}/usage` | Report print usage per slot — deducted once per `external_id`                 |
| POST   | `/api/v1/printers/{id}/slots/{slot_key}/bambu-sync` | Assign (or auto-create) the RFID spool a Bambu Lab AMS slot reports |
| GET/PATCH | `/api/v1/settings`        | `stock_min_weight_g`, `scale_tolerance_g`, `rfid_auto_create`                  |
| GET    | `/api/v1/ha/state`           | Aggregated snapshot used by the Home Assistant integration                     |

### POST /api/v1/prints body

```json
{
  "print_name": "Benchy",
  "notes": "Optional",
  "lines": [
    {
      "spool_id": 3,
      "used_g": 12.5
    },
    {
      "spool_id": 7,
      "used_g": 4.0
    }
  ]
}
```

The job is created with status `planned`. Spool weight is only deducted once the job is moved to `done` via
`PATCH /api/v1/prints/{id}/status` (`{"status": "done"}`), and spool status auto-updates (new → opened → almost empty →
empty). Moving a job back out of `done` restores the deducted weight.

### Quick example

```bash
TOKEN=your-token-here

# List active spools
curl -H "Authorization: Bearer $TOKEN" http://your-host:8080/api/v1/spools?status=opened

# Log a print job
curl -X POST \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"print_name":"Benchy","lines":[{"spool_id":1,"used_g":6.2}]}' \
  http://your-host:8080/api/v1/prints
```

Full schema and "Try it out" in Swagger UI: `http://your-host:8080/api/docs`

> API keys have no scopes: every valid key can read and write everything, regardless of the role of the
> user who created it. Create a dedicated key per integration and revoke it when it is no longer needed.

---

## 🏠 Home Assistant, Scale & Printers

- **Printers** (`More → Printers`): create a printer with a generic slot layout — any number of feeder units (AMS, MMU, …)
  with N slots each, plus 0–2 external holders (e.g. H2D with two AMS: `ams1-1` … `ams2-4`, `ext-left`, `ext-right`) —
  and assign spools to slots.
- **Empty spool weight**: set it on the manufacturer (default), product or spool. Required for gross scale readings.
- **Settings → Inventory → Stock, Scale & RFID**: minimum stock per spool, scale tolerance and automatic creation of
  RFID spools (all also editable from Home Assistant).
- **Home Assistant**: install `custom_components/spoolbeacon` via HACS (custom repository) — setup, entities,
  services and example automations for Bambu Lab printers and ESPHome scales in [docs/home-assistant.md](docs/home-assistant.md).

---

## ⚠️ Known Limitations

- **Amazon / eBay** not supported — Amazon requires an authenticated session or the Product Advertising API; eBay blocks scraping via Cloudflare
- **Heavy WAFs** (Cloudflare Enterprise) block even cloudscraper — a proxy or official API is needed
- **No direct printer connection** — SpoolBeacon does not talk to printers itself (no Bambu LAN MQTT, Klipper or
  OrcaSlicer). Print usage is reported per slot via the REST API or the Home Assistant integration
- **No mobile app** — web only, mobile-optimised responsive layout

---

## 🩺 Troubleshooting

<details>
<summary><strong>App won't start — <code>Database not initialized</code></strong></summary>

Check DB credentials in `.env`. MariaDB must be reachable and the database must exist.
</details>

<details>
<summary><strong>Migrations fail — <code>Table already exists</code></strong></summary>

Run `python migration.py stamp head` to mark the current state, then migrate.
</details>

<details>
<summary><strong>Playwright checks time out</strong></summary>

Increase `playwright.timeout_ms` in Settings (default: 30 000 ms).
</details>

<details>
<summary><strong>Price not found</strong></summary>

The shop's HTML structure changed. Use the Test button on `/shop-rules` and update the selector/regex.
</details>

<details>
<summary><strong>Setup page unavailable</strong></summary>

`/setup` is locked once a user exists. Add users via `/users` (admin only).
</details>

---

## 🐳 Docker Image

The official image is [`sytxlabs/spoolbeacon`](https://hub.docker.com/r/sytxlabs/spoolbeacon). It is built and published
whenever a GitHub release is published:

| Tag                              | Description                       |
|----------------------------------|-----------------------------------|
| `sytxlabs/spoolbeacon:latest`    | Latest published release          |
| `sytxlabs/spoolbeacon:v<version>` | Pinned release (e.g. `v1.7.0`)   |

```bash
docker pull sytxlabs/spoolbeacon:latest
```

---

## 📄 License

[MIT](LICENSE) — see the LICENSE file for details.
