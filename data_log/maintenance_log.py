"""Maintenance Log list and entry form backed by the combined FastAPI.

Uses the Maintenance_Log worksheet schema from the supplied Excel template.
The template's existing ``Next Service KM`` column is retained in the API
schema but is not shown in the form because no input rule was specified for it.
A requested ``Bill No.`` field is stored in a new final column in the sheet.
The ``Remarks`` column stores a Google Drive file URL for the selected photo.
"""
from __future__ import annotations

import base64
import datetime
import mimetypes
from typing import Any

import flet as ft
from .log_list import LogView

import asyncio
from uuid import uuid4
from utilities.theme import BRAND_ORANGE, DIVIDER_GREY, SURFACE_GREY, TEXT_PRIMARY

MAINTENANCE_TYPE_OPTIONS = ["Major", "Minor"]
MAINTENANCE_STATUS_OPTIONS = ["In progress", "Completed"]
MAX_IMAGE_BYTES = 4 * 1024 * 1024  # Keep JSON uploads at a practical FastAPI size.


def get_today_date() -> datetime.date:
    return datetime.date.today()


def build_maintenance_log_form(page: ft.Page, client, signed_in_email: str, on_cancel, on_saved):
    """Build one Maintenance Log entry form. Row ID is read from the live sheet."""
    request_id = uuid4()
    new_row_id = None
    date_value = get_today_date().strftime("%d/%m/%Y")

    row_id_field = ft.TextField(label="Row ID", value=str(new_row_id) if new_row_id is not None else "Assigned on save", read_only=True)
    date_field = ft.TextField(label="Date", value=date_value, read_only=True)
    vehicle_dropdown = ft.Dropdown(
        label="Vehicle No.",
        options=[ft.dropdown.Option(v) for v in client.get_vehicle_list()],
    )
    odometer_field = ft.TextField(
        label="Odometer KM", keyboard_type=ft.KeyboardType.NUMBER,
    )
    maintenance_dropdown = ft.Dropdown(
        label="Maintenance Type",
        options=[ft.dropdown.Option(value) for value in MAINTENANCE_TYPE_OPTIONS],
    )
    vendor_field = ft.TextField(label="Vendor")
    price_field = ft.TextField(label="Price", keyboard_type=ft.KeyboardType.NUMBER)

    next_service_date_field = ft.TextField(
        label="Next Service Date", value="", read_only=True,
        hint_text="Choose a date", suffix_icon=ft.Icons.CALENDAR_MONTH,
    )

    def open_next_service_date_picker(e):
        page.show_dialog(
        ft.DatePicker(
            on_change=lambda event: set_next_service_date(
                event.control.value
            )
        )
    )

    def set_next_service_date(picked_date):
        if picked_date is not None:
            next_service_date_field.value = picked_date.strftime("%d/%m/%Y")
            page.update()

    next_service_date_field.on_click = open_next_service_date_picker

    status_dropdown = ft.Dropdown(
        label="Status",
        options=[ft.dropdown.Option(value) for value in MAINTENANCE_STATUS_OPTIONS],
        value="In progress",
    )
    bill_no_field = ft.TextField(label="Bill No.")
    user_mail_field = ft.TextField(label="User Mail", value=signed_in_email, read_only=True)

    image_picker = ft.FilePicker()
    selected_image: dict[str, str] = {}
    image_status = ft.Text("No image selected", size=13, color="#757575")
    error_text = ft.Text("", color="#D32F2F", size=13)

    async def pick_remarks_image(e):
        try:
            files = await image_picker.pick_files(
                dialog_title="Select maintenance bill / remark image",
                allow_multiple=False,
                file_type=ft.FilePickerFileType.IMAGE,
                with_data=True,
                compression_quality=75,
            )
            if not files:
                return
            picked = files[0]
            file_bytes = picked.bytes
            if not file_bytes:
                error_text.value = "Could not read the selected image. Please select it again."
                page.update()
                return
            if len(file_bytes) > MAX_IMAGE_BYTES:
                error_text.value = "Image is too large after compression. Choose an image under 4 MB."
                page.update()
                return
            mime_type = mimetypes.guess_type(picked.name)[0] or "image/jpeg"
            if not mime_type.startswith("image/"):
                error_text.value = "Please select an image file."
                page.update()
                return
            selected_image.clear()
            selected_image.update({
                "name": picked.name,
                "mime_type": mime_type,
                "base64": base64.b64encode(file_bytes).decode("ascii"),
            })
            image_status.value = f"Selected: {picked.name}"
            error_text.value = ""
            page.update()
        except Exception as exc:
            error_text.value = f"Could not select image: {exc}"
            page.update()

    async def validate_and_save(e):
        origin = page.views[-1]
        if save_button.disabled:
            return
        if not vehicle_dropdown.value:
            error_text.value = "Vehicle No. is required."
            page.update()
            return
        if not odometer_field.value or not str(odometer_field.value).strip():
            error_text.value = "Odometer KM is required."
            page.update()
            return
        if not maintenance_dropdown.value:
            error_text.value = "Maintenance Type is required."
            page.update()
            return
        if not vendor_field.value.strip():
            error_text.value = "Vendor is required."
            page.update()
            return
        if not price_field.value.strip():
            error_text.value = "Price is required."
            page.update()
            return
        if not next_service_date_field.value:
            error_text.value = "Next Service Date is required."
            page.update()
            return
        try:
            odometer_value = int(str(odometer_field.value).strip())
            price_value = float(str(price_field.value).strip())
            if odometer_value < 0:
                raise ValueError("Odometer KM cannot be negative.")
            if price_value < 0:
                raise ValueError("Price cannot be negative.")
        except ValueError as exc:
            error_text.value = str(exc) or "Odometer KM must be a whole number and Price must be numeric."
            page.update()
            return

        payload: dict[str, Any] = {
            "row_id": new_row_id,
            "date": date_value,
            "vehicle_no": vehicle_dropdown.value,
            "odometer_km": odometer_value,
            "maintenance_type": maintenance_dropdown.value,
            "vendor": vendor_field.value.strip(),
            "cost": round(price_value, 2),
            "next_service_date": next_service_date_field.value,
            "status": status_dropdown.value,
            "remarks": "",
            "user_mail": signed_in_email,
            "bill_no": bill_no_field.value.strip(),
        }
        if selected_image:
            payload["remarks_image_base64"] = selected_image["base64"]
            payload["remarks_image_mime_type"] = selected_image["mime_type"]
            payload["remarks_image_name"] = selected_image["name"]

        error_text.value = ""
        save_button.disabled = True
        page.update()
        result = await asyncio.to_thread(client.submit, "maintenance_log", payload, request_id)
        if not page.views or page.views[-1] is not origin:
            return
        if result.get("success"):
            on_saved()
            return
        save_button.disabled = False
        error_text.value = f"Failed to save Maintenance Log: {result.get('error', 'Unknown error')}"
        page.update()

    save_button = ft.TextButton(
        "Save", style=ft.ButtonStyle(color=BRAND_ORANGE), on_click=validate_and_save,
    )
    form_fields = ft.Column(
        [
            row_id_field, date_field, vehicle_dropdown, odometer_field,
            maintenance_dropdown, vendor_field, price_field,
            next_service_date_field, status_dropdown,
            ft.Text("Remarks image (stored in Google Drive)", size=14, weight=ft.FontWeight.W_500),
            ft.Row([
                ft.OutlinedButton("Choose Image", icon=ft.Icons.ADD_A_PHOTO, on_click=pick_remarks_image),
                image_status,
            ], spacing=12, wrap=True),
            bill_no_field, user_mail_field, error_text,
        ],
        spacing=16,
        scroll=ft.ScrollMode.AUTO,
    )
    bottom_buttons = ft.Row(
        [ft.TextButton("Cancel", on_click=lambda e: on_cancel()), save_button],
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
    )
    return ft.View(
        route="/maintenance_log_form",
        appbar=ft.AppBar(
            leading=ft.IconButton(ft.Icons.ARROW_BACK, on_click=lambda e: on_cancel()),
            title=ft.Row([
                ft.Image(src="App_Logo.png", width=28, height=28),
                ft.Text("Maintenance Log Form", size=18),
            ], spacing=10),
        ),
        controls=[
            ft.Container(content=form_fields, padding=20, expand=True),
            ft.Container(
                content=bottom_buttons,
                padding=ft.Padding.symmetric(horizontal=20, vertical=12),
                border=ft.Border.only(top=ft.BorderSide(1, DIVIDER_GREY)),
            ),
        ],
        padding=0,
    )


def build_maintenance_log_screen(
    page: ft.Page, client, on_open_drawer, on_open_form, on_tab_change,
):
    """Maintenance Log list view with the shared four-tab navigation."""
    entries_column = ft.Column(spacing=0, scroll=ft.ScrollMode.AUTO)

    def render_entries(entries):
        rows = []
        if not entries:
            rows.append(ft.Container(
                content=ft.Text("No Maintenance Log entries found for this account.", color="#757575", size=14),
                padding=20,
            ))
        for entry in entries:
            vehicle = entry.get("vehicle_no") or "Unknown vehicle"
            mtype = entry.get("maintenance_type") or "Maintenance"
            date_value = entry.get("date") or "—"
            status = entry.get("status") or "—"
            vendor = entry.get("vendor") or "—"
            cost = entry.get("cost")
            next_date = entry.get("next_service_date") or "—"
            bill_no = entry.get("bill_no") or "—"
            remarks = str(entry.get("remarks_image_url") or entry.get("remarks") or "")
            remarks_label = "Image attached in Drive" if remarks.startswith("http") else (remarks or "No image attached")
            rows.append(ft.ListTile(
                leading=ft.Icon(ft.Icons.BUILD_CIRCLE, color=BRAND_ORANGE),
                title=ft.Text(f"{vehicle} • {mtype}", size=15, color=TEXT_PRIMARY),
                subtitle=ft.Column([
                    ft.Text(f"{date_value} • Row ID #{entry.get('row_id', '—')} • {status}", size=12, color="#757575"),
                    ft.Text(f"Vendor: {vendor} • Price: {cost if cost not in (None, '') else '—'}", size=12, color="#757575"),
                    ft.Text(f"Next service: {next_date} • Bill No.: {bill_no}", size=12, color="#757575"),
                    ft.Text(remarks_label, size=12, color="#757575"),
                ], spacing=2, tight=True),
            ))
            rows.append(ft.Container(height=1, bgcolor=DIVIDER_GREY, margin=ft.Margin.symmetric(horizontal=16)))
        entries_column.controls = rows

    app_bar = ft.AppBar(
        leading=ft.IconButton(ft.Icons.MENU, on_click=lambda e: on_open_drawer()),
        leading_width=48,
        title=ft.Row([
            ft.Image(src="kamakhya_logo.png", width=32, height=32),
            ft.Text("Maintenance Log", size=20, weight=ft.FontWeight.W_500),
        ], spacing=10),
        bgcolor="#FFFFFF",
        actions=[ft.IconButton(ft.Icons.REFRESH, on_click=lambda e: page.run_task(refresh_entries, e)), ft.Container(width=8)],
    )
    fab = ft.FloatingActionButton(icon=ft.Icons.ADD, bgcolor=BRAND_ORANGE, on_click=lambda e: on_open_form())
    body_stack = ft.Stack([
        ft.Container(content=entries_column, bgcolor=SURFACE_GREY, expand=True),
        ft.Container(content=fab, right=20, bottom=20),
    ], expand=True)
    bottom_nav = ft.NavigationBar(
        selected_index=2,
        on_change=lambda e: on_tab_change(e.control.selected_index),
        bgcolor="#FFFFFF", indicator_color=BRAND_ORANGE,
        destinations=[
            ft.NavigationBarDestination(icon=ft.Icons.DIRECTIONS_CAR, label="Trip Log"),
            ft.NavigationBarDestination(icon=ft.Icons.LOCAL_GAS_STATION, label="Fuel"),
            ft.NavigationBarDestination(icon=ft.Icons.SETTINGS, label="Maintenance"),
            ft.NavigationBarDestination(icon=ft.Icons.CAR_CRASH, label="Incident"),
        ],
    )
    view = LogView(
        route="/maintenance_log", appbar=app_bar, controls=[body_stack],
        navigation_bar=bottom_nav, padding=0,
    )
    refresh_entries = view.bind_history(page, client, "maintenance_log", entries_column, render_entries)
    return view
