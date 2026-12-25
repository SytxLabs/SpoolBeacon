# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
# Run dev server
python main.py

# Migrations — always run after creating a migration file
python migration.py upgrade head
python migration.py revision -m "describe_change"   # autogenerates from models
python migration.py downgrade -1
python migration.py current

# Seed sample data (idempotent)
python seed.py           # full demo data: manufacturers, products, purchases, links, rules
python seed.py --reset   # clears all tables except users/app_settings first
python seed_shops.py     # ShopRules only, no inventory data (open-source safe)

# Docker
docker compose up --build

# Rebuild Tailwind CSS after editing a template or app/static/css/input.css
# (compiled output app/static/css/tailwind.css is committed, no CDN/Node dependency at runtime)
tailwindcss -i ./app/static/css/input.css -o ./app/static/css/tailwind.css --minify
tailwindcss -i ./app/static/css/input.css -o ./app/static/css/tailwind.css --watch   # during active CSS work
```

No test suite, no linter config exists (Pylint config in `.pylintrc`, run manually: `pylint app`).

## Architecture

**Stack:** Quart 0.20 (async Flask), SQLAlchemy 2.x async, asyncmy (MariaDB), Alembic, Jinja2, Tailwind CSS v4 (locally built, committed output, no CDN), APScheduler, httpx, selectolax, cloudscraper, Playwright.

**App factory:** `app/__init__.py` → `create_app()`. Registers blueprints, CSRF middleware, scheduler, error handlers (403/404/500), and a context processor that injects `current_user`, `csrf_token`, `nav_alert_count`, `is_admin` into every template.

**DB session:** Always use `async with get_db() as session:`. The context manager auto-commits on clean exit, rolls back on exception.

**Static files:** `app/static/` — served at `/static/`. Logo at `app/static/img/logo.png`, referenced via `url_for('static', filename='img/logo.png')`.

**CSS/Tailwind:** No CDN, no Node.js at runtime. `app/static/css/input.css` is the Tailwind v4 source (`@theme` block holds the custom `gray` palette + font, `@layer components` holds `.card`/`.btn-*`/`.badge-*`/`.nav-link-*` etc. — v4 forbids `@apply`-ing one custom component class from another, so related classes share a grouped selector instead). `app/static/css/tailwind.css` is the committed, built output referenced via `<link>` in every full-page template (`base.html`, `auth/login.html`, `auth/setup.html`, `inventory/spool_label.html`). Rebuild with the standalone Tailwind CLI (no npm install needed): `curl -sL -o tailwindcss https://github.com/tailwindlabs/tailwindcss/releases/latest/download/tailwindcss-linux-x64 && chmod +x tailwindcss`, then the commands above. Commit the rebuilt `tailwind.css` alongside any template/class change.

**Blueprints / routes:**

| Blueprint | Prefix | File |
|---|---|---|
| `auth_bp` | `/login`, `/logout`, `/setup` | `routes/auth.py` |
| `dashboard_bp` | `/dashboard` | `routes/dashboard.py` |
| `inventory_bp` | `/inventory` | `routes/inventory.py` |
| `shop_rules_bp` | `/shop-rules` | `routes/shop_rules.py` |
| `settings_bp` | `/settings` | `routes/settings.py` |
| `users_bp` | `/users` | `routes/users.py` |
| `health_bp` | `/health` | `routes/health.py` |
| `printers_bp` | `/printers` | `routes/printers.py` |
| `stocktake_bp` | `/stocktake` | `routes/stocktake.py` |
| `api_bp` | `/api/v1/...` | `routes/api.py` (bearer API keys, CSRF-exempt, spec in `app/openapi.yaml`) |

**Error templates:** `app/templates/errors/{403,404,500}.html` — extend `base.html`.

**Models and their relationships:**

```
Manufacturer → FilamentProduct ← PurchaseLine ← Purchase
FilamentProduct → Spool (via purchase_line_id)
FilamentProduct → ShopLink → PriceSnapshot
                  ShopLink → PriceAlertEvent
Printer → PrinterSlot (slot_key e.g. "ams1-1") → Spool (spool_id, one slot per spool)
ScaleReading (gross weight without a spool, applied via /api/v1/scale/assign)
Stocktake → StocktakeItem → Spool (copied spool fields, SET NULL on spool delete)
ShopRule  (domain-keyed scraping config, matched to ShopLink by URL domain)
AppSetting (key/value table for all runtime config: scheduler, notifications, engine)
```

**Price check flow:**
1. Scheduler (`app/scheduler.py`, APScheduler 1-min heartbeat) or manual `/check` POST triggers `check_price()` in `app/price_check_service.py`
2. Domain resolved from `urlparse(link.url).hostname.removeprefix("www.")`
3. Fetch engine chosen: adapter's `fetch_engine` overrides `check.engine` AppSetting (`playwright` default / `httpx` / `cloudscraper`)
4. If registered adapter exists for domain → `adapter.extract(html, url)` → `AdapterResult`; else fall back to `ShopRule` CSS selector + regex
5. `PriceSnapshot` saved; `alert_service.maybe_create_alerts()` creates/auto-resolves `PriceAlertEvent`

**Shop adapters** (`app/shop_adapters/`): Subclass `BaseAdapter`, set `domain` and optionally `fetch_engine = "cloudscraper"`, implement `extract(html, url) → AdapterResult`. Register in `registry.py` via `_reg(YourAdapter())`. Currently registered: `3djake.de`, `prusa3d.com`, `anycubic.com`, `eu.store.bambulab.com`, `esun3dstore.com`, `esun3dstoreeu.com`, `elegoo.com`.

**Price parsing:** `parse_price()` in `routes/shop_rules.py` handles Currency formats, plus JSON-LD key fragments. Import from there when needed elsewhere.

**Spool weights:** All remaining-weight changes go through `apply_remaining()` in `app/spool_service.py` (clamps to 0..initial, sets `last_weight_update_*`, derives status). Empty-spool (tare) weight resolves spool → product → manufacturer via `effective_empty_weight()`. Gross scale readings use `net_from_gross()`; the `scale.tolerance_g` setting suppresses tiny changes.

**Prices:** `app/pricing.py` derives a spool's price from its `purchase_line`, falling back to the product's weighted average per kg; add `spool_price_options()` to spool queries that report prices (it never lazy-loads). `PrintJobLine.cost`/`currency` are frozen when a line is created (`usage_cost()`). The print overview (`routes/prints.py` index/detail) uses `job_date`, `filament_shortages` and `board_stats` from `app/print_job_service.py`; status/file forms post a `next` URL (`_next_url`, `/prints` paths only). Purchase lines can take over existing stock spools (`app/purchase_service.py`: `stock_spools`, `resolve_link_ids`, `create_line_spools`).

**Stocktake:** `app/stocktake_service.py`. Starting copies all spools in stock into `StocktakeItem` rows. Counting applies the weight right away via `apply_remaining(source="stocktake")` and resets `expected_g` to the book weight at that moment. Completing freezes `price_per_kg`/`currency` per item for the report (`/stocktake/<id>/report`, a standalone printable page). Only one stocktake can be open at a time.

**Home Assistant:** HACS integration lives in `custom_components/spoolbeacon` (polls `GET /api/v1/ha/state`). Print usage arrives via `POST /api/v1/printers/{id}/usage` (slot_key → spool, idempotent per `external_id`, respects `Printer.auto_deduct`). Docs: `docs/home-assistant.md`. Keep `openapi.yaml`, README API table and the integration in sync when changing these endpoints.

**RFID:** `Spool.rfid_uid` and `Spool.secondary_rfid_uid` (e.g. NFC sticker; each unique across both columns via `rfid_owner()`, look up with `rfid_match()`; normalised upper-case without separators; empty/all-zero = no tag) and `FilamentProduct.filament_code`. Material suggestions live in `app/materials.py` (`KNOWN_MATERIALS`, used by the filament form and `GET /api/v1/materials`). Bambu Lab AMS slot data is handled in `app/rfid_service.py` (`sync_bambu_slot`), exposed via `POST /api/v1/printers/{id}/slots/{slot_key}/bambu-sync`; creation of unknown spools is gated by the `rfid.auto_create` setting. Spools created outside purchases use `create_spool()` in `app/spool_service.py`.

**Notification settings:** Stored in `AppSetting` key/value rows. Access via `app/settings_service.py` (`get_all` / `set_many`). Send via `app/notification_service.py`. Keys: `discord.enabled`, `discord.webhook_url`, `smtp.*`.

## Key conventions

**Language:** All code and user-facing text must be English — no Other Language words anywhere in this repo (open-source on GitHub). This includes flash messages, validation errors, log messages, notification/email/Discord copy, comments, and seed data.

**CSRF:** Every state-changing form needs `<input type="hidden" name="_csrf_token" value="{{ csrf_token() }}">`. The `before_request` hook validates it on POST/PUT/PATCH/DELETE. JSON requests (content-type contains `json`) are exempt.

**Admin guard:** `@admin_required` is defined in both `routes/settings.py` and `routes/users.py`. Stack after `@login_required`. Use the one from the same file to avoid cross-import.

**Form pattern:** Templates use a `fval(name, default)` Jinja macro to populate inputs from either form re-post data, existing model, or default — in that priority order. Follow this pattern for all forms.

**Card headers:** Inside `.card` elements, use `<div class="pb-3 border-b border-gray-800"><p class="text-sm font-medium text-gray-200">Title</p></div>` as the section header — not `<h2 class="section-label">`. Labels inside cards use `text-xs text-gray-400`.

**Nested forms:** Never nest `<form>` inside another `<form>` (invalid HTML). For action buttons that need separate POST targets (test/delete), place those forms outside the main form and reference them via the HTML5 `form="form-id"` attribute on the button.

**Secret fields (webhook URL, SMTP password):** Never display stored value in input. Submit empty = keep existing value. The POST handler in `routes/settings.py` shows the pattern.

**Migrations:** `alembic.ini` uses file template `YYYYMMDD_HHMM_<rev>_<slug>`. `migrations/env.py` imports `app.models` to populate `Base.metadata` for autogenerate. Always run `python migration.py upgrade head` after creating a migration file.

**Scheduler:** APScheduler always starts (1-min heartbeat). Enabled/interval are controlled via `AppSetting` (`scheduler.enabled`, `scheduler.interval_minutes`, `scheduler.min_interval_minutes`) — set via the settings page, not ENV. `apply_settings()` in `app/scheduler.py` updates in-memory state immediately after save.

**Spool codes:** Auto-generated using the template in `AppSetting` key `spool.code_template` (default: `SB-{product_id}-{line_id}-{timestamp}-{seq:02d}`). The `{seq}` counter is product-scoped (counts all existing spools for the product, not just the current line). `remaining_weight_g` allows 0 (empty spool); validation rejects negative values only.
