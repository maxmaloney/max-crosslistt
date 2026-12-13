"""Measurement templates and formatting.

Measurements are only ever typed (or confirmed) by the user. Nothing here estimates a value,
and the AI never writes measurement text: listings get these lines inserted by code.
"""
from __future__ import annotations

import math
from typing import Any

# name, required
TEMPLATES: dict[str, list[tuple[str, bool]]] = {
    "tops": [("Pit to Pit", True), ("Length", True), ("Sleeve Length", False)],
    "bottoms": [("Waist", True), ("Inseam", True), ("Leg Opening", True), ("Rise", False), ("Outseam", False)],
    "dress": [("Pit to Pit", True), ("Length", True), ("Waist", False)],
    "skirt": [("Waist", True), ("Length", True)],
    "shoes": [("Insole Length", False), ("Outsole Width", False)],
    "hat": [("Circumference", False), ("Brim", False)],
    "bag": [("Width", False), ("Height", False), ("Depth", False), ("Strap Drop", False)],
    "other_clothing": [],
    "non_clothing": [],
}
KINDS = list(TEMPLATES)


def template_for(kind: str, suggested: list[str] | None = None) -> list[dict[str, Any]]:
    """Fields to show on the measurement screen for an item kind."""
    fields = [{"name": n, "required": r} for n, r in TEMPLATES.get(kind, [])]
    if kind == "other_clothing":
        seen: set[str] = set()
        for name in suggested or []:
            clean = " ".join(str(name).split())[:40]
            if clean and clean.lower() not in seen:
                seen.add(clean.lower())
                fields.append({"name": clean, "required": False})
    return fields


class MeasurementError(ValueError):
    pass


def normalize(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate what the app sent. Returns {skipped, unit, values:[{name,value}]}."""
    unit = payload.get("unit") or "in"
    if unit not in ("in", "cm"):
        raise MeasurementError("Unit must be 'in' or 'cm'.")
    if payload.get("skipped"):
        return {"skipped": True, "unit": unit, "values": []}
    values = []
    seen: set[str] = set()
    for entry in payload.get("values") or []:
        name = " ".join(str(entry.get("name", "")).split())[:40]
        raw = entry.get("value")
        if raw is None or raw == "":
            continue  # optional field left blank
        if not name:
            raise MeasurementError("Every measurement needs a name.")
        try:
            value = float(str(raw).replace(",", "."))
        except ValueError as exc:
            raise MeasurementError(f"{name}: '{raw}' is not a number.") from exc
        if not math.isfinite(value) or value <= 0 or value > 300:
            raise MeasurementError(f"{name}: {raw} is out of range.")
        if name.lower() in seen:
            raise MeasurementError(f"{name} is entered twice.")
        seen.add(name.lower())
        values.append({"name": name, "value": round(value, 2)})
    if not values:
        return {"skipped": True, "unit": unit, "values": []}
    return {"skipped": False, "unit": unit, "values": values}


def format_number(value: float) -> str:
    """22.5 -> '22.5', 24.0 -> '24', 21.25 -> '21.25'."""
    text = f"{round(float(value), 2):.2f}".rstrip("0").rstrip(".")
    return text


def format_value(value: float, unit: str = "in") -> str:
    return f'{format_number(value)}"' if unit == "in" else f"{format_number(value)} cm"


def lines(measurements: dict[str, Any] | None) -> list[str]:
    """['Pit to Pit: 24"', 'Length: 29"'] or [] when skipped."""
    if not measurements or measurements.get("skipped"):
        return []
    unit = measurements.get("unit", "in")
    return [f"{m['name']}: {format_value(m['value'], unit)}" for m in measurements.get("values", [])]
