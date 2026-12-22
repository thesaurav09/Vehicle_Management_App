"""HTTP client for the Vehicle Management FastAPI backend.

The mobile application holds only a short-lived application access token.
It never contains the Apps Script secret, JWT signing secret, or Google
OAuth client secret.
"""

from __future__ import annotations

import os
from typing import Any

import httpx


DEFAULT_API_URL = "https://vehicle-management-app-x7x3.onrender.com"
HTTP = httpx.Client(timeout=httpx.Timeout(90.0, connect=15.0))


class BackendError(RuntimeError):
    """A safe, user-displayable backend error."""


class BackendConnectionError(BackendError):
    """Transient network or timeout error while contacting the backend."""


class FleetClient:
    def __init__(self) -> None:
        self.url = os.getenv("FLEET_API_URL", DEFAULT_API_URL).strip().rstrip("/")
        if not self.url.startswith("https://"):
            raise BackendError("The backend URL must use HTTPS.")
        self.access_token: str | None = None
        self.email = ""
        self.driver_name = ""
        self.vehicles: tuple[str, ...] = ()

    def clear_session(self) -> None:
        self.access_token = None
        self.email = ""
        self.driver_name = ""
        self.vehicles = ()

    def _request(self, method: str, path: str, *, authenticated: bool = True, **kwargs: Any) -> dict:
        headers = dict(kwargs.pop("headers", {}) or {})
        if authenticated:
            if not self.access_token:
                raise BackendError("Please sign in again.")
            headers["Authorization"] = f"Bearer {self.access_token}"

        try:
            response = HTTP.request(
                method,
                f"{self.url}{path}",
                headers=headers,
                **kwargs,
            )
        except httpx.HTTPError as exc:
            raise BackendConnectionError(
                "The backend could not be reached. Check your internet connection and try again."
            ) from exc

        try:
            body = response.json()
        except ValueError as exc:
            raise BackendError(
                f"The backend returned an unexpected response (HTTP {response.status_code})."
            ) from exc

        if not isinstance(body, dict):
            raise BackendError("The backend returned an unexpected response.")

        if response.status_code == 401 and authenticated:
            self.clear_session()

        if response.is_error:
            detail = body.get("detail") or body.get("message")
            if isinstance(detail, str):
                raise BackendError(detail)
            raise BackendError(f"Backend request failed (HTTP {response.status_code}).")

        return body

    def start_google_login(self) -> dict:
        """Ask FastAPI to start a server-side Google OAuth flow."""
        return self._request(
            "POST",
            "/auth/google/start",
            authenticated=False,
        )

    def poll_google_login(self, login_id: str) -> dict:
        """Poll the one-time login flow; save the app session when approved."""
        result = self._request(
            "POST",
            "/auth/google/poll",
            authenticated=False,
            json={"login_id": login_id},
        )

        status = result.get("status")
        if status == "authenticated":
            token = result.get("access_token")
            email = result.get("email")
            if not isinstance(token, str) or not token:
                raise BackendError("The backend did not return an application session.")
            if not isinstance(email, str) or not email:
                raise BackendError("The backend did not return a verified email.")
            self.access_token = token
            self.email = email.strip().casefold()
            self.driver_name = str(result.get("driver_name") or "")
            self.vehicles = tuple(result.get("vehicles") or [])

        elif status == "denied":
            raise BackendError(str(result.get("detail") or "This Google account is not authorized."))

        elif status == "expired":
            raise BackendError("The sign-in request expired. Please try again.")

        return result

    def validate_driver_access(self) -> dict:
        result = self._request("GET", "/session")
        self.email = str(result.get("email") or self.email).strip().casefold()
        self.driver_name = str(result.get("driver_name") or "")
        self.vehicles = tuple(result.get("vehicles") or [])
        return result

    def get_vehicle_list(self) -> tuple[str, ...]:
        return self.vehicles

    def get_driver_name(self, _email: str) -> str:
        return self.driver_name

    def entries(self, kind: str, before: int | None = None, refresh: bool = False) -> dict:
        params: dict[str, Any] = {"refresh": refresh}
        if before is not None:
            params["before"] = before
        return self._request("GET", f"/logs/{kind}", params=params)

    def odometer(self, kind: str, vehicle: str, exclude: int | None = None):
        if not vehicle:
            return ""
        params: dict[str, Any] = {"vehicle": vehicle}
        if exclude is not None:
            params["exclude"] = exclude
        return self._request("GET", f"/odometer/{kind}", params=params)["value"]

    def submit(self, kind: str, entry: dict, request_id: str, action: str = "insert") -> dict:
        try:
            return self._request(
                "POST",
                f"/logs/{kind}",
                json={
                    "action": action,
                    "entry": entry,
                    "request_id": str(request_id),
                },
            )
        except BackendError as exc:
            return {"success": False, "error": str(exc)}