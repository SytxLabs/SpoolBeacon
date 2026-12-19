# Home Assistant integration

SpoolBeacon ships a custom integration in `custom_components/spoolbeacon`. It polls the SpoolBeacon REST API every
60 seconds. It needs no MQTT broker and no cloud.

## Install

1. In SpoolBeacon, open **Admin → API Keys** and create a key, e.g. `home-assistant`. Copy it now: it is shown only once.
2. In HACS, open **⋮ → Custom repositories**. Add `https://github.com/SytxLabs/SpoolBeacon` with type **Integration**,
   then install **SpoolBeacon** and restart Home Assistant.
   Without HACS, copy `custom_components/spoolbeacon` into your HA `config/custom_components/` folder instead.
3. Open **Settings → Devices & services → Add integration → SpoolBeacon**. Enter the base URL
   (e.g. `http://192.168.1.20:8080`) and the API key.

> API keys have no scopes, so every key can read and write everything. Use a dedicated key for Home Assistant.

## Entities

| Entity | Type | Notes |
|---|---|---|
| `<spool> Remaining` | sensor (g) | One device per active spool. Attributes: `spool_id`, `spool_code`, `product_id`, `rfid_uid`, `secondary_rfid_uid`, `material`, `manufacturer`, `color_name`, `color_hex`, `color_hex_2`, `storage_location`, `status`, `fill_percent`, `empty_weight_g`, `below_min`, `purchase_line_id`, `purchase_price`, `price_per_kg`, `currency`, `price_source`, `remaining_value` |
| `<spool> Fill level` | sensor (%) | |
| `SpoolBeacon Spools below minimum` | sensor | Count of spools under the minimum stock. Attributes list the spools |
| `SpoolBeacon Total <material>` | sensor (g) | Remaining grams per material, excluding archived spools |
| `SpoolBeacon Stock value <currency>` | sensor (monetary) | Value of the remaining filament at purchase prices, one per currency |
| `<printer> <slot>` | select | Which spool is loaded in the slot. Changing it calls SpoolBeacon. Attributes: `spool_id`, `material`, `color_hex`, `remaining_weight_g`, `price_per_kg`, `currency` |
| `<printer> Auto deduct usage` | switch (config) | When off, usage reports for this printer are ignored |
| `SpoolBeacon Minimum stock per spool` | number (config, g) | `0` disables the low-stock count |
| `SpoolBeacon Scale tolerance` | number (config, g) | Gross readings closer than this to the stored weight are ignored |
| `SpoolBeacon Auto-create RFID spools` | switch (config) | Create unknown RFID spools reported by `sync_bambu_slot`. Off by default |

Spools that are archived or deleted in SpoolBeacon become `unavailable`. You can remove their devices manually.

## Services

| Service | Fields |
|---|---|
| `spoolbeacon.set_weight` | `spool_id`, `weight_g`, `mode` (`net` or `gross`) |
| `spoolbeacon.consume` | `spool_id`, `used_g` |
| `spoolbeacon.assign_spool` | `printer_id`, `slot_key`, `spool_id` (omit to clear the slot) |
| `spoolbeacon.scale_reading` | `gross_g`: stores a reading without a spool |
| `spoolbeacon.assign_scale_reading` | `spool_id`: applies the latest reading (max. 10 minutes old) |
| `spoolbeacon.sync_bambu_slot` | `printer_id`, `slot_key`, `tray_uuid`, `name`, `type`, `filament_id`, `color`, `tray_weight`, `remain`, `filament_diameter` |
| `spoolbeacon.create_product` | `manufacturer_id` or `manufacturer_name` (created when unknown), `name`, `material`, `color_name`, optional `color_hex`, `dual_color`, `color_name_2`, `color_hex_2`, `diameter_mm`, `nominal_weight_g`, `empty_spool_weight_g`, `manufacturer_empty_spool_weight_g`, `filament_code`, `notes`. Returns the existing product when it already exists (`created: false`) |
| `spoolbeacon.create_spool` | `product_id`, optional `initial_weight_g`, `remaining_weight_g` or `gross_g`, `empty_weight_g`, `rfid_uid`, `secondary_rfid_uid`, `storage_location`, `notes`. Returns the new spool with `id` and `spool_code` |
| `spoolbeacon.update_spool` | `spool_id`, optional `remaining_weight_g`, `empty_weight_g`, `rfid_uid`, `secondary_rfid_uid`, `storage_location`, `notes`, `status`, `purchase_line_id`. Empty text clears a field |
| `spoolbeacon.create_purchase` | `product_id`, `unit_price`, `shop_name`, optional `quantity`, `spool_ids` (stock spools to assign), `create_spools`, `spool_weight_g`, `purchase_date`, `order_number`, `shipping_price`, `currency`, `lot_number`, `notes`. Returns the purchase with its line and spool ids |
| `spoolbeacon.list_products` | Optional filters `manufacturer_id`, `manufacturer`, `material`, `color` (name part or `#hex`), `query` (name part). Response only |
| `spoolbeacon.list_manufacturers` | Response only. Includes each manufacturer's `empty_spool_weight_g` |
| `spoolbeacon.list_materials` | Response only. Suggested materials and variants plus every material in use |
| `spoolbeacon.report_print_usage` | `printer_id`, `usage` (list of `{slot_key, used_g}`), `status`, `progress_pct`, `external_id`, `print_name`. The response's `job` has `total_cost` and `currency` |

Every service also takes `config_entry_id`, which you need only if you run several SpoolBeacon instances. Each service
returns the API response, so you can use `response_variable` in scripts. The `list_*` services must be called with a
`response_variable`.

## Events

| Event | Fired when | Data |
|---|---|---|
| `spoolbeacon_spool_created` | A spool is created through `create_spool`, or a new spool shows up in the next poll (e.g. created in the web UI) | The spool as returned by the API, plus `config_entry_id` |
| `spoolbeacon_spool_updated` | `update_spool` changed a spool | Same as above |
| `spoolbeacon_product_created` | `create_product` created a new product | The product, plus `config_entry_id` |

Each spool fires `spoolbeacon_spool_created` once, even when both the service and the next poll see it.

## Prices and print costs

A spool's price comes from its purchase: `price_per_kg` is the purchase line's unit price divided by its spool weight.
A spool without a purchase uses the product's average price per kg over all its purchases
(`price_source: product_average`). Shipping is not included.

To give spools you created through Home Assistant a price, record the purchase with `create_purchase` and list
them in `spool_ids`, or tick them under **Existing Spools** in the web purchase form. Only the rest of the quantity
is created as new spools, so you get no duplicates. `update_spool` with `purchase_line_id` moves a single spool.

`report_print_usage` stores the cost of each print. This is the cost of the print that just ended:

```yaml
- service: spoolbeacon.report_print_usage
  data: { ... }
  response_variable: result
- service: notify.notify
  data:
    message: "Print cost {{ result.job.total_cost }} {{ result.job.currency }}"
```

While a print is running, estimate its cost from the planned weight and the slot's price:

```yaml
template:
  - sensor:
      - name: "H2D current print cost"
        unit_of_measurement: "EUR"
        state: >
          {{ (states('sensor.h2d_print_weight') | float(0)
              * state_attr('select.h2d_ams_1_slot_1', 'price_per_kg') | float(0) / 1000) | round(2) }}
```

## Tags: vendor RFID and NFC stickers

A spool has two tag fields:

- `rfid_uid`: the vendor RFID id, e.g. the Bambu Lab `tray_uuid` (set by `sync_bambu_slot`).
- `secondary_rfid_uid`: any extra tag, e.g. the 7-byte UID of an NFC sticker you put on the spool.

`GET /api/v1/spools/by-rfid/{uid}` finds a spool by either field. Tag ids are stored in upper case without
separators, so `04:85:59:0A:13:6F:80` and `0485590a136f80` are the same tag. A tag can belong to one spool only.

Printer IDs are shown on the **Printers** page in SpoolBeacon. Slot keys are shown under each slot. Spool IDs are
the `spool_id` attribute of the remaining-weight sensor.

## Setup in SpoolBeacon

1. **More → Printers**: add your printer and describe its slot layout. Set the number of feeder units (AMS, MMU, …),
   the slots per unit and the external holders. A Bambu Lab H2D with two AMS is *AMS · 2 units · 4 slots · two
   external holders*. That gives `ams1-1` … `ams1-4`, `ams2-1` … `ams2-4`, `ext-left` and `ext-right`. You can add
   another unit later with *Add slots*, or add and remove single slots.
2. Set the **empty spool weight** on each manufacturer, as the default for all of its products. You can override
   it on a product or a single spool. Weigh one empty spool of each brand to get the value.
3. **Settings → Inventory → Stock & Scale**: set the minimum stock and the scale tolerance, or change them later
   from HA.

## Example: ESPHome scale

Option A sends the reading through HA. First, the scale sensor triggers an automation that stores the reading:

```yaml
automation:
  - alias: "Spool scale: store reading"
    trigger:
      - platform: state
        entity_id: sensor.spool_scale_weight
        for: "00:00:03"          # wait until the value has settled
    condition:
      - condition: numeric_state
        entity_id: sensor.spool_scale_weight
        above: 50                # ignore an empty scale
    action:
      - service: spoolbeacon.scale_reading
        data:
          gross_g: "{{ states('sensor.spool_scale_weight') | float }}"
```

Then pick the spool on the dashboard and apply the reading, for example with this script behind a button:

```yaml
script:
  assign_weighing:
    alias: "Assign last weighing"
    fields:
      spool_id:
        selector:
          number: { min: 1, mode: box }
    sequence:
      - service: spoolbeacon.assign_scale_reading
        data:
          spool_id: "{{ spool_id }}"
```

If the spool is already known, for example because the QR label was scanned, skip the stored reading and call
`spoolbeacon.set_weight` with `mode: gross` directly.

Option B lets ESPHome post straight to SpoolBeacon with
[`http_request`](https://esphome.io/components/http_request.html). The request is
`POST /api/v1/scale/readings` with the body `{"gross_g": <value>}` and the header `Authorization: Bearer <key>`.

## Example: Bambu Lab print finished → deduct usage

SpoolBeacon does not talk to the printer. Home Assistant reports the grams per slot when a print ends. The entity
names below are placeholders: check what your Bambu Lab integration actually provides (print status, task name,
progress, print weight, active tray) and adapt the templates.

```yaml
automation:
  - alias: "H2D: report filament usage to SpoolBeacon"
    trigger:
      - platform: state
        entity_id: sensor.h2d_print_status
        to: ["finish", "failed"]
    action:
      - service: spoolbeacon.report_print_usage
        data:
          printer_id: 1
          external_id: "{{ states('sensor.h2d_task_id') }}"     # same job is never deducted twice
          print_name: "{{ states('sensor.h2d_task_name') }}"
          status: "{{ 'done' if trigger.to_state.state == 'finish' else 'failed' }}"
          progress_pct: "{{ states('sensor.h2d_print_progress') | float(100) }}"
          usage:
            # Single-colour print: total weight from the active slot.
            - slot_key: "ams1-1"
              used_g: "{{ states('sensor.h2d_print_weight') | float(0) }}"
```

For multi-colour prints, send one `usage` entry per slot. For a failed or cancelled print, send the full planned
grams per slot. SpoolBeacon scales them by `progress_pct`. Slots without a spool are skipped and listed in the
response.

Turn the printer's **Auto deduct usage** switch off to pause deduction. While it is off, reports are acknowledged
and ignored.

## Example: recognise Bambu Lab RFID spools

The Bambu Lab integration exposes one sensor per AMS slot. Its attributes include `tray_uuid`, `name`, `type`,
`filament_id`, `color`, `tray_weight` and `remain`. Call `spoolbeacon.sync_bambu_slot` whenever a slot changes:

- **Known `tray_uuid`**: the spool is assigned to the slot. Its stored weight is kept, because scale and deductions
  are more accurate than the printer's estimate. The response contains `remaining_hint` when the estimate differs by
  more than the scale tolerance.
- **Unknown `tray_uuid`**: with *Auto-create RFID spools* on, SpoolBeacon creates the product under "Bambu Lab"
  (matched by `filament_id` and color) and the spool, then assigns it. With the switch off, nothing is created.
- **Empty or all-zero `tray_uuid`** (third-party spool): ignored, the slot stays as it is. Assign it by hand.

Adapt the entity IDs to your printer. One trigger per slot, mapped to SpoolBeacon slot keys:

```yaml
automation:
  - alias: "H2D: sync AMS slots with SpoolBeacon"
    mode: queued
    trigger:
      - platform: state
        entity_id: sensor.h2d_ams_1_slot_1
        attribute: tray_uuid
        id: ams1-1
      - platform: state
        entity_id: sensor.h2d_ams_1_slot_4
        attribute: tray_uuid
        id: ams1-4
      # … one trigger per slot, e.g. id: ams2-1, ext-left, ext-right
    action:
      - service: spoolbeacon.sync_bambu_slot
        data:
          printer_id: 1
          slot_key: "{{ trigger.id }}"
          tray_uuid: "{{ trigger.to_state.attributes.tray_uuid | default('') }}"
          name: "{{ trigger.to_state.attributes.name | default('') }}"
          type: "{{ trigger.to_state.attributes.type | default('') }}"
          filament_id: "{{ trigger.to_state.attributes.filament_id | default('') }}"
          color: "{{ trigger.to_state.attributes.color | default('') }}"
          tray_weight: "{{ trigger.to_state.attributes.tray_weight | default(1000) }}"
          remain: "{{ trigger.to_state.attributes.remain | default(-1) }}"
          filament_diameter: "{{ trigger.to_state.attributes.filament_diameter | default(1.75) }}"
```

To match RFID spools to products you already created by hand, set the product's **Vendor filament code** (e.g.
`GFA00`) and exact color hex in SpoolBeacon. Otherwise a new product is created.

## Example: new spool from an NFC tag and the scale

Put the spool on the scale and hold its NFC sticker to the reader. A known tag updates the weight. An unknown tag
creates the product (if needed) and the spool in one go, then weighs it. This script expects the tag UID, the gross
weight and the selections from your own dialog:

```yaml
script:
  spoolbeacon_new_spool:
    fields:
      tag: {}
      gross_g: {}
      manufacturer: {}
      name: {}
      material: {}
      color_name: {}
      color_hex: {}
    sequence:
      - service: spoolbeacon.create_product
        data:
          manufacturer_name: "{{ manufacturer }}"
          name: "{{ name }}"
          material: "{{ material }}"
          color_name: "{{ color_name }}"
          color_hex: "{{ color_hex }}"
        response_variable: product
      - service: spoolbeacon.create_spool
        data:
          product_id: "{{ product.id }}"
          gross_g: "{{ gross_g }}"
          secondary_rfid_uid: "{{ tag }}"
        response_variable: spool
      - service: notify.notify
        data:
          message: "Created {{ spool.spool_code }} with {{ spool.remaining_weight_g }} g"
```

`create_spool` needs an empty spool weight to convert `gross_g`: set it on the manufacturer (e.g. 208 g), the
product, or pass `empty_weight_g`. To fill your dialog, use `spoolbeacon.list_manufacturers`,
`spoolbeacon.list_materials` and `spoolbeacon.list_products` with a `response_variable`. To add a sticker to a
spool that already exists, call `spoolbeacon.update_spool` with `spool_id` and `secondary_rfid_uid`.

## Example: low-stock notification

```yaml
automation:
  - alias: "SpoolBeacon: low stock"
    trigger:
      - platform: numeric_state
        entity_id: sensor.spoolbeacon_spools_below_min
        above: 0
    action:
      - service: notify.notify
        data:
          title: "Filament running low"
          message: >
            {{ state_attr('sensor.spoolbeacon_spools_below_min', 'spools') | join(', ') }}
```
