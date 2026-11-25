"""
drawer.py
---------
Matches Image 3: the side panel opened by tapping the menu (hamburger)
icon in the AppBar. Shows app name + logo at top, a list of menu items,
and the signed-in user's email pinned at the bottom.
"""

import flet as ft
from utilities.theme import TEXT_PRIMARY, DIVIDER_GREY, BRAND_ORANGE


def build_drawer(signed_in_email: str, on_self_service_tap):
    """
    `signed_in_email` comes from the Google Sign-In step (Phase 2 of the
    plan) - this file just displays it, it doesn't handle signing in
    itself.

    `on_self_service_tap` is a callback for the one menu item that's
    actually wired to real navigation in this proof-of-concept - About/
    Feedback/Share/App Gallery/Add Shortcut are shown for visual parity
    with your screenshot but don't need real behavior for a first build.
    """

    header = ft.Container(
        content=ft.Row(
            [
                ft.Image(src="App_Logo.png", width=60, height=60),
                ft.Text("Transport Log", size=20, weight=ft.FontWeight.BOLD),
            ],
            spacing=14,
        ),
        padding=ft.Padding.symmetric(horizontal=20, vertical=24),
        border=ft.Border.only(bottom=ft.BorderSide(1, DIVIDER_GREY)),
    )

    def menu_item(icon, label, on_click=None):
        """One reusable row-builder, instead of repeating the same Row/
        Icon/Text/padding code 6 times for each menu entry."""
        return ft.Container(
            content=ft.Row(
                [ft.Icon(icon, color="#555555"), ft.Text(label, size=16, color=TEXT_PRIMARY)],
                spacing=20,
            ),
            padding=ft.Padding.symmetric(horizontal=20, vertical=16),
            on_click=on_click,
            ink=True,
        )

    menu_items = ft.Column(
        [
            menu_item(ft.Icons.LIST_ALT, "Self Service Log", on_click=lambda e: on_self_service_tap()),
            ft.Container(height=1, bgcolor=DIVIDER_GREY, margin=ft.Margin.symmetric(vertical=4)),
            menu_item(ft.Icons.INFO_OUTLINE, "About"),
            menu_item(ft.Icons.ERROR_OUTLINE, "Feedback"),
            menu_item(ft.Icons.SHARE_OUTLINED, "Share"),
            ft.Container(height=1, bgcolor=DIVIDER_GREY, margin=ft.Margin.symmetric(vertical=4)),
            menu_item(ft.Icons.GRID_VIEW, "App Gallery"),
            menu_item(ft.Icons.PUSH_PIN_OUTLINED, "Add Shortcut"),
        ],
        spacing=0,
    )

    # Bottom-pinned account row, matching the "M | email" row in Image 3.
    first_letter = signed_in_email[0].upper() if signed_in_email else "?"
    account_row = ft.Container(
        content=ft.Row(
            [
                ft.CircleAvatar(content=ft.Text(first_letter), bgcolor=BRAND_ORANGE, color="#FFFFFF"),
                ft.Text(signed_in_email, size=14, color="#555555", overflow=ft.TextOverflow.ELLIPSIS, expand=True),
            ],
            spacing=14,
        ),
        padding=ft.Padding.symmetric(horizontal=20, vertical=16),
        border=ft.Border.only(top=ft.BorderSide(1, DIVIDER_GREY)),
    )

    # NOTE: ft.NavigationDrawer lays its `controls` out as a plain list,
    # not a flex container - so `expand=True` on the spacer below may not
    # always push account_row all the way to the bottom on every platform.
    # If that's the case when you test this on a device, wrap everything
    # in a fixed-height ft.Column(height=page.height) instead.
    return ft.NavigationDrawer(
        controls=[
            header,
            menu_items,
            ft.Container(expand=True),  # pushes account_row to the bottom
            account_row,
        ],
    )
