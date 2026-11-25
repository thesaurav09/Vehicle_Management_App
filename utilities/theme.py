"""
theme.py
--------
Central place for every color, spacing, and style value used across the app.

WHY THIS FILE EXISTS:
Instead of writing ft.Colors.ORANGE_600 (or a raw hex code) inside every
screen file, every screen imports from here. If the brand color ever
changes, you edit ONE line instead of hunting through 6 files.
"""

import flet as ft

# ---------------------------------------------------------------------------
# BRAND COLORS
# Picked to match the Kamakhya Biofuels logo: green ring/leaf, orange flame,
# and the orange accent used for the active tab + Floating Action Button
# in your current AppSheet screenshots.
# ---------------------------------------------------------------------------
BRAND_ORANGE = "#F5821F"       # FAB background, active tab, Save button text
BRAND_GREEN = "#3C8C3C"        # Logo ring/leaf color, used sparingly as accent
BRAND_GREEN_DARK = "#2E6B2E"   # Slightly darker green, for pressed/hover states

BACKGROUND = "#FFFFFF"         # Main app background (matches your screenshots)
SURFACE_GREY = "#FFFFFF"       # The light grey empty-space area below the list
DIVIDER_GREY = "#FFFFFF"       # Thin line under the AppBar / between list rows
TEXT_PRIMARY = "#1A1A1A"       # Main black-ish text (titles, list items)
TEXT_SECONDARY = "#9E9E9E"     # Placeholder/grey text (e.g. "0" in form fields)

# ---------------------------------------------------------------------------
# SPACING
# Using named constants instead of raw numbers (e.g. padding=16) makes it
# obvious *why* a value was chosen, and keeps spacing consistent app-wide.
# ---------------------------------------------------------------------------
SPACING_SM = 8
SPACING_MD = 16
SPACING_LG = 24

# ---------------------------------------------------------------------------
# A ready-to-use ft.Theme object. Passed once to page.theme in main.py.
# ---------------------------------------------------------------------------
def get_app_theme() -> ft.Theme:
    """
    Builds the Flet Theme object that controls default colors for built-in
    components (buttons, FAB, NavigationBar selection color, etc.) so we
    don't have to manually color every single widget by hand.
    """
    return ft.Theme(
        color_scheme=ft.ColorScheme(
            primary=BRAND_ORANGE,
            secondary=BRAND_GREEN,
            surface=BACKGROUND,
        ),
        # Makes default buttons/FAB use BRAND_ORANGE automatically.
        use_material3=True,
    )
