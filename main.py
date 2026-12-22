"""Production-oriented entry point for the Vehicle Management Log app.

Authentication flow:
1. The Flet app asks the Render backend to start Google sign-in.
2. Google redirects to the backend callback; OAuth credentials stay on Render.
3. The backend verifies Google's ID token and checks Driver_Master.
4. The app receives a short-lived backend session token by polling the login flow.

The mobile app must not contain GOOGLE_CLIENT_SECRET or FLEET_API_SECRET.
"""
from __future__ import annotations

import os
import asyncio
import traceback
from pathlib import Path
from typing import Any

import flet as ft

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

def main(page: ft.Page):
    page.title = "Transport Log"
    page.theme = get_app_theme()
    page.bgcolor = BACKGROUND
    page.padding = 0

    url_launcher = ft.UrlLauncher()

    app_state: dict[str, Any] = {
        "email": "",
        "driver_name": "",
        "login_message": "",
        "active_tab": 0,
    }

    def signed_in_email() -> str:
        return str(app_state.get("email") or "").strip().casefold()

    def show_login(message: str | None = None):
        if message is not None:
            app_state["login_message"] = message
        page.views.clear()
        notice = str(app_state.get("login_message") or "")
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
                disabled=False,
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

    def show_auth_wait():
        page.views.clear()
        page.views.append(
            ft.View(
                route="/google-sign-in",
                controls=[
                    ft.Container(
                        content=ft.Column(
                            controls=[
                                ft.ProgressRing(color=BRAND_ORANGE),
                                ft.Text("Waiting for Google sign-in...", size=19, weight=ft.FontWeight.W_500),
                                ft.Text(
                                    "Complete Google sign-in in the browser that opened. "
                                    "Then return to this app; it will continue automatically.",
                                    size=13,
                                    color="#666666",
                                    text_align=ft.TextAlign.CENTER,
                                ),
                            ],
                            alignment=ft.MainAxisAlignment.CENTER,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=18,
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

    async def login_click(e):
        client = FleetClient()
        app_state["client"] = client
        try:
            # The backend starts a server-side Google OAuth flow. The Web
            # OAuth client secret remains on Render and is never packaged.
            start = await asyncio.to_thread(client.start_google_login)
            login_id = str(start.get("login_id") or "")
            authorization_url = str(start.get("authorization_url") or "")
            if not login_id or not authorization_url.startswith("https://"):
                raise BackendError("The backend did not return a valid sign-in URL.")

            show_auth_wait()

            await url_launcher.launch_url(authorization_url)

            # Poll the backend using a random one-time login ID. The actual
            # Google authorization code and OAuth secret never enter the APK.
            for _ in range(150):  # up to five minutes
                await asyncio.sleep(2)
                result = await asyncio.to_thread(client.poll_google_login, login_id)
                status = result.get("status")

                if status == "authenticated":
                    app_state["email"] = client.email
                    app_state["driver_name"] = client.driver_name
                    app_state["login_message"] = ""
                    await check_access_and_continue(client.email)
                    return

                if status in {"denied", "expired"}:
                    raise BackendError(
                        str(result.get("detail") or "Google sign-in was not completed.")
                    )

            raise BackendError("Sign-in timed out. Please return to the app and try again.")

        except BackendError as exc:
            app_state["client"] = None
            client.clear_session()
            show_login(str(exc))
        except Exception as exc:
            print(f"[GOOGLE LOGIN ERROR] {type(exc).__name__}: {exc}", flush=True)
            app_state["client"] = None
            client.clear_session()
            show_login("Could not complete Google Sign-In. Check your internet connection and try again.")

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
        client = app_state.get("client")
        if client is not None:
            client.clear_session()
        app_state["email"] = ""
        app_state["client"] = None
        app_state["driver_name"] = ""
        app_state["login_message"] = ""
        show_login()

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

    # Always start at login: no hard-coded email or bypass of Driver_Master.
    show_login()


if __name__ == "__main__":
    run_port = int(os.getenv("PORT", "8550"))
    # Build/runtime selects the native target for the APK. Google sign-in
    # is completed by the Render backend in the system browser.
    app_dir = Path(__file__).resolve().parent
    assets_dir = (app_dir / "assets").resolve()
    ft.run(main, port=run_port, assets_dir=str(assets_dir))