"""HTTP transport for the server-hosted Flet application."""

import os

import httpx

from utilities.identity import headers_for

HTTP = httpx.Client(timeout=httpx.Timeout(40, connect=5), trust_env=False)


class BackendError(RuntimeError):
    pass


class FleetClient:
    def __init__(self, verified_email: str):
        self.email = verified_email
        self.url = os.getenv("FLEET_API_URL", "https://vehicle-management-app-x7x3.onrender.com").rstrip("/")
        self.secret = os.getenv("FLEET_API_SECRET", "HquE4h150nLOs1hWNYbyO7JsZVTJ4WDoW9XfyAhZFANFKXlkD3lk_tDjox_x0AGb")
        self.driver_name = ""
        self.vehicles = ()

    def call(self, method, path, **kwargs):
        if len(self.secret) < 32:
            raise BackendError("Configure FLEET_API_SECRET on the Flet host.")
        try:
            result = HTTP.request(
                method, self.url + path, headers=headers_for(self.secret, self.email), **kwargs
            )
            body = result.json()
        except (httpx.HTTPError, ValueError) as exc:
            print(f"FastAPI request {method} {path} failed: {type(exc).__name__}", flush=True)
            try:
                health = HTTP.get(f"{self.url}/health", timeout=3)
                print(f"FastAPI health check after failure: HTTP {health.status_code}", flush=True)
            except httpx.HTTPError as health_exc:
                print(f"FastAPI health check failed: {type(health_exc).__name__}", flush=True)
            raise BackendError("FastAPI could not be reached. Try again.") from exc
        
        if not isinstance(body, dict):
            raise BackendError("FastAPI returned an unexpected response.")
        if result.is_error:
            detail = body.get("detail")
            raise BackendError(detail if isinstance(detail, str) else "The API rejected the data.")
        return body

    def validate_driver_access(self):
        result = self.call("GET", "/session")
        self.driver_name = result["driver_name"]
        self.vehicles = tuple(result["vehicles"])
        return result

    def get_vehicle_list(self):
        return self.vehicles

    def get_driver_name(self, _email):
        return self.driver_name

    def entries(self, kind, before=None, refresh=False):
        params = {"refresh": refresh}
        if before is not None:
            params["before"] = before
        return self.call("GET", f"/logs/{kind}", params=params)

    def odometer(self, kind, vehicle, exclude=None):
        if not vehicle:
            return ""
        params = {"vehicle": vehicle}
        if exclude is not None:
            params["exclude"] = exclude
        return self.call("GET", f"/odometer/{kind}", params=params)["value"]

    def submit(self, kind, entry, request_id, action="insert"):
        try:
            return self.call(
                "POST", f"/logs/{kind}",
                json={"action": action, "entry": entry, "request_id": str(request_id)},
            )
        except BackendError as exc:
            return {"success": False, "error": str(exc)}
