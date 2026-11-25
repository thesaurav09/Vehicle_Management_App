"""Transport Log startup screen."""

import flet as ft
from utilities.theme import BACKGROUND, TEXT_SECONDARY, BRAND_ORANGE


def build_splash_screen(page: ft.Page):
    # --- Visual elements -----------------------------------------------
    logo = ft.Image(
        src="Kamakhya_Logo.png",  # place your logo PNG in an
                                          # "assets" folder next to main.py
        width=462,
        height=620,
        fit=ft.BoxFit.CONTAIN,  # Flet 1.0+ renamed ImageFit -> BoxFit
    )

    syncing_bar = ft.Column(
        [
            ft.ProgressBar(width=300, color=BRAND_ORANGE),
            ft.Text("Syncing...", color=TEXT_SECONDARY, size=14),
        ],
        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=8,
    )

    # --- Layout: logo centered, syncing bar pinned near the bottom -----
    splash_content = ft.Column(
        [
            ft.Container(expand=True),  # pushes logo toward vertical center
            logo,
            syncing_bar,
            ft.Container(height=40),    # bottom breathing room
        ],
        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        expand=True,
    )

    container = ft.Container(
        content=splash_content,
        bgcolor=BACKGROUND,
        expand=True,
    )

    return container
