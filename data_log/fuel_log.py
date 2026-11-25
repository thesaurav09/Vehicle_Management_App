"""
fuel_log.py  (File_2 of 5 - Fuel Log tab)
---------------------------------------------
Fully integrated with the unified api_client to write directly to the 
Fuel_Log Google Sheet.
"""

import datetime
import flet as ft
from .log_list import LogView

from utilities.theme import BRAND_ORANGE, DIVIDER_GREY, SURFACE_GREY, TEXT_PRIMARY
import asyncio
from uuid import uuid4

from backend.api_client import BackendError
from data_log.log_calculations import compute_mileage, compute_total_cost


# ===========================================================================
# FUEL_TYPE_OPTIONS 
# ===========================================================================
FUEL_TYPE_OPTIONS = ["Petrol", "Diesel", "E20 Fuel (Petrol)"]


def get_today_date() -> datetime.date:
    return datetime.date.today()


# ===========================================================================
# RULE 12 - Time
# ===========================================================================
def get_entry_time(existing_value):
    if existing_value in (None, ""):
        return datetime.datetime.now()
    return existing_value


# ===========================================================================
# THE FORM SCREEN ITSELF
# ===========================================================================
def build_fuel_log_form(page: ft.Page, client, signed_in_email: str, on_cancel, on_saved):
    
    request_id = uuid4()
    new_row_id = None

    # ---- Row ID (Rule 1) --------------------------------------------------
    row_id_field = ft.TextField(
        label="Row ID",
        value=str(new_row_id) if new_row_id is not None else "Assigned on save",
        read_only=True,
    )

    # ---- Date (Rule 2) ----------------------------------------------------
    date_field = ft.TextField(
        label="Date",
        value=get_today_date().strftime("%d/%m/%Y"),
        read_only=True,
        suffix_icon=ft.Icons.CALENDAR_MONTH,
    )

    def open_date_picker(e):
        page.show_dialog(
            ft.DatePicker(on_change=lambda e: set_date(e.control.value))
        )

    def set_date(picked_date):
        date_field.value = picked_date.strftime("%d/%m/%Y")
        page.update()

    date_field.on_click = open_date_picker

    # ---- Vehicle No. (Rule 3) ---------------------------------------------
    vehicle_dropdown = ft.Dropdown(
        label="Vehicle No.",
        options=[ft.dropdown.Option(v) for v in client.get_vehicle_list()],
    )

    previous_odometer_value = {"value": ""}

    checked_vehicle = None
    lookup_generation = 0

    async def handle_vehicle_selected(e):
        vehicle_no = e.control.value
        nonlocal checked_vehicle, lookup_generation
        lookup_generation += 1
        generation = lookup_generation
        origin = page.views[-1]
        checked_vehicle = None
        try:
            value = await asyncio.to_thread(client.odometer, "fuel_log", vehicle_no)
        except BackendError as exc:
            if page.views and page.views[-1] is origin and generation == lookup_generation:
                page.show_dialog(ft.SnackBar(
                    ft.Text(f"{exc} Select the vehicle again to retry the lookup.")
                ))
            return
        if not page.views or page.views[-1] is not origin or generation != lookup_generation:
            return
        checked_vehicle = vehicle_no
        previous_odometer_value["value"] = value
        recompute_mileage()

    vehicle_dropdown.on_select = handle_vehicle_selected

    # ---- Odometer KM (Rule 4) ---------------------------------------------
    odometer_field = ft.TextField(
        label="Odometer KM",
        value="",
        keyboard_type=ft.KeyboardType.NUMBER,
        on_change=lambda e: recompute_mileage(),
    )

    # ---- Fuel Type (Rule 5) -----------------------------------------------
    fuel_type_dropdown = ft.Dropdown(
        label="Fuel Type",
        options=[ft.dropdown.Option(f) for f in FUEL_TYPE_OPTIONS],
    )

    # ---- Fuel Qty (Ltr) (Rule 6) -----------------------------------------
    fuel_qty_field = ft.TextField(
        label="Fuel Qty (L)",
        value="",
        keyboard_type=ft.KeyboardType.NUMBER,
        on_change=lambda e: recompute_fuel_quantity(),
    )

    # ---- Price/Ltr (Rule 7) -----------------------------------------------
    rate_field = ft.TextField(
        label="Rate/Ltr",
        value="",
        keyboard_type=ft.KeyboardType.NUMBER,
        on_change=lambda e: recompute_total_cost(),
    )

    # ---- Total Cost (Rule 8) ----------------------------------------------
    total_cost_field = ft.TextField(
        label="Total Cost",
        value="",
        read_only=True,
    )

    def recompute_total_cost():
        total_cost_field.value = str(compute_total_cost(fuel_qty_field.value, rate_field.value))
        total_cost_field.update()

    # ---- Fuel Station and Location (Fuel_Log sheet columns) ---------------
    fuel_station_field = ft.TextField(label="Fuel Station")
    location_field = ft.TextField(label="Location")

    # ---- Mileage KM/L (Rule 10) -------------------------------------------
    mileage_field = ft.TextField(
        label="Mileage KM/L",
        value="",
        read_only=True,
    )

    def recompute_mileage():
        mileage_field.value = str(
            compute_mileage(odometer_field.value, previous_odometer_value["value"], fuel_qty_field.value)
        )
        mileage_field.update()

    def recompute_fuel_quantity():
        total_cost_field.value = str(compute_total_cost(fuel_qty_field.value, rate_field.value))
        mileage_field.value = str(
            compute_mileage(odometer_field.value, previous_odometer_value["value"], fuel_qty_field.value)
        )
        page.update(total_cost_field, mileage_field)

    # ---- Bill No. (Rule 11) -----------------------------------------------
    bill_no_field = ft.TextField(label="Bill No.")

    # ---- Time (Rule 12) ---------------------------------------------------
    entry_time_value = get_entry_time(existing_value=None)
    time_str = entry_time_value.strftime("%d/%m/%Y %I:%M:%S %p")
    time_field = ft.TextField(label="Time", value=time_str, read_only=True)

    # ---- Remarks (Rule 13) ------------------------------------------------
    remarks_field = ft.TextField(label="Remarks", multiline=True, min_lines=2)

    error_text = ft.Text("", color="#D32F2F", size=13)

    # -----------------------------------------------------------------
    # SAVE
    # -----------------------------------------------------------------
    async def validate_and_save(e):
        origin = page.views[-1]
        if save_button.disabled:
            return
        if vehicle_dropdown.value and checked_vehicle != vehicle_dropdown.value:
            error_text.value = "Wait for the odometer lookup or select the vehicle again."
            error_text.update()
            return
        if not vehicle_dropdown.value:
            error_text.value = "Vehicle No. is required."
            page.update()
            return
        if not fuel_type_dropdown.value:
            error_text.value = "Fuel Type is required."
            page.update()
            return
        try:
            odometer_value = int(odometer_field.value) if odometer_field.value else None
            fuel_qty_value = float(fuel_qty_field.value) if fuel_qty_field.value else None
            rate_value = float(rate_field.value) if rate_field.value else None
        except ValueError:
            error_text.value = "Odometer KM, Fuel Qty, and Rate/Ltr must be numbers."
            page.update()
            return

        if odometer_value is None or fuel_qty_value is None or rate_value is None:
            error_text.value = "Odometer KM, Fuel Qty, and Rate/Ltr are required."
            page.update()
            return

        prev_odo = previous_odometer_value["value"]
        if prev_odo != "" and odometer_value < prev_odo:
            error_text.value = f"Odometer KM can't be less than the last reading ({prev_odo})."
            page.update()
            return

        error_text.value = ""
        page.update()

        new_row = {
            "row_id": new_row_id,
            "date": date_field.value,
            "vehicle_no": vehicle_dropdown.value,
            "odometer_km": odometer_value,
            "fuel_type": fuel_type_dropdown.value,
            "fuel_qty": fuel_qty_value,
            "rate_per_ltr": rate_value,
            "total_cost": compute_total_cost(fuel_qty_value, rate_value),
            "fuel_station": fuel_station_field.value,
            "mileage_km_per_l": compute_mileage(odometer_value, prev_odo, fuel_qty_value),
            "bill_no": bill_no_field.value,
            "location": location_field.value,
            "time": time_str,
            "remarks": remarks_field.value,
            "user_mail": signed_in_email,
        }

        # Send to Live API Backend
        save_button.disabled = True
        save_button.update()
        result = await asyncio.to_thread(client.submit, "fuel_log", new_row, request_id, action="insert")

        if not page.views or page.views[-1] is not origin:
            return
        if result.get("success"):
            # Google Sheets is the source of truth; the Fuel screen refreshes
            # its list from FastAPI after this callback.
            on_saved()
        else:
            save_button.disabled = False
            error_text.value = f"Failed to save: {result.get('error')}"
            page.update()

    # -----------------------------------------------------------------
    # LAYOUT
    # -----------------------------------------------------------------
    form_fields = ft.Column(
        [
            row_id_field,
            date_field,
            vehicle_dropdown,
            odometer_field,
            fuel_type_dropdown,
            fuel_qty_field,
            rate_field,
            total_cost_field,
            fuel_station_field,
            mileage_field,
            bill_no_field,
            location_field,
            time_field,
            remarks_field,
            error_text,
        ],
        spacing=20,
        scroll=ft.ScrollMode.AUTO,
    )

    save_button = ft.TextButton("Save", style=ft.ButtonStyle(color=BRAND_ORANGE), on_click=validate_and_save)
    bottom_buttons = ft.Row(
        [
            ft.TextButton("Cancel", on_click=lambda e: on_cancel()),
            save_button,
        ],
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
    )

    return ft.View(
        route="/fuel_log_form",
        appbar=ft.AppBar(
            leading=ft.IconButton(ft.Icons.ARROW_BACK, on_click=lambda e: on_cancel()),
            title=ft.Row(
                [
                    ft.Image(src="App_Logo.png", width=28, height=28),
                    ft.Text("Fuel Log Form", size=18),
                ],
                spacing=10,
            ),
        ),
        controls=[
            ft.Container(content=form_fields, padding=20, expand=True),
            ft.Container(
                content=bottom_buttons,
                padding=ft.Padding.symmetric(horizontal=20, vertical=12),
                border=ft.Border.only(top=ft.BorderSide(1, "#E0E0E0")),
            ),
        ],
        padding=0,
    )

# ===========================================================================
# FUEL LOG TAB / ENTRY LIST
# ===========================================================================
def build_fuel_log_screen(
    page: ft.Page,
    client,
    on_open_drawer,
    on_open_form,
    on_tab_change,
):
    """Build the Fuel Log list and shared navigation."""
    entries_column = ft.Column(spacing=0, scroll=ft.ScrollMode.AUTO)

    def render_entries(entries):
        rows = []
        if not entries:
            rows.append(
                ft.Container(
                    content=ft.Text(
                        "No Fuel Log entries found for this account.",
                        color="#757575", size=14
                    ),
                    padding=20,
                )
            )

        for entry in entries:
            vehicle = entry.get("vehicle_no") or "Unknown vehicle"
            date = entry.get("date") or "—"
            fuel_type = entry.get("fuel_type") or "Fuel"
            odo = entry.get("odometer_km")
            qty = entry.get("fuel_qty")
            cost = entry.get("total_cost")
            details = f"Odometer: {odo if odo is not None else '—'} KM  •  Qty: {qty if qty is not None else '—'} L  •  Cost: {cost if cost not in (None, '') else '—'}"
            rows.append(
                ft.ListTile(
                    leading=ft.Icon(ft.Icons.LOCAL_GAS_STATION, color=BRAND_ORANGE),
                    title=ft.Text(f"{vehicle}  •  {fuel_type}", size=15, color=TEXT_PRIMARY),
                    subtitle=ft.Column(
                        [
                            ft.Text(f"{date}  •  Row ID #{entry.get('row_id', '—')}", size=12, color="#757575"),
                            ft.Text(details, size=12, color="#757575"),
                        ], spacing=2, tight=True
                    ),
                )
            )
            rows.append(ft.Container(height=1, bgcolor=DIVIDER_GREY, margin=ft.Margin.symmetric(horizontal=16)))

        entries_column.controls = rows

    app_bar = ft.AppBar(
        leading=ft.IconButton(ft.Icons.MENU, on_click=lambda e: on_open_drawer()),
        leading_width=48,
        title=ft.Row(
            [
                ft.Image(src="kamakhya_logo.png", width=32, height=32),
                ft.Text("Fuel Log", size=20, weight=ft.FontWeight.W_500),
            ], spacing=10
        ),
        bgcolor="#FFFFFF",
        actions=[ft.IconButton(ft.Icons.REFRESH, on_click=lambda e: page.run_task(refresh_entries, e)), ft.Container(width=8)],
    )

    fab = ft.FloatingActionButton(
        icon=ft.Icons.ADD,
        bgcolor=BRAND_ORANGE,
        on_click=lambda e: on_open_form(),
    )
    body_stack = ft.Stack(
        [
            ft.Container(content=entries_column, bgcolor=SURFACE_GREY, expand=True),
            ft.Container(content=fab, right=20, bottom=20),
        ],
        expand=True,
    )
    bottom_nav = ft.NavigationBar(
        selected_index=1,
        on_change=lambda e: on_tab_change(e.control.selected_index),
        bgcolor="#FFFFFF",
        indicator_color=BRAND_ORANGE,
        destinations=[
            ft.NavigationBarDestination(icon=ft.Icons.DIRECTIONS_CAR, label="Trip Log"),
            ft.NavigationBarDestination(icon=ft.Icons.LOCAL_GAS_STATION, label="Fuel"),
            ft.NavigationBarDestination(icon=ft.Icons.SETTINGS, label="Maintenance"),
            ft.NavigationBarDestination(icon=ft.Icons.CAR_CRASH, label="Incident"),
        ],
    )
    view = LogView(
        route="/fuel_log",
        appbar=app_bar,
        controls=[body_stack],
        navigation_bar=bottom_nav,
        padding=0,
    )
    refresh_entries = view.bind_history(page, client, "fuel_log", entries_column, render_entries)
    return view
