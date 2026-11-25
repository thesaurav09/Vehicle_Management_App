"""Production-oriented entry point for the Vehicle Management Log app.

Authentication flow:
1. Google OAuth authenticates the user.
2. The Google profile must contain a verified email.
3. FleetClient.validate_driver_access() checks that email against Driver_Master.
4. Only an authorized driver can enter the existing app screens.

Configure these environment variables before running:
    GOOGLE_CLIENT_ID
    GOOGLE_CLIENT_SECRET
    GOOGLE_REDIRECT_URL (defaults to http://localhost:8550/oauth_callback for local development)

The redirect URL must exactly match an Authorized redirect URI in Google Cloud Console.
"""
from __future__ import annotations

import asyncio
import os
import traceback
from typing import Any

import flet as ft
from flet.auth.providers import GoogleOAuthProvider

from backend.api_client import BackendError, FleetClient
from utilities.theme import get_app_theme, BACKGROUND, BRAND_ORANGE
from screens.splash_screen import build_splash_screen
from screens.home_screen import build_home_screen
from screens.drawer import build_drawer
from screens.form_screen import build_form_screen as build_self_service_form
from data_log.trip_log import build_trip_log_form
from data_log.fuel_log import build_fuel_log_form, build_fuel_log_screen
from data_log.maintenance_log import build_maintenance_log_form, build_maintenance_log_screen
from data_log.incident_log import build_incident_log_form, build_incident_log_screen


# Load credentials from a .env file located next to main.py (works no matter
# which folder you start the app from). Real environment variables still win.
try:
    from pathlib import Path
    from dotenv import load_dotenv

    _ENV_PATH = Path(__file__).resolve().parent / ".env"
    load_dotenv(dotenv_path=_ENV_PATH, override=False, encoding="utf-8-sig")
    print(f"[ENV] .env path: {_ENV_PATH} (exists={_ENV_PATH.exists()})")
except ImportError:
    print("[ENV] python-dotenv not installed. Run: pip install python-dotenv")


def _clean_env(name: str, default: str = "") -> str:
    """Read an env var and strip whitespace and accidental quotes."""
    return os.getenv(name, default).strip().strip('"').strip("'").strip()


LOCAL_REDIRECT_URL = "http://localhost:8550/oauth_callback"

GOOGLE_CLIENT_ID = _clean_env("GOOGLE_CLIENT_ID")

GOOGLE_CLIENT_SECRET = _clean_env("GOOGLE_CLIENT_SECRET")

GOOGLE_REDIRECT_URL = _clean_env("GOOGLE_REDIRECT_URL", LOCAL_REDIRECT_URL)

print(
    f"[ENV] CLIENT_ID loaded={bool(GOOGLE_CLIENT_ID)}, "
    f"CLIENT_SECRET loaded={bool(GOOGLE_CLIENT_SECRET)}, "
    f"REDIRECT={GOOGLE_REDIRECT_URL}"
)


def _profile_value(user: Any, key: str) -> Any:
    """Read a Google profile field from mapping-like or attribute-based users."""
    if user is None:
        return None
    if isinstance(user, dict):
        return user.get(key)
    try:
        value = user[key]
        if value is not None:
            return value
    except (KeyError, TypeError, AttributeError, IndexError):
        pass
    return getattr(user, key, None)


def _is_true(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().casefold() in {"true", "1", "yes"}


def main(page: ft.Page):
    page.title = "Transport Log"
    page.theme = get_app_theme()
    page.bgcolor = BACKGROUND
    page.padding = 0

    app_state: dict[str, Any] = {
        "email": "",
        "driver_name": "",
        "login_message": "",
        "active_tab": 0,
    }

    google_provider = None
    oauth_config_error = ""
    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET:
        oauth_config_error = (
            "Google Sign-In is not configured. Set GOOGLE_CLIENT_ID and "
            "GOOGLE_CLIENT_SECRET in the environment, then restart the app."
        )
    else:
        try:
            google_provider = GoogleOAuthProvider(
                client_id=GOOGLE_CLIENT_ID,
                client_secret=GOOGLE_CLIENT_SECRET,
                redirect_url=GOOGLE_REDIRECT_URL,
            )
        except Exception as exc:
            oauth_config_error = f"Could not configure Google Sign-In: {exc}"
            print(f"[OAUTH CONFIG ERROR] {exc!r}")

    def signed_in_email() -> str:
        return str(app_state.get("email") or "").strip().casefold()

    def show_login(message: str | None = None):
        if message is not None:
            app_state["login_message"] = message
        page.views.clear()
        notice = str(app_state.get("login_message") or oauth_config_error or "")
        controls: list[ft.Control] = [
            ft.Image(src="kamakhya_logo.png", width=150, height=150, fit=ft.BoxFit.CONTAIN),
            ft.Row(
                [
                    ft.Text("KAMAKHYA", size=24, weight=ft.FontWeight.BOLD, color="#1A1A1A"),
                    ft.Text(" BIOFUELS", size=24, weight=ft.FontWeight.BOLD, color=BRAND_ORANGE),
                ],
                alignment=ft.MainAxisAlignment.CENTER,
                spacing=0,
            ),
            ft.Text("Vehicle Management System", size=18, weight=ft.FontWeight.W_500),
            ft.Text(
                "Sign in with your Google account. Access is granted only to active drivers in Driver_Master.",
                size=13,
                color="#666666",
                text_align=ft.TextAlign.CENTER,
            ),
        ]
        if notice:
            controls.append(ft.Text(notice, color="#B3261E", size=13, text_align=ft.TextAlign.CENTER))
        controls.append(
            ft.Button(
                "Sign in with Google",
                icon=ft.Icons.LOGIN,
                on_click=login_click,
                disabled=(google_provider is None),
            )
        )
        page.views.append(
            ft.View(
                route="/login",
                controls=[
                    ft.Container(
                        content=ft.Column(
                            controls=controls,
                            alignment=ft.MainAxisAlignment.CENTER,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=18,
                            tight=True,
                        ),
                        padding=32,
                        expand=True,
                        alignment=ft.Alignment.CENTER,
                    )
                ],
                padding=0,
            )
        )
        page.update()

    def show_checking_access(email: str):
        page.views.clear()
        page.views.append(
            ft.View(
                route="/checking-access",
                controls=[
                    ft.Container(
                        content=ft.Column(
                            controls=[
                                ft.ProgressRing(color=BRAND_ORANGE),
                                ft.Text("Verifying driver access...", size=18, weight=ft.FontWeight.W_500),
                                ft.Text(email, size=13, color="#666666"),
                                ft.Text("Checking your account against Driver_Master.", size=12, color="#777777"),
                            ],
                            alignment=ft.MainAxisAlignment.CENTER,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=16,
                        ),
                        padding=32,
                        expand=True,
                        alignment=ft.Alignment.CENTER,
                    )
                ],
                padding=0,
            )
        )
        page.update()

    def show_access_denied(message: str):
        email = signed_in_email()
        page.views.clear()
        page.views.append(
            ft.View(
                route="/access-denied",
                appbar=ft.AppBar(title=ft.Text("Access Denied")),
                controls=[
                    ft.Container(
                        content=ft.Column(
                            controls=[
                                ft.Icon(ft.Icons.LOCK_OUTLINE, size=56, color="#B3261E"),
                                ft.Text("You do not have access to this app.", size=22, weight=ft.FontWeight.BOLD),
                                ft.Text(email or "No verified Google email", size=13, color="#666666"),
                                ft.Text(message, size=14, text_align=ft.TextAlign.CENTER),
                                ft.Text(
                                    "Ask the administrator to confirm your Name, Email and Status = TRUE in Driver_Master.",
                                    size=13,
                                    text_align=ft.TextAlign.CENTER,
                                ),
                                ft.Row(
                                    controls=[
                                        ft.OutlinedButton("Retry access check", on_click=retry_access_click),
                                        ft.Button("Sign in with another account", on_click=sign_out_click),
                                    ],
                                    alignment=ft.MainAxisAlignment.CENTER,
                                    wrap=True,
                                ),
                            ],
                            alignment=ft.MainAxisAlignment.CENTER,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=16,
                        ),
                        padding=32,
                        expand=True,
                    )
                ],
                padding=0,
            )
        )
        page.update()

    async def login_click(e):
        if google_provider is None:
            show_login(oauth_config_error or "Google Sign-In is not configured.")
            return
        try:
            await page.login(
                google_provider,
                scope=["openid", "email", "profile"],
                fetch_user=True,
            )
        except Exception as exc:
            print(f"[GOOGLE LOGIN ERROR] {exc!r}")
            show_login(f"Could not start Google Sign-In: {exc}")

    async def handle_google_login(e: ft.LoginEvent):
        """Accept only a Google profile containing an explicitly verified email."""
        if getattr(e, "error", None):
            description = getattr(e, "error_description", None)
            message = f"Google Sign-In failed: {e.error}"
            if description:
                message += f" ({description})"
            print(f"[GOOGLE LOGIN ERROR] {message}")
            show_login(message)
            return

        auth = getattr(page, "auth", None)
        user = getattr(auth, "user", None)
        email = str(_profile_value(user, "email") or "").strip().casefold()
        email_verified = _profile_value(user, "email_verified")
        if not email:
            app_state["login_message"] = "Google did not return an email address. Sign in again and grant email access."
            sign_out_click(None)
            return
        if not _is_true(email_verified):
            app_state["login_message"] = "Google did not confirm that this email is verified. Use a verified Google account."
            sign_out_click(None)
            return

        app_state["email"] = email
        app_state["login_message"] = ""
        app_state["client"] = FleetClient(email)
        await check_access_and_continue(email)

    async def check_access_and_continue(email: str | None = None):
        email_to_check = (email or signed_in_email()).strip().casefold()
        client = app_state.get("client")
        if not email_to_check or client is None or client.email != email_to_check:
            show_login("Please sign in with Google first.")
            return

        show_checking_access(email_to_check)
        try:
            # validate_driver_access performs a fresh live Driver_Master lookup
            # and rejects missing email/name/TRUE status or API failures.
            result = await asyncio.to_thread(client.validate_driver_access)
        except BackendError as exc:
            result = {"allowed": False, "reason": f"Driver access could not be verified: {exc}"}
        except Exception:
            traceback.print_exc()
            result = {"allowed": False, "reason": "Driver access could not be verified. Check the Flet terminal."}

        if app_state.get("client") is not client:
            return
        if result.get("allowed"):
            app_state["email"] = email_to_check
            app_state["driver_name"] = str(result.get("driver_name") or "")
            app_state["login_message"] = ""
            print(f"[ACCESS] Granted to {app_state['driver_name']} ({email_to_check})")

            show_splash()
        else:
            reason = str(result.get("reason") or "Driver_Master did not authorize this account.")
            print(f"[ACCESS] Denied for {email_to_check}: {reason}")
            app_state["email"] = email_to_check
            show_access_denied(reason)

    async def retry_access_click(e):
        await check_access_and_continue(signed_in_email())

    def sign_out_click(e):
        app_state["email"] = ""
        app_state.pop("client", None)
        app_state["driver_name"] = ""
        # The login message is retained for unverified/missing-email failures.
        try:
            if getattr(page, "auth", None) is not None:
                page.logout()
            else:
                show_login(app_state.get("login_message") or "")
        except Exception as exc:
            print(f"[LOGOUT WARNING] {exc!r}")
            show_login(app_state.get("login_message") or "")

    def handle_google_logout(e):
        app_state["email"] = ""
        app_state.pop("client", None)
        app_state["driver_name"] = ""
        show_login(app_state.get("login_message") or "")

    def show_splash():
        page.views.clear()
        page.views.append(
            ft.View(
                route="/splash",
                controls=[build_splash_screen(page)],
                padding=0,
            )
        )
        page.update()
        show_home()

    def show_history(index, builder, open_form, **kwargs):
        app_state["active_tab"] = index
        view = builder(
            page, client=app_state["client"], on_open_drawer=open_drawer,
            on_open_form=open_form, on_tab_change=handle_tab_change, **kwargs,
        )
        page.views[:] = [view]
        page.update()
        page.run_task(view.load_entries)

    def show_home():
        show_history(0, build_home_screen, show_trip_log_form, on_open_vehicle=handle_vehicle_tapped)

    def show_fuel_home():
        show_history(1, build_fuel_log_screen, show_fuel_log_form)

    def show_maintenance_home():
        show_history(2, build_maintenance_log_screen, show_maintenance_log_form)

    def show_incident_home():
        show_history(3, build_incident_log_screen, show_incident_log_form)

    def handle_tab_change(index: int):
        if index == 0:
            show_home()
        elif index == 1:
            show_fuel_home()
        elif index == 2:
            show_maintenance_home()
        elif index == 3:
            show_incident_home()

    def open_drawer():
        page.drawer = build_drawer(
            signed_in_email=signed_in_email(),
            on_self_service_tap=handle_self_service_tapped,
        )
        page.update()
        page.run_task(page.show_drawer)

    def handle_self_service_tapped():
        async def close_then_show_form():
            await page.close_drawer()
            show_self_service_form()
        page.run_task(close_then_show_form)

    def handle_vehicle_tapped(vehicle_no):
        label = vehicle_no if vehicle_no else "All"
        print(f"Opening entries for: {label}")

    def pop_to_previous_view():
        if len(page.views) > 1:
            page.views.pop()
        page.update()

    # Retain the callback alias used by older forms, if any.
    pop_to_home = pop_to_previous_view

    def show_self_service_form():
        try:
            page.views.append(
                build_self_service_form(
                    page,
                    client=app_state["client"],
                    signed_in_email=signed_in_email(),
                    on_cancel=pop_to_previous_view,
                    on_saved=handle_form_saved,
                )
            )
            page.update()
        except Exception as exc:
            traceback.print_exc()
            page.show_dialog(ft.SnackBar(ft.Text(f"Couldn't open Self Service form: {exc}")))

    def show_trip_log_form(existing_entry=None):
        try:
            if existing_entry is not None:
                status = " ".join(str(existing_entry.get("trip_status") or "").split()).casefold()
                if status != "trip started":
                    page.show_dialog(ft.SnackBar(ft.Text("Only trips with status 'Trip Started' can be edited.")))
                    return
            form = build_trip_log_form(
                page,
                client=app_state["client"],
                signed_in_email=signed_in_email(),
                on_cancel=pop_to_previous_view,
                on_saved=handle_form_saved,
                existing_entry=dict(existing_entry) if existing_entry is not None else None,
            )
            page.views.append(form)
            page.update()
        except Exception as exc:
            traceback.print_exc()
            page.show_dialog(ft.SnackBar(ft.Text(f"Couldn't open Trip Log form: {exc}")))

    def show_fuel_log_form(existing_entry=None):
        try:
            page.views.append(
                build_fuel_log_form(
                    page,
                    client=app_state["client"],
                    signed_in_email=signed_in_email(),
                    on_cancel=pop_to_previous_view,
                    on_saved=handle_fuel_form_saved,
                )
            )
            page.update()
        except Exception as exc:
            traceback.print_exc()
            page.show_dialog(ft.SnackBar(ft.Text(f"Couldn't open Fuel Log form: {exc}")))

    def show_maintenance_log_form(existing_entry=None):
        try:
            page.views.append(
                build_maintenance_log_form(
                    page,
                    client=app_state["client"],
                    signed_in_email=signed_in_email(),
                    on_cancel=pop_to_previous_view,
                    on_saved=handle_maintenance_form_saved,
                )
            )
            page.update()
        except Exception as exc:
            traceback.print_exc()
            page.show_dialog(ft.SnackBar(ft.Text(f"Couldn't open Maintenance Log form: {exc}")))

    def show_incident_log_form(existing_entry=None):
        try:
            page.views.append(
                build_incident_log_form(
                    page,
                    client=app_state["client"],
                    signed_in_email=signed_in_email(),
                    on_cancel=pop_to_previous_view,
                    on_saved=handle_incident_form_saved,
                )
            )
            page.update()
        except Exception as exc:
            traceback.print_exc()
            page.show_dialog(ft.SnackBar(ft.Text(f"Couldn't open Incident Log form: {exc}")))

    def handle_form_saved():
        show_home()
        page.show_dialog(ft.SnackBar(ft.Text("Entry saved successfully.")))

    def handle_fuel_form_saved():
        show_fuel_home()
        page.show_dialog(ft.SnackBar(ft.Text("Fuel entry saved successfully.")))

    def handle_maintenance_form_saved():
        show_maintenance_home()
        page.show_dialog(ft.SnackBar(ft.Text("Maintenance entry saved successfully.")))

    def handle_incident_form_saved():
        show_incident_home()
        page.show_dialog(ft.SnackBar(ft.Text("Incident entry saved successfully.")))

    # Register OAuth lifecycle handlers before showing the login view.
    page.on_login = handle_google_login
    page.on_logout = handle_google_logout

    # Always start at login: no hard-coded email or bypass of Driver_Master.
    show_login()


if __name__ == "__main__":
    run_port = int(os.getenv("PORT", "8550"))
    # OAuth via page.login() requires the browser-hosted Flet runtime.
    app_dir = Path(__file__).resolve().parent
    assets_dir = (app_dir / "assets").resolve()
    ft.run(main, port=run_port, assets_dir=str(assets_dir), view=ft.AppView.WEB_BROWSER)