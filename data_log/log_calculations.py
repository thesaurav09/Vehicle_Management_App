"""Calculations shared by the Flet forms and the Sheets backend."""


def compute_distance(start_km, end_km):
    """Return distance when both odometer values are valid numbers."""
    if start_km in (None, "") or end_km in (None, ""):
        return ""
    try:
        return float(end_km) - float(start_km)
    except (TypeError, ValueError):
        # Text fields can briefly contain an incomplete value while typing.
        return ""


def compute_total_cost(fuel_qty, rate_per_ltr):
    """Calculate quantity × rate, safely handling incomplete text input."""
    if fuel_qty in (None, "") or rate_per_ltr in (None, ""):
        return ""
    try:
        return round(float(fuel_qty) * float(rate_per_ltr), 2)
    except (TypeError, ValueError):
        return ""


def compute_mileage(odometer_km, previous_odometer, fuel_qty):
    """Calculate km/l when all inputs are valid; tolerate partial typing."""
    if previous_odometer in (None, "") or fuel_qty in (None, "") or odometer_km in (None, ""):
        return ""
    try:
        odo_value = float(odometer_km)
        previous_value = float(previous_odometer)
        quantity_value = float(fuel_qty)
    except (TypeError, ValueError):
        return ""
    if quantity_value <= 0:
        return ""
    return round((odo_value - previous_value) / quantity_value, 2)
