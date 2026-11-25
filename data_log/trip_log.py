import datetime
import flet as ft

from utilities.fleet_options import TRIP_STATUS_OPTIONS, trip_locations
from utilities.theme import BRAND_ORANGE
import asyncio
from uuid import uuid4
from backend.api_client import BackendError
from data_log.log_calculations import compute_distance

def get_today_date() -> datetime.date:
    return datetime.date.today()

def is_start_km_editable(last_end_km) -> bool:
    return last_end_km == ""

def _normalise_trip_status(value) -> str:
    return " ".join(str(value or "").split()).casefold()


def is_trip_editable(trip_status: str) -> bool:
    """Only an in-progress Trip Started record can be edited."""
    return _normalise_trip_status(trip_status) == "trip started"


def is_end_km_editable(trip_status: str) -> bool:
    return _normalise_trip_status(trip_status) != "completed"

def build_trip_log_form(page: ft.Page, client, signed_in_email: str, on_cancel, on_saved, existing_entry=None):
    is_edit = existing_entry is not None
    if is_edit and not is_trip_editable(existing_entry.get("trip_status")):
        raise ValueError("Only trips with status 'Trip Started' can be edited.")
    time_format = "%d/%m/%Y %I:%M:%S %p"

    request_id = uuid4()
    new_row_id = existing_entry["row_id"] if is_edit else None
    row_id_field = ft.TextField(label="Row ID", value=str(new_row_id) if new_row_id is not None else "Assigned on save", read_only=True)

    current_date = str(existing_entry.get("date") or get_today_date().strftime("%d/%m/%Y")) if is_edit else get_today_date().strftime("%d/%m/%Y")
    date_field = ft.TextField(label="Date", value=current_date, read_only=True, suffix_icon=ft.Icons.CALENDAR_MONTH)

    def open_date_picker(e):
        page.show_dialog(
                ft.DatePicker(
                    on_change=lambda e: set_date(
                        e.control.value
                    )
                )
            )
    def set_date(picked_date):
        date_field.value = picked_date.strftime("%d/%m/%Y")
        page.update()

    date_field.on_click = open_date_picker

    vehicle_dropdown = ft.Dropdown(
        label="Vehicle No.",
        options=[ft.dropdown.Option(v) for v in client.get_vehicle_list()],
        value=existing_entry.get("vehicle_no") if is_edit else None,
        disabled=is_edit,  
    )

    driver_field = ft.TextField(
        label="Driver",
        value=client.get_driver_name(signed_in_email), read_only=True,
    )

    locations = trip_locations(existing_entry or {})

    def location_picker(label, saved_location):
        # Use internal option keys so a preset can have any display name.
        custom_key = "custom"
        presets = {str(index): name for index, name in enumerate(locations)}
        custom_field = ft.TextField(
            label=f"Enter {label.lower()}",
            max_length=10000,
        )

        async def select_location(event):
            picker.controls = [dropdown, custom_field] if event.control.value == custom_key else [dropdown]
            picker.update()

        dropdown = ft.Dropdown(
            label=label,
            options=[
                *(ft.dropdown.Option(key=key, text=name) for key, name in presets.items()),
                ft.dropdown.Option(key=custom_key, text="Enter a custom location"),
            ],
            value=next((key for key, name in presets.items() if name == saved_location), None),
            on_select=select_location,
        )

        def selected_location():
            if dropdown.value == custom_key:
                return (custom_field.value or "").strip().upper()
            return presets.get(dropdown.value, "")

        picker = ft.Column([dropdown], spacing=8)
        return picker, selected_location

    start_location_picker, get_start_location = location_picker(
        "Start Location", str((existing_entry or {}).get("start_location") or "").strip()
    )
    end_location_picker, get_end_location = location_picker(
        "End Location", str((existing_entry or {}).get("end_location") or "").strip()
    )

    start_km_field = ft.TextField(
        label="Start KM",
        value=(str(existing_entry.get("start_km")) if existing_entry.get("start_km") not in (None, "") else "") if is_edit else "",
        read_only=is_edit, 
        keyboard_type=ft.KeyboardType.NUMBER,
        on_change=lambda e: recompute_distance(),
    )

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
            value = await asyncio.to_thread(client.odometer, "trip_log", vehicle_no)
        except BackendError as exc:
            if page.views and page.views[-1] is origin and generation == lookup_generation:
                page.show_dialog(ft.SnackBar(
                    ft.Text(f"{exc} Select the vehicle again to retry the lookup.")
                ))
            return
        if not page.views or page.views[-1] is not origin or generation != lookup_generation:
            return
        checked_vehicle = vehicle_no
        start_km_field.value = str(value)
        start_km_field.read_only = not is_start_km_editable(value)
        recompute_distance(start_km_field)

    vehicle_dropdown.on_select = handle_vehicle_selected

    trip_status_dropdown = ft.Dropdown(
        label="Trip Status",
        options=[ft.dropdown.Option(s) for s in TRIP_STATUS_OPTIONS],
        value=existing_entry.get("trip_status", TRIP_STATUS_OPTIONS[0]) if is_edit else TRIP_STATUS_OPTIONS[0],
        on_select=lambda e: handle_trip_status_changed(e.control.value),
    )

    starting_time_str = str(existing_entry.get("starting_time") or "") if is_edit else datetime.datetime.now().strftime(time_format)
    reaching_time_str = str(existing_entry.get("reaching_time") or "") if is_edit else ""

    starting_time_field = ft.TextField(label="Starting Time", value=starting_time_str, read_only=True)
    reaching_time_field = ft.TextField(label="Reaching Time", value=reaching_time_str, read_only=True)

    end_km_field = ft.TextField(
        label="End KM",
        value=str(existing_entry.get("end_km", "")) if is_edit and existing_entry.get("end_km") is not None else "",
        keyboard_type=ft.KeyboardType.NUMBER,
        on_change=lambda e: handle_end_km_changed(),
    )

    def handle_trip_status_changed(new_status: str):
        end_km_field.read_only = not is_end_km_editable(new_status)
        page.update()

    distance_field = ft.TextField(
        label="Distance KM",
        value=str(existing_entry.get("distance_km") or "") if is_edit else "",
        read_only=True,
    )

    def recompute_distance(*changed_controls):
        distance_field.value = str(compute_distance(start_km_field.value, end_km_field.value))
        page.update(distance_field, *changed_controls)

    def handle_end_km_changed():
        if end_km_field.value not in (None, "") and reaching_time_field.value == "":
            reaching_time_field.value = datetime.datetime.now().strftime(time_format)
        recompute_distance(reaching_time_field)

    purpose_field = ft.TextField(label="Purpose", value=existing_entry.get("purpose", "") if is_edit else "")
    remarks_field = ft.TextField(label="Remarks", multiline=True, min_lines=2, value=existing_entry.get("remarks", "") if is_edit else "")

    error_text = ft.Text("", color="#D32F2F", size=13)

    async def validate_and_save(e):
        origin = page.views[-1]
        if save_button.disabled:
            return
        if vehicle_dropdown.value and not is_edit and checked_vehicle != vehicle_dropdown.value:
            error_text.value = "Wait for the odometer lookup or select the vehicle again."
            error_text.update()
            return
        if not vehicle_dropdown.value:
            error_text.value = "Vehicle No. is required."
            page.update()
            return
        start_location = get_start_location()
        end_location = get_end_location()
        if not start_location or not end_location:
            missing = "Start Location" if not start_location else "End Location"
            error_text.value = f"Choose or enter a {missing}."
            page.update()
            return
            
        try:
            start_km_value = int(start_km_field.value) if start_km_field.value else None
        except ValueError:
            error_text.value = "Start KM must be a number."
            page.update()
            return

        end_km_raw = end_km_field.value.strip() if end_km_field.value else ""
        end_km_value = None
        if end_km_raw:
            try:
                end_km_value = int(end_km_raw)
            except ValueError:
                error_text.value = "End KM must be a number."
                page.update()
                return
            if start_km_value is not None and end_km_value < start_km_value:
                error_text.value = "End KM can't be less than Start KM."
                page.update()
                return

        error_text.value = ""
        page.update()

        new_row = {
            "row_id": new_row_id,
            "date": date_field.value,
            "vehicle_no": vehicle_dropdown.value,
            "driver": driver_field.value,
            "start_location": start_location,
            "end_location": end_location,
            "start_km": start_km_value,
            "end_km": end_km_value,
            "distance_km": compute_distance(start_km_value, end_km_value),
            "trip_status": trip_status_dropdown.value,
            "purpose": purpose_field.value,
            "remarks": remarks_field.value,
            "starting_time": starting_time_field.value,
            "reaching_time": reaching_time_field.value,
            "user_mail": signed_in_email,
        }

        action_type = "update" if is_edit else "insert"
        save_button.disabled = True
        save_button.update()
        result = await asyncio.to_thread(client.submit, "trip_log", new_row, request_id, action=action_type)

        if not page.views or page.views[-1] is not origin:
            return
        if result.get("success"):
            # Google Sheets is the source of truth. Do not append to a local
            # in-memory table; on_saved returns to the list, which fetches
            # the latest rows from FastAPI.
            on_saved()
        else:
            save_button.disabled = False
            error_text.value = f"Failed to save to Sheets: {result.get('error')}"
            page.update()

    form_fields = ft.Column([
        row_id_field, date_field, vehicle_dropdown, driver_field, start_location_picker,
        end_location_picker, start_km_field, end_km_field, distance_field, starting_time_field, 
        reaching_time_field, trip_status_dropdown, purpose_field, remarks_field, error_text,
    ], spacing=20, scroll=ft.ScrollMode.AUTO)

    save_button = ft.TextButton("Save", style=ft.ButtonStyle(color=BRAND_ORANGE), on_click=validate_and_save)
    bottom_buttons = ft.Row([
        ft.TextButton("Cancel", on_click=lambda e: on_cancel()),
        save_button,
    ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)

    title_text = "Edit Trip Log" if is_edit else "New Trip Log"

    return ft.View(
        route="/trip_log_form",
        bgcolor="#FFFFFF",
        appbar=ft.AppBar(
            leading=ft.IconButton(ft.Icons.ARROW_BACK, on_click=lambda e: on_cancel()),
            title=ft.Row([
                ft.Image(src="App_Logo.png", width=28, height=28),
                ft.Text(title_text, size=18),
            ], spacing=10),
        ),
        controls=[
            ft.Container(content=form_fields, padding=20, expand=True),
            ft.Container(content=bottom_buttons, padding=ft.Padding.symmetric(horizontal=20, vertical=12), border=ft.Border.only(top=ft.BorderSide(1, "#E0E0E0"))),
        ],
        padding=0,
    )