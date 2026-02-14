"""Revenue import helpers (manual + CSV exports)."""

from __future__ import annotations

import csv
from pathlib import Path

from openmiao.business.models import RevenueRecord


def _to_float(value: str | float | int | None) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    cleaned = str(value).strip().replace("$", "").replace(",", "")
    if not cleaned:
        return 0.0
    return float(cleaned)


def _pick_value(row: dict[str, str], *candidates: str, default: str = "") -> str:
    lowered = {k.lower(): v for k, v in row.items()}
    for key in candidates:
        if key.lower() in lowered:
            return (lowered[key.lower()] or "").strip()
    return default


def import_revenue_csv(path: str | Path, source: str = "csv") -> list[RevenueRecord]:
    """Import common revenue CSV shapes into normalized revenue records."""
    p = Path(path)
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"CSV file not found: {path}")

    records: list[RevenueRecord] = []
    with p.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            return records
        for row in reader:
            date = _pick_value(row, "date", "created", "created_at", "posted_date")
            if not date:
                continue

            gross = _pick_value(row, "gross_revenue", "gross", "amount", "total", "gross_sales")
            net = _pick_value(row, "net_revenue", "net", "net_amount", "payout")
            category = _pick_value(row, "category", "product", "service", default="general")
            notes = _pick_value(row, "notes", "description", "memo")
            inferred_source = _pick_value(row, "source", "channel", default=source)

            gross_value = _to_float(gross)
            net_value = _to_float(net) if net else gross_value

            records.append(
                RevenueRecord(
                    date=date[:10],
                    gross_revenue=gross_value,
                    net_revenue=net_value,
                    source=inferred_source or source,
                    category=category or "general",
                    notes=notes,
                )
            )
    return records
