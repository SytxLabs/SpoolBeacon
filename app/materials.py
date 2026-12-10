"""Suggested filament materials and variants for forms and the API (material stays free text)."""

KNOWN_MATERIALS: tuple[str, ...] = (
    # PLA family
    "PLA", "PLA+", "PLA 2.0", "PLA-CF", "PLA-GF", "Silk PLA", "Matte PLA", "Marble PLA", "Glow PLA",
    "Wood PLA", "Metal PLA", "Sparkle PLA", "Galaxy PLA", "Translucent PLA", "Dual-Color PLA",
    "Tri-Color PLA", "High-Speed PLA", "PLA Tough",
    # PETG / PCTG
    "PETG", "PETG-CF", "PETG-GF", "PETG HF", "Translucent PETG", "PCTG", "PET-CF",
    # ABS / ASA
    "ABS", "ABS-CF", "ABS-GF", "ASA", "ASA-CF",
    # flexible
    "TPU", "TPU 95A", "TPU 90A", "TPU 85A", "TPE",
    # engineering
    "PA", "PA6", "PA12", "PA-CF", "PA-GF", "PAHT-CF", "PA6-CF", "PA6-GF", "PPA-CF", "PPA-GF",
    "PC", "PC-CF", "PC-ABS", "PP", "PP-CF", "PP-GF", "PPS", "PPS-CF", "PEEK", "PEKK", "PEI", "PVDF",
    # support
    "PVA", "BVOH", "HIPS", "Support for PLA", "Support for PA/PET",
)
