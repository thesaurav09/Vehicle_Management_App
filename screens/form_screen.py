"""Self Service Log form backed by the dedicated ``service_log`` spreadsheet."""
from __future__ import annotations

import datetime

import flet as ft

from utilities.theme import BRAND_ORANGE, TEXT_SECONDARY
import asyncio
from uuid import uuid4

from backend.api_client import BackendError


SERVICE_TYPE_OPTIONS = ["Cleaning", "Fluid Check", "Air Check"]


def _as_number(value: object, field_name: str) -> float:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a number.") from exc
    if number < 0:
        raise ValueError(f"{field_name} cannot be negative.")
    return number


def _whole_or_float(value: float) -> int | float:
    return int(value) if value.is_integer() else value


def build_form_screen(page: ft.Page, client, signed_in_email: str, on_cancel, on_saved):
    """Create the Self Service form, keeping User Mail hidden from the UI."""
    request_id = uuid4()
    today_text = datetime.date.today().strftime("%d/%m/%Y")

    row_id_field = ft.TextField(
        label="Row ID",
        value="Assigned on save",
        read_only=True,
        border=ft.OutlineInputBorder(side=ft.BorderSide(color="#CCCCCC")),
    )
    date_field = ft.TextField(
        label="Date",
        value=today_text,
        read_only=True,
        border=ft.OutlineInputBorder(side=ft.BorderSide(color="#CCCCCC")),
    )

    vehicle_options = [ft.dropdown.Option(v) for v in client.get_vehicle_list()]
    vehicle_dropdown = ft.Dropdown(
        label="Vehicle No.",
        options=vehicle_options,
    )
    driver_name_field = ft.TextField(
        label="Driver_Name",
        value=client.get_driver_name(signed_in_email),
        read_only=True,
        hint_text="Auto-filled from Driver_Master",
    )
    last_odometer_field = ft.TextField(
        label="Last_Odometer_KM",
        value="",
        read_only=True,
        hint_text="Auto-filled after selecting a vehicle",
    )
    odometer_field = ft.TextField(
        label="Odometer_KM",
        value="",
        keyboard_type=ft.KeyboardType.NUMBER,
    )
    # Flet's standard Dropdown is single-select. Use a dropdown-style field
    # that opens a checkbox dialog so more than one service type can be saved.
    selected_service_types: set[str] = set()
    service_type_field = ft.TextField(
        label="Service_Type",
        value="",
        read_only=True,
        suffix_icon=ft.Icons.ARROW_DROP_DOWN,
        hint_text="Select one or more service types",
        on_click=lambda e: open_service_type_picker(e),
    )

    def open_service_type_picker(e):
        draft_selection = set(selected_service_types)
        checkboxes = []
        for option in SERVICE_TYPE_OPTIONS:
            def make_change_handler(service_type):
                def handle_change(change_event):
                    if change_event.control.value:
                        draft_selection.add(service_type)
                    else:
                        draft_selection.discard(service_type)
                return handle_change

            checkboxes.append(ft.Checkbox(
                label=option,
                value=option in draft_selection,
                on_change=make_change_handler(option),
            ))

        def apply_service_types(event):
            selected_service_types.clear()
            selected_service_types.update(
                option for option in SERVICE_TYPE_OPTIONS if option in draft_selection
            )
            service_type_field.value = ", ".join(
                option for option in SERVICE_TYPE_OPTIONS if option in selected_service_types
            )
            page.pop_dialog()
            page.update()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Select Service Type(s)"),
            content=ft.Column(controls=checkboxes, tight=True, spacing=8),
            actions=[
                ft.TextButton("Cancel", on_click=lambda event: page.pop_dialog()),
                ft.TextButton("Apply", on_click=apply_service_types),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        page.show_dialog(dialog)
    failure_remarks_field = ft.TextField(
        label="Failure_Remarks",
        multiline=True,
        min_lines=2,
        max_lines=5,
    )
    error_text = ft.Text("", color="#D32F2F", size=13)

    checked_vehicle = None
    lookup_generation = 0

    retry_odometer = ft.TextButton("Retry odometer lookup", visible=False)

    async def handle_vehicle_selected(e):
        vehicle_no = vehicle_dropdown.value
        nonlocal checked_vehicle, lookup_generation
        lookup_generation += 1
        generation = lookup_generation
        origin = page.views[-1]
        checked_vehicle = None
        last_odometer_field.value = ""
        error_text.value = ""
        retry_odometer.visible = False
        page.update(last_odometer_field, error_text, retry_odometer)
        if not vehicle_no:
            return
        try:
            value = await asyncio.to_thread(client.odometer, "all", vehicle_no)
        except BackendError as exc:
            if page.views and page.views[-1] is origin and generation == lookup_generation:
                error_text.value = str(exc)
                retry_odometer.visible = True
                page.update(error_text, retry_odometer)
            return
        if not page.views or page.views[-1] is not origin or generation != lookup_generation:
            return
        checked_vehicle = vehicle_no
        last_odometer_field.value = str(value)
        last_odometer_field.update()

    vehicle_dropdown.on_select = handle_vehicle_selected
    retry_odometer.on_click = handle_vehicle_selected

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
        if not selected_service_types:
            error_text.value = "Select at least one Service_Type."
            page.update()
            return
        if not odometer_field.value or not odometer_field.value.strip():
            error_text.value = "Odometer_KM is required."
            page.update()
            return

        try:
            entered_odo = _as_number(odometer_field.value, "Odometer_KM")
            previous_odo = _as_number(last_odometer_field.value or "0", "Last_Odometer_KM")
        except ValueError as exc:
            error_text.value = str(exc)
            page.update()
            return

        if entered_odo < previous_odo:
            error_text.value = f"Odometer_KM cannot be less than the last reading ({previous_odo:g})."
            page.update()
            return

        entry = {
            "row_id": None,
            "date": date_field.value,
            "vehicle_no": vehicle_dropdown.value,
            "driver_name": driver_name_field.value,
            "last_odometer_km": _whole_or_float(previous_odo),
            "odometer_km": _whole_or_float(entered_odo),
            "service_type": ", ".join(
                option for option in SERVICE_TYPE_OPTIONS if option in selected_service_types
            ),
            "failure_remarks": failure_remarks_field.value.strip(),
            # This field is deliberately hidden; it is always derived from the signed-in identity.
            "user_mail": signed_in_email,
        }

        save_button.disabled = True
        error_text.value = "Saving..."
        page.update()
        result = await asyncio.to_thread(client.submit, "service_log", entry, request_id)
        if not page.views or page.views[-1] is not origin:
            return
        if result.get("success"):
            on_saved()
            return

        save_button.disabled = False
        error_text.value = str(result.get("error") or "Could not save the Self Service entry. Please try again.")
        page.update()

    form_fields = ft.Column(
        controls=[
            row_id_field,
            date_field,
            vehicle_dropdown,
            driver_name_field,
            last_odometer_field,
            retry_odometer,
            odometer_field,
            service_type_field,
            failure_remarks_field,
            error_text,
        ],
        spacing=18,
        scroll=ft.ScrollMode.AUTO,
    )
    save_button = ft.TextButton(
        "Save",
        style=ft.ButtonStyle(color=BRAND_ORANGE),
        on_click=validate_and_save,
    )
    bottom_buttons = ft.Row(
        controls=[
            ft.TextButton("Cancel", on_click=lambda e: on_cancel()),
            save_button,
        ],
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
    )

    return ft.View(
        route="/self_service_form",
        appbar=ft.AppBar(
            leading=ft.IconButton(ft.Icons.ARROW_BACK, on_click=lambda e: on_cancel()),
            title=ft.Row(
                controls=[
                    ft.Image(src="App_Logo.png", width=28, height=28),
                    ft.Text("Self Service Log", size=18),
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
