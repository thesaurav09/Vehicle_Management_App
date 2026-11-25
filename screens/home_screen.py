"""Home screen showing the signed-in user's trip entries grouped by vehicle."""

import flet as ft
from data_log.log_list import LogView
from utilities.theme import BRAND_ORANGE, DIVIDER_GREY, SURFACE_GREY, TEXT_PRIMARY



def build_home_screen(page: ft.Page, client, on_open_drawer, on_open_form, on_open_vehicle, on_tab_change=None):
    entries_column = ft.Column(spacing=0, scroll=ft.ScrollMode.AUTO)

    def render_entries(entries):
        grouped = {}
        for entry in entries:
            vehicle_no = (entry.get("vehicle_no") or "Unknown vehicle").strip()
            grouped.setdefault(vehicle_no, []).append(entry)

        rows = []
        if not entries:
            rows.append(ft.Container(
                content=ft.Text("No trip entries found for this account.", color="#757575", size=14),
                padding=20,
            ))

        for vehicle_no in grouped:
            rows.append(ft.Container(
                content=ft.Row([
                    ft.Icon(ft.Icons.DIRECTIONS_CAR, color=BRAND_ORANGE),
                    ft.Text(vehicle_no, size=16, weight=ft.FontWeight.BOLD,
                            color=TEXT_PRIMARY, expand=True),
                    ft.Text(str(len(grouped[vehicle_no])), size=12, color="#757575"),
                ], spacing=10),
                bgcolor="#F0F0F0",
                padding=ft.Padding.symmetric(horizontal=16, vertical=12),
                border=ft.Border.only(bottom=ft.BorderSide(1, DIVIDER_GREY)),
            ))
            for entry in grouped[vehicle_no]:
                start = entry.get("start_location") or "—"
                end = entry.get("end_location") or "—"
                status = entry.get("trip_status") or "Status unavailable"
                start_km = entry.get("start_km")
                end_km = entry.get("end_km")
                km_text = f"{start_km if start_km is not None else '—'} → {end_km if end_km is not None else '—'} KM"

                def make_edit_handler(ent):
                    """
                    A real named function (not an inline lambda) so we can
                    print a confirmation the instant the tap registers,
                    and so build_trip_log_form's call is wrapped in
                    try/except - if something inside it throws, you'll
                    SEE the real error (console + on-screen SnackBar)
                    instead of the screen just doing nothing, which looks
                    identical to "the button isn't clickable" from the
                    outside.
                    """
                    def handler(e):
                        print(f"[DEBUG] Edit tapped for Row ID #{ent.get('row_id')}")
                        try:
                            on_open_form(ent)
                        except Exception as ex:
                            print(f"[ERROR] on_open_form raised: {ex!r}")
                            page.show_dialog(ft.SnackBar(ft.Text(f"Couldn't open entry: {ex}")))
                    return handler

                # ft.ListTile is Flutter/Flet's purpose-built widget for
                # exactly this shape: a row with its own tap area PLUS a
                # separate `trailing` action that keeps its own
                # independent tap handling - this removes any ambiguity
                # between the row and the edit button by construction,
                # rather than relying on manually avoiding overlap (the
                # previous Row/Container version, which may still have
                # left room for mis-hits depending on platform/renderer).
                rows.append(ft.ListTile(
                    title=ft.Text(f"{start}  →  {end}", size=15, color=TEXT_PRIMARY),
                    subtitle=ft.Column([
                        ft.Text(km_text, size=12, color="#757575"),
                        ft.Row([
                            ft.Text(f"#{entry.get('row_id', '—')}", size=12, color="#757575"),
                            ft.Text(status, size=12, color=BRAND_ORANGE, weight=ft.FontWeight.W_500),
                        ], spacing=10),
                    ], spacing=2, tight=True),
                    trailing=ft.IconButton(
                        ft.Icons.EDIT,
                        icon_color=BRAND_ORANGE,
                        icon_size=20,
                        visible=(status == "Trip Started"),
                        on_click=make_edit_handler(entry),
                        style=ft.ButtonStyle(
                            padding=12,
                            shape=ft.RoundedRectangleBorder(radius=20),
                        ),
                    ),
                ))
                rows.append(ft.Container(
                    height=1, bgcolor=DIVIDER_GREY,
                    margin=ft.Margin.symmetric(horizontal=16),
                ))

        entries_column.controls = rows

    app_bar = ft.AppBar(
        leading=ft.IconButton(ft.Icons.MENU, on_click=lambda e: on_open_drawer()),
        leading_width=48,
        title=ft.Row([
            ft.Image(src="App_Logo.jpg", width=32, height=32),
            ft.Text("Trip Log", size=20, weight=ft.FontWeight.W_500),
        ], spacing=10),
        bgcolor="#FFFFFF",
        actions=[
            ft.IconButton(ft.Icons.REFRESH, on_click=lambda e: page.run_task(refresh_entries, e)),
            ft.Container(width=8),
        ],
    )
    fab = ft.FloatingActionButton(
        icon=ft.Icons.ADD, bgcolor=BRAND_ORANGE, on_click=lambda e: on_open_form()
    )
    list_area = ft.Container(content=entries_column, bgcolor=SURFACE_GREY, expand=True)
    body_stack = ft.Stack([
        list_area,
        ft.Container(
            content=fab,
            # Explicit Stack positioning (right=/bottom=) instead of
            # alignment=BOTTOM_RIGHT. A Stack child Container with only
            # `alignment` set and no explicit position defaults to
            # filling the ENTIRE Stack area - meaning this was very
            # likely stretching invisibly over your whole list and
            # intercepting every tap before it reached any row below it,
            # which is exactly why NOTHING printed when tapping the
            # pencil icon. right=/bottom= sizes this container to just
            # its own content (the FAB), positioned in that corner.
            right=20,
            bottom=20,
        ),
    ], expand=True)

    def handle_tab_change(e: ft.ControlEvent):
        index = e.control.selected_index
        if on_tab_change:
            on_tab_change(index)
        else:
            tab_names = ["Trip Log", "Fuel", "Maintenance", "Incident"]
            print(f"Switched to tab: {tab_names[index]}")

    bottom_nav = ft.NavigationBar(
        selected_index=0,
        on_change=handle_tab_change,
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
        route="/home", appbar=app_bar, controls=[body_stack],
        navigation_bar=bottom_nav, padding=0,
    )
    refresh_entries = view.bind_history(page, client, "trip_log", entries_column, render_entries)
    return view
