"""Constants for the SpoolBeacon integration."""
from datetime import timedelta

DOMAIN = "spoolbeacon"

DEFAULT_SCAN_INTERVAL = timedelta(seconds=60)

# Select option shown for a printer slot without a spool.
EMPTY_SLOT_OPTION = "(empty)"

ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_SPOOL_ID = "spool_id"
ATTR_WEIGHT_G = "weight_g"
ATTR_MODE = "mode"
ATTR_USED_G = "used_g"
ATTR_PRINTER_ID = "printer_id"
ATTR_SLOT_KEY = "slot_key"
ATTR_GROSS_G = "gross_g"
ATTR_EXTERNAL_ID = "external_id"
ATTR_PRINT_NAME = "print_name"
ATTR_STATUS = "status"
ATTR_PROGRESS_PCT = "progress_pct"
ATTR_USAGE = "usage"
ATTR_TRAY_UUID = "tray_uuid"
ATTR_PRODUCT_ID = "product_id"

# Bambu Lab AMS tray attributes forwarded by sync_bambu_slot.
BAMBU_TRAY_FIELDS = (
    "tray_uuid", "tag_uid", "name", "type", "filament_id", "color", "tray_weight", "remain", "filament_diameter",
)

SERVICE_SET_WEIGHT = "set_weight"
SERVICE_CONSUME = "consume"
SERVICE_ASSIGN_SPOOL = "assign_spool"
SERVICE_REPORT_PRINT_USAGE = "report_print_usage"
SERVICE_SCALE_READING = "scale_reading"
SERVICE_ASSIGN_SCALE_READING = "assign_scale_reading"
SERVICE_SYNC_BAMBU_SLOT = "sync_bambu_slot"
SERVICE_CREATE_SPOOL = "create_spool"
SERVICE_UPDATE_SPOOL = "update_spool"
SERVICE_CREATE_PRODUCT = "create_product"
SERVICE_LIST_PRODUCTS = "list_products"
SERVICE_LIST_MANUFACTURERS = "list_manufacturers"
SERVICE_LIST_MATERIALS = "list_materials"
SERVICE_CREATE_PURCHASE = "create_purchase"

# Bus events; event data carries the spool or product as returned by the API plus config_entry_id.
EVENT_SPOOL_CREATED = f"{DOMAIN}_spool_created"
EVENT_SPOOL_UPDATED = f"{DOMAIN}_spool_updated"
EVENT_PRODUCT_CREATED = f"{DOMAIN}_product_created"
