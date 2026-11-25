"""Incident Log list and entry form backed by the combined FastAPI.

The supplied Incident_Log template has a Description column, but the user
explicitly requested no visible Description field. New rows keep that sheet
column blank; the rest of the column order remains unchanged.
"""
from __future__ import annotations

import datetime
from typing import Any

import flet as ft
from .log_list import LogView

import asyncio
from uuid import uuid4
from utilities.theme import BRAND_ORANGE, DIVIDER_GREY, SURFACE_GREY, TEXT_PRIMARY

INCIDENT_TYPE_OPTIONS = ["Major", "Minor"]
POLICE_CASE_OPTIONS = ["Yes", "No"]
INSURANCE_CLAIM_OPTIONS = ["Not Applicable", "Applied"]
INCIDENT_STATUS_OPTIONS = ["Solved", "Under Observation"]


def get_today_date() -> datetime.date:
    return datetime.date.today()


def build_incident_log_form(page: ft.Page, client, signed_in_email: str, on_cancel, on_saved):
    """Build the Incident Log form with no Description text field."""
    request_id = uuid4()
    new_row_id = None
    date_value = get_today_date().strftime("%d/%m/%Y")

    row_id_field = ft.TextField(label="Row ID", value=str(new_row_id) if new_row_id is not None else "Assigned on save", read_only=True)
    date_field = ft.TextField(label="Date", value=date_value, read_only=True)
    vehicle_dropdown = ft.Dropdown(
        label="Vehicle No.",
        options=[ft.dropdown.Option(v) for v in client.get_vehicle_list()],
    )
    driver_field = ft.TextField(
        label="Driver", value=client.get_driver_name(signed_in_email), read_only=True,
    )
    location_field = ft.TextField(label="Location")
    incident_type_dropdown = ft.Dropdown(
        label="Incident Type",
        options=[ft.dropdown.Option(value) for value in INCIDENT_TYPE_OPTIONS],
    )
    damage_loss_field = ft.TextField(label="Damage / Loss", multiline=True, min_lines=2)
    police_case_dropdown = ft.Dropdown(
        label="Police Case",
        options=[ft.dropdown.Option(value) for value in POLICE_CASE_OPTIONS],
    )
    insurance_claim_dropdown = ft.Dropdown(
        label="Insurance Claim",
        options=[ft.dropdown.Option(value) for value in INSURANCE_CLAIM_OPTIONS],
        value="Not Applicable",
    )
    status_dropdown = ft.Dropdown(
        label="Status",
        options=[ft.dropdown.Option(value) for value in INCIDENT_STATUS_OPTIONS],
        value="Under Observation",
    )
    user_mail_field = ft.TextField(label="User Mail", value=signed_in_email, read_only=True)
    error_text = ft.Text("", color="#D32F2F", size=13)

    async def validate_and_save(e):
        origin = page.views[-1]
        if save_button.disabled:
            return
        if not vehicle_dropdown.value:
            error_text.value = "Vehicle No. is required."
            page.update()
            return
        if not location_field.value.strip():
            error_text.value = "Location is required."
            page.update()
            return
        if not incident_type_dropdown.value:
            error_text.value = "Incident Type is required."
            page.update()
            return
        if not damage_loss_field.value.strip():
            error_text.value = "Damage / Loss is required."
            page.update()
            return
        if not police_case_dropdown.value or not insurance_claim_dropdown.value or not status_dropdown.value:
            error_text.value = "Police Case, Insurance Claim, and Status are required."
            page.update()
            return

        payload = {
            "row_id": new_row_id,
            "date": date_value,
            "vehicle_no": vehicle_dropdown.value,
            "driver": driver_field.value,
            "location": location_field.value.strip(),
            "incident_type": incident_type_dropdown.value,
            "damage_loss": damage_loss_field.value.strip(),
            "police_case": police_case_dropdown.value,
            "insurance_claim": insurance_claim_dropdown.value,
            "status": status_dropdown.value,
            "user_mail": signed_in_email,
        }
        save_button.disabled = True
        error_text.value = ""
        page.update()
        result = await asyncio.to_thread(client.submit, "incident_log", payload, request_id)
        if not page.views or page.views[-1] is not origin:
            return
        if result.get("success"):
            on_saved()
            return
        save_button.disabled = False
        error_text.value = f"Failed to save Incident Log: {result.get('error', 'Unknown error')}"
        page.update()

    save_button = ft.TextButton(
        "Save", style=ft.ButtonStyle(color=BRAND_ORANGE), on_click=validate_and_save,
    )
    form_fields = ft.Column(
        [
            row_id_field, date_field, vehicle_dropdown, driver_field,
            location_field, incident_type_dropdown, damage_loss_field,
            police_case_dropdown, insurance_claim_dropdown, status_dropdown,
            user_mail_field, error_text,
        ],
        spacing=16,
        scroll=ft.ScrollMode.AUTO,
    )
    bottom_buttons = ft.Row(
        [ft.TextButton("Cancel", on_click=lambda e: on_cancel()), save_button],
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
    )
    return ft.View(
        route="/incident_log_form",
        appbar=ft.AppBar(
            leading=ft.IconButton(ft.Icons.ARROW_BACK, on_click=lambda e: on_cancel()),
            title=ft.Row([
                ft.Image(src="App_Logo.png", width=28, height=28),
                ft.Text("Incident Log Form", size=18),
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


def build_incident_log_screen(
    page: ft.Page, client, on_open_drawer, on_open_form, on_tab_change,
):
    """Incident Log list with the four-tab navigation and refresh control."""
    entries_column = ft.Column(spacing=0, scroll=ft.ScrollMode.AUTO)

    def render_entries(entries):
        rows = []
        if not entries:
            rows.append(ft.Container(
                content=ft.Text("No Incident Log entries found for this account.", color="#757575", size=14),
                padding=20,
            ))
        for entry in entries:
            vehicle = entry.get("vehicle_no") or "Unknown vehicle"
            date_value = entry.get("date") or "—"
            incident_type = entry.get("incident_type") or "Incident"
            location = entry.get("location") or "—"
            status = entry.get("status") or "—"
            damage = entry.get("damage_loss") or "—"
            police = entry.get("police_case") or "—"
            insurance = entry.get("insurance_claim") or "—"
            rows.append(ft.ListTile(
                leading=ft.Icon(ft.Icons.CAR_CRASH, color=BRAND_ORANGE),
                title=ft.Text(f"{vehicle} • {incident_type}", size=15, color=TEXT_PRIMARY),
                subtitle=ft.Column([
                    ft.Text(f"{date_value} • Row ID #{entry.get('row_id', '—')} • {status}", size=12, color="#757575"),
                    ft.Text(f"Location: {location} • Driver: {entry.get('driver') or '—'}", size=12, color="#757575"),
                    ft.Text(f"Damage / Loss: {damage}", size=12, color="#757575"),
                    ft.Text(f"Police Case: {police} • Insurance Claim: {insurance}", size=12, color="#757575"),
                ], spacing=2, tight=True),
            ))
            rows.append(ft.Container(height=1, bgcolor=DIVIDER_GREY, margin=ft.Margin.symmetric(horizontal=16)))
        entries_column.controls = rows

    app_bar = ft.AppBar(
        leading=ft.IconButton(ft.Icons.MENU, on_click=lambda e: on_open_drawer()),
        leading_width=48,
        title=ft.Row([
            ft.Image(src="kamakhya_logo.png", width=32, height=32),
            ft.Text("Incident Log", size=20, weight=ft.FontWeight.W_500),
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
        selected_index=3,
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
        route="/incident_log", appbar=app_bar, controls=[body_stack],
        navigation_bar=bottom_nav, padding=0,
    )
    refresh_entries = view.bind_history(page, client, "incident_log", entries_column, render_entries)
    return view
