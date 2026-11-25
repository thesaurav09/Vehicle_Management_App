"""Trip dropdown values from the operator's existing configuration."""
import os

TRIP_STATUS_OPTIONS = ("Trip Started", "Completed")


def trip_locations(existing_entry):
    configured = os.getenv("FLEET_TRIP_LOCATIONS", "").split("|")
    historic = [existing_entry.get(key) or "" for key in ("start_location", "end_location")]
    return list(dict.fromkeys(value.strip() for value in configured + historic if value.strip()))
