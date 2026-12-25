# Changelog

All notable changes to SpoolBeacon. Versions match the git tags and the Docker image tags
(`sytxlabs/spoolbeacon:v<version>`).

## [1.12.0] - 2026-12-25

### Added
- **Print job overview**: the Prints tab opens as a list of all print jobs, the Kanban board stays one click away.
  - Tiles for planned and printing jobs, filament reserved by open jobs and jobs done this month (grams and cost).
  - Search by name, job code, spool, product or notes; filter by status and period; sort by date, name,
    filament or cost; 50 jobs per page.
  - Open jobs that together need more filament than a spool has left are marked *filament short*.
  - Each job has a detail page with its filament lines (colour, spool, remaining weight, cost), files, notes,
    dates and status actions.

### Changed
- Status buttons return to the page they were clicked on; saving a job opens its detail page.

## [1.11.1] - 2026-12-25

### Added
- Stocktake: spools in stock that are not on the count list (e.g. created after the stocktake started) are shown
  in a notice with an *Add to list* button. They join the list as not counted. Completing warns while such
  spools are left out, because they would be missing from the report.

## [1.11.0] - 2026-12-25

### Added
- **Stocktake** (`More → Stocktake`): a physical inventory count, e.g. at the end of the year.
  - Starting a stocktake copies every spool in stock into a count list.
  - Count by scanning or typing the spool code or RFID tag. Enter the net or gross weight, or leave it empty
    to confirm the book weight.
  - Counted weights are applied to the spool right away. Spools can be marked as missing or reset.
  - Spools that are not on the list (e.g. archived) are added as *found extra* and return to stock.
  - Filters for not counted, counted, missing and differences, plus a filter by storage location.
  - Completing freezes prices and weights and can archive missing spools.
  - Printable inventory report in the browser with totals by material, value per currency and a signature line.

## [1.10.0] - 2026-12-19

### Added
- **Prices in Home Assistant and the API**: every spool has `purchase_price`, `price_per_kg`, `currency`,
  `price_source` and `remaining_value`.
  - The price comes from the spool's purchase line.
  - A spool without a purchase uses the product's average price per kg (`price_source: product_average`).
  - Shipping is not included.
- **Cost per print**: print job lines store `cost` and `currency` when they are logged, through
  `report_print_usage`, `POST /api/v1/prints` or the web form.
  - Jobs return `total_cost` and `currency`.
  - The print board shows the costs.
- **Assign existing spools to a purchase**:
  - With stock spools listed, the button reads *Save Purchase* instead of *Save Purchase & Create Spools*.
  - The purchase form lists stock spools of the product (no purchase yet, not archived). Ticked spools get the
    purchase's price, and only the rest of the quantity is created as new spools.
  - The edit form attaches and detaches spools.
- `GET /api/v1/purchases` and `POST /api/v1/purchases`. `spool_ids` assigns stock spools.
- `PATCH /api/v1/spools/{id}` accepts `purchase_line_id`.
- Home Assistant:
  - new service `create_purchase`
  - `update_spool` takes `purchase_line_id`
  - new spool sensor attributes for prices
  - new sensor *Stock value* per currency
  - slot selects show the loaded spool's `price_per_kg`, so templates can estimate the cost of a running print

### Fixed
- *Create spools* on a purchase line counted all spools of the product instead of the spools of that line, so it
  could create too few spools.

### Changed
- OpenAPI spec version 1.4.0.

### Upgrade notes
- Database migration `a8b9c0d1e2f3` runs automatically on container start.
- Print jobs logged before this version have no cost.

## [1.9.0] - 2026-12-10

### Added
- **Create products via the API**: `POST /api/v1/products`
  - takes the same fields as the *New filament* form
  - pass `manufacturer_id`, or `manufacturer_name` to create the manufacturer when it is unknown
  - idempotent: an existing match is returned with `created: false`
- **Second tag per spool**: new `secondary_rfid_uid` field, e.g. for NFC stickers
  - `GET /api/v1/spools/by-rfid/{uid}` and Bambu AMS sync find spools by either tag
  - tag ids are stored upper-case without separators
- `PATCH /api/v1/spools/{id}` also changes `rfid_uid`, `secondary_rfid_uid`, `empty_weight_g`, `storage_location`,
  `notes` and `status`.
- `POST /api/v1/manufacturers` and `PATCH /api/v1/manufacturers/{id}` (default empty spool weight).
- `GET /api/v1/materials`.
- `GET /api/v1/products` filters: `manufacturer_id`, `manufacturer`, `material`, `color`, `q`.
- Products in the API include `empty_spool_weight_g`, `filament_code`, `display_name` and `notes`.
- Home Assistant:
  - new services: `create_product`, `update_spool`, `list_products`, `list_manufacturers`, `list_materials`
  - new events: `spoolbeacon_spool_created`, `spoolbeacon_spool_updated`, `spoolbeacon_product_created`
  - new spool sensor attributes: `product_id` and `secondary_rfid_uid`
  - `create_spool` takes `secondary_rfid_uid` and `notes`
- More material suggestions in the filament form, e.g. PCTG, PPA-CF, PPS-CF, PAHT-CF, PET-CF, BVOH, ABS-GF, and
  variants such as Marble, Glow, Dual-Color PLA.

### Changed
- OpenAPI spec version 1.3.0. Backup export/import includes `secondary_rfid_uid`.
- Home Assistant: printer and spool devices link to the SpoolBeacon hub by device id on HA 2026.12 and later
  (`via_device` is deprecated there).

### Upgrade notes
- Database migration `f7a8b9c0d1e2` runs automatically on container start.
- `PATCH /api/v1/spools/{id}` no longer requires `remaining_g`. Existing calls that send it work as before.

## [1.8.0] - 2026-12-06

### Added
- **RFID spools**:
  - new `rfid_uid` field on spools (unique, editable on the spool form)
  - new `filament_code` field on products (e.g. Bambu Lab `GFA00`)
  - `GET /api/v1/spools/by-rfid/{uid}`
- **Bambu Lab AMS sync**: `POST /api/v1/printers/{id}/slots/{slot_key}/bambu-sync`
  - assigns the spool with the reported `tray_uuid` to the slot
  - with *auto-create RFID spools* on, creates unknown spools including the product (matched by filament code and
    color, named with an English color name)
  - ignores spools without RFID
  - never overwrites the stored weight of a known spool; returns a hint when the printer estimate differs by more
    than the scale tolerance
- `POST /api/v1/spools`: create a spool for an existing product, from net weight or a gross scale reading.
- New setting *Create RFID spools automatically* (`rfid.auto_create`, off by default), in the UI, the API
  (`rfid_auto_create`) and Home Assistant (switch).
- Home Assistant: services `sync_bambu_slot` and `create_spool`, switch *Auto-create RFID spools*, `rfid_uid` spool
  attribute.

### Changed
- OpenAPI spec version 1.2.0. Backup export/import includes `rfid_uid` and `filament_code`.

### Upgrade notes
- Database migration `e6f7a8b9c0d1` runs automatically on container start.

## [1.7.0] - 2026-12-06

### Added
- Home Assistant integration icon and logo (`custom_components/spoolbeacon/brand/`, light and dark variants), shown
  by Home Assistant 2026.x without a brands-repository entry.

### Changed
- Printer slot layouts are now generic instead of model-specific presets. Set the number of feeder units (AMS, MMU, …),
  the slots per unit and 0–2 external holders. *Add slots* extends an existing printer, e.g. with a second AMS.
  Existing slots are kept.

## [1.6.0] - 2026-12-06

### Added
- **Home Assistant integration** (`custom_components/spoolbeacon`, installable via HACS as a custom repository):
  - sensors: remaining weight and fill level per spool, spools below minimum, total per material
  - selects: one per printer slot
  - switches: auto deduction per printer
  - numbers: minimum stock and scale tolerance
  - services: `set_weight`, `consume`, `assign_spool`, `report_print_usage`, `scale_reading`, `assign_scale_reading`
  - see [docs/home-assistant.md](docs/home-assistant.md)
- **Scale support**:
  - empty-spool (tare) weight per manufacturer, product or spool
  - `POST /api/v1/spools/{id}/weigh` turns a gross reading into net weight, with a configurable tolerance
  - `POST /api/v1/scale/readings` and `POST /api/v1/scale/assign` for scales that don't know the spool
- **Printers & slots**:
  - new *Printers* page with slot presets (Bambu Lab H2D with 1 or 2 AMS, single AMS, single holder)
  - slot → spool mapping
  - auto deduction toggle per printer
- **Print usage reports**: `POST /api/v1/printers/{id}/usage` deducts grams per slot. It is idempotent per
  `external_id` and proportional to progress for failed or cancelled prints.
- **Settings**: minimum stock per spool and scale tolerance, in the UI and via `GET/PATCH /api/v1/settings`.
- **Other API additions**:
  - `GET /api/v1/spools/by-code/{code}`
  - `POST /api/v1/spools/{id}/consume`
  - `GET /api/v1/printers`, `PATCH /api/v1/printers/{id}`, `PUT /api/v1/printers/{id}/slots/{slot_key}`
  - `GET /api/v1/ha/state`
  - spool responses now include colors, the effective empty weight and the last update source
- **CI**: hassfest and HACS validation for the integration.

### Changed
- All remaining-weight updates go through one code path. `PATCH /api/v1/spools/{id}` now clamps to the
  initial weight.
- Backup export/import includes empty-spool weights.
- OpenAPI spec version 1.1.0.

### Fixed
- Docker build: install `libatomic1`, which the Playwright driver needs.
- Pin `selectolax<1.0`. Version 1.0 removed the `selectolax.parser` backend that SpoolBeacon uses.
- Pylint check: allow loading the compiled `selectolax` extension.

### Upgrade notes
- Database migration `d5e6f7a8b9c0` runs automatically on container start.
- Set the empty-spool weight on your manufacturers before you use gross scale readings.
