import math
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

INDIA_TZ = ZoneInfo("Asia/Kolkata")

_INTEGER_FIELDS = {"row_id", "start_km", "end_km", "odometer_km", "last_odometer_km"}
_FLOAT_FIELDS = {
    "distance_km", "fuel_qty", "rate_per_ltr", "total_cost", "mileage_km_per_l",
    "cost", "price",
}
_DATE_FIELDS = {"date", "next_service_date"}
_DATETIME_FIELDS = {"starting_time", "reaching_time", "time"}


def _format_sheet_datetime(value: Any, field_name: str) -> Any:
    """Normalize ISO date strings for display in the app."""
    if not isinstance(value, str) or not value.strip():
        return value
    value = value.strip()
    # Preserve text values already formatted by the sheet/form. Also normalize
    # ISO date-only strings in case the spreadsheet uses yyyy-mm-dd display.
    if "/" in value:
        return value
    if field_name in _DATE_FIELDS and len(value) == 10 and value[4] == "-" and value[7] == "-":
        try:
            return date.fromisoformat(value).strftime("%d/%m/%Y")
        except ValueError:
            return value
    if "T" not in value and "Z" not in value:
        return value
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(INDIA_TZ).replace(tzinfo=None)
    if field_name in _DATE_FIELDS:
        return parsed.strftime("%d/%m/%Y")
    return parsed.strftime("%d/%m/%Y %I:%M:%S %p")


def normalise_row(row: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(row)
    for key in _DATE_FIELDS | _DATETIME_FIELDS:
        if key in normalized:
            normalized[key] = _format_sheet_datetime(normalized[key], key)
    for key in _INTEGER_FIELDS | _FLOAT_FIELDS:
        value = normalized.get(key)
        if value in (None, ""):
            continue
        try:
            number = float(value)
            if not math.isfinite(number):
                normalized[key] = str(value)
                continue
            if key in _INTEGER_FIELDS and number.is_integer():
                normalized[key] = int(number)
            else:
                normalized[key] = number
        except (TypeError, ValueError):
            pass
    return normalized


