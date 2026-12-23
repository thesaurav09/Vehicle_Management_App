"""Production-oriented entry point for the Vehicle Management Log app.

Authentication flow:
1. On launch, restore any saved session from SharedPreferences and verify it.
2. Otherwise, ask the Render backend to start Google sign-in in a Custom Tab.
3. Google redirects to the backend callback, which redirects back to the APK
   via transportlog://auth/callback.
4. The app saves the backend session token locally so the driver stays signed in.
"""
from __future__ import annotations

import asyncio
import json
import os
import traceback
from pathlib import Path
from typing import Any

import flet as ft

from backend.api_client import BackendConnectionError, BackendError, FleetClient
from utilities.theme import get_app_theme, BACKGROUND, BRAND_ORANGE
from screens.splash_screen import build_splash_screen
from screens.home_screen import build_home_screen
from screens.drawer import build_drawer
from screens.form_screen import build_form_screen as build_self_service_form
from data_log.trip_log import build_trip_log_form
from data_log.fuel_log import build_fuel_log_form, build_fuel_log_screen
from data_log.maintenance_log import build_maintenance_log_form, build_maintenance_log_screen
from data_log.incident_log import build_incident_log_form, build_incident_log_screen

SESSION_STORAGE_KEY = "fleet_auth_session_v1"


def main(page: ft.Page):
    page.title = "Transport Log"
    app_theme = get_app_theme()
    page.theme = app_theme
    page.dark_theme = app_theme
    page.theme_mode = ft.ThemeMode.LIGHT
    page.bgcolor = BACKGROUND
    page.padding = 0

    url_launcher = ft.UrlLauncher()
    prefs = ft.SharedPreferences()

    app_state: dict[str, Any] = {
        "email": "",
        "driver_name": "",
        "login_message": "",
        "active_tab": 0,
        "client": None,
    }

    def signed_in_email() -> str:
        return str(app_state.get("email") or "").strip().casefold()

    async def save_session(access_token: str, email: str, driver_name: str) -> None:
        payload = json.dumps({
            "access_token": access_token,
            "email": email,
            "driver_name": driver_name,
        })
        try:
            await prefs.set(SESSION_STORAGE_KEY, payload)
        except Exception as exc:
            print(f"[SESSION SAVE WARNING] {exc}", flush=True)

    async def clear_saved_session() -> None:
        try:
            await prefs.remove(SESSION_STORAGE_KEY)
        except Exception as exc:
            print(f"[SESSION CLEAR WARNING] {exc}", flush=True)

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
            ft.Text("Vehicle Management System", size=18, weight=ft.FontWeight.W_500, color="#1A1A1A"),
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
                bgcolor=BACKGROUND,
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

    def show_checking_access(email: str, subtitle: str = "Checking your account against Driver_Master."):
        page.views.clear()
        page.views.append(
            ft.View(
                route="/checking-access",
                bgcolor=BACKGROUND,
                controls=[
                    ft.Container(
                        content=ft.Column(
                            controls=[
                                ft.ProgressRing(color=BRAND_ORANGE),
                                ft.Text("Verifying driver access...", size=18, weight=ft.FontWeight.W_500, color="#1A1A1A"),
                                ft.Text(email, size=13, color="#666666"),
                                ft.Text(subtitle, size=12, color="#777777", text_align=ft.TextAlign.CENTER),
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
                bgcolor=BACKGROUND,
                appbar=ft.AppBar(title=ft.Text("Access Denied")),
                controls=[
                    ft.Container(
                        content=ft.Column(
                            controls=[
                                ft.Icon(ft.Icons.LOCK_OUTLINE, size=56, color="#B3261E"),
                                ft.Text("You do not have access to this app.", size=22, weight=ft.FontWeight.BOLD, color="#1A1A1A"),
                                ft.Text(email or "No verified Google email", size=13, color="#666666"),
                                ft.Text(message, size=14, text_align=ft.TextAlign.CENTER, color="#1A1A1A"),
                                ft.Text(
                                    "Ask the administrator to confirm your Name, Email and Status = TRUE in Driver_Master.",
                                    size=13,
                                    text_align=ft.TextAlign.CENTER,
                                    color="#666666",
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
                bgcolor=BACKGROUND,
                controls=[
                    ft.Container(
                        content=ft.Column(
                            controls=[
                                ft.ProgressRing(color=BRAND_ORANGE),
                                ft.Text("Waiting for Google sign-in...", size=19, weight=ft.FontWeight.W_500, color="#1A1A1A"),
                                ft.Text(
                                    "Complete Google sign-in in the browser. "
                                    "You will be returned to this app automatically.",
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

    async def restore_saved_session():
        try:
            raw = await prefs.get(SESSION_STORAGE_KEY)
        except Exception as exc:
            print(f"[SESSION RESTORE WARNING] {exc}", flush=True)
            show_login()
            return

        if not raw:
            show_login()
            return

        try:
            saved = json.loads(raw)
            token = str(saved.get("access_token") or "")
            email = str(saved.get("email") or "").strip().casefold()
            driver_name = str(saved.get("driver_name") or "")
        except Exception:
            await clear_saved_session()
            show_login()
            return

        if not token or not email:
            await clear_saved_session()
            show_login()
            return

        client = FleetClient()
        client.restore_session(token, email, driver_name)
        app_state["client"] = client
        app_state["email"] = email
        app_state["driver_name"] = driver_name
        await check_access_and_continue(email, from_saved_session=True)

    async def login_click(e):
        client = FleetClient()
        app_state["client"] = client
        try:
            start = await asyncio.to_thread(client.start_google_login)
            login_id = str(start.get("login_id") or "")
            authorization_url = str(start.get("authorization_url") or "")
            if not login_id or not authorization_url.startswith("https://"):
                raise BackendError("The backend did not return a valid sign-in URL.")

            show_auth_wait()

            launch_kwargs: dict[str, Any] = {}
            if hasattr(ft, "LaunchMode"):
                if hasattr(ft.LaunchMode, "IN_APP_BROWSER_VIEW"):
                    launch_kwargs["mode"] = ft.LaunchMode.IN_APP_BROWSER_VIEW
                elif hasattr(ft.LaunchMode, "EXTERNAL_APPLICATION"):
                    launch_kwargs["mode"] = ft.LaunchMode.EXTERNAL_APPLICATION
            await url_launcher.launch_url(authorization_url, **launch_kwargs)

            consecutive_network_errors = 0
            for _ in range(150):  # up to five minutes
                await asyncio.sleep(2)
                try:
                    result = await asyncio.to_thread(client.poll_google_login, login_id)
                    consecutive_network_errors = 0
                except BackendConnectionError:
                    consecutive_network_errors += 1
                    if consecutive_network_errors >= 10:
                        raise
                    continue

                status = result.get("status")

                if status == "authenticated":
                    app_state["email"] = client.email
                    app_state["driver_name"] = client.driver_name
                    app_state["login_message"] = ""
                    if client.access_token:
                        await save_session(client.access_token, client.email, client.driver_name)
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

    async def check_access_and_continue(email: str | None = None, *, from_saved_session: bool = False):
        email_to_check = (email or signed_in_email()).strip().casefold()
        client = app_state.get("client")
        if not email_to_check or client is None or client.email != email_to_check:
            show_login("Please sign in with Google first.")
            return

        show_checking_access(
            email_to_check,
            "Restoring your saved session..." if from_saved_session else "Checking your account against Driver_Master.",
        )
        try:
            result = await asyncio.to_thread(client.validate_driver_access)
        except BackendConnectionError as exc:
            # Keep the saved session on temporary network/cold-start failure so the user can retry.
            result = {"allowed": False, "reason": str(exc)}
        except BackendError as exc:
            # Token expired or revoked (HTTP 401): clear saved session and return to login.
            if not client.access_token:
                await clear_saved_session()
                app_state["client"] = None
                app_state["email"] = ""
                app_state["driver_name"] = ""
                show_login(str(exc))
                return
            result = {"allowed": False, "reason": f"Driver access could not be verified: {exc}"}
        except Exception:
            traceback.print_exc()
            result = {"allowed": False, "reason": "Driver access could not be verified."}

        if app_state.get("client") is not client:
            return
        if result.get("allowed"):
            app_state["email"] = email_to_check
            app_state["driver_name"] = str(result.get("driver_name") or "")
            app_state["login_message"] = ""
            if client.access_token:
                await save_session(client.access_token, email_to_check, app_state["driver_name"])
            print(f"[ACCESS] Granted to {app_state['driver_name']} ({email_to_check})")
            show_splash()
        else:
            reason = str(result.get("reason") or "Driver_Master did not authorize this account.")
            print(f"[ACCESS] Denied for {email_to_check}: {reason}")
            app_state["email"] = email_to_check
            show_access_denied(reason)

    async def retry_access_click(e):
        await check_access_and_continue(signed_in_email())

    async def sign_out_click(e):
        client = app_state.get("client")
        if client is not None:
            client.clear_session()
        await clear_saved_session()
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
                bgcolor=BACKGROUND,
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
        if getattr(view, "bgcolor", None) is None:
            view.bgcolor = BACKGROUND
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

    pop_to_home = pop_to_previous_view

    def _append_form_view(view: ft.View):
        if getattr(view, "bgcolor", None) is None:
            view.bgcolor = BACKGROUND
        page.views.append(view)
        page.update()

    def show_self_service_form():
        try:
            _append_form_view(
                build_self_service_form(
                    page,
                    client=app_state["client"],
                    signed_in_email=signed_in_email(),
                    on_cancel=pop_to_previous_view,
                    on_saved=handle_form_saved,
                )
            )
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
            _append_form_view(form)
        except Exception as exc:
            traceback.print_exc()
            page.show_dialog(ft.SnackBar(ft.Text(f"Couldn't open Trip Log form: {exc}")))

    def show_fuel_log_form(existing_entry=None):
        try:
            _append_form_view(
                build_fuel_log_form(
                    page,
                    client=app_state["client"],
                    signed_in_email=signed_in_email(),
                    on_cancel=pop_to_previous_view,
                    on_saved=handle_fuel_form_saved,
                )
            )
        except Exception as exc:
            traceback.print_exc()
            page.show_dialog(ft.SnackBar(ft.Text(f"Couldn't open Fuel Log form: {exc}")))

    def show_maintenance_log_form(existing_entry=None):
        try:
            _append_form_view(
                build_maintenance_log_form(
                    page,
                    client=app_state["client"],
                    signed_in_email=signed_in_email(),
                    on_cancel=pop_to_previous_view,
                    on_saved=handle_maintenance_form_saved,
                )
            )
        except Exception as exc:
            traceback.print_exc()
            page.show_dialog(ft.SnackBar(ft.Text(f"Couldn't open Maintenance Log form: {exc}")))

    def show_incident_log_form(existing_entry=None):
        try:
            _append_form_view(
                build_incident_log_form(
                    page,
                    client=app_state["client"],
                    signed_in_email=signed_in_email(),
                    on_cancel=pop_to_previous_view,
                    on_saved=handle_incident_form_saved,
                )
            )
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

    # Restore saved session if present; otherwise show the login screen.
    page.run_task(restore_saved_session)


if __name__ == "__main__":
    run_port = int(os.getenv("PORT", "8550"))
    app_dir = Path(__file__).resolve().parent
    assets_dir = (app_dir / "assets").resolve()
    ft.run(main, port=run_port, assets_dir=str(assets_dir))