"""FastAPI gateway to the existing fleet spreadsheets."""

import base64
import binascii
import hashlib
import hmac
import json
import logging
import jwt
import math
import os
import re
import secrets
import time
from bisect import bisect_left
from collections import defaultdict
from contextlib import asynccontextmanager
from dataclasses import dataclass
from threading import RLock
from typing import Annotated, Literal
from urllib.parse import quote, urlencode
from uuid import UUID, uuid4

import google.auth
import requests
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from google.auth.transport.requests import AuthorizedSession, Request as GoogleAuthRequest
from google.oauth2 import id_token as google_id_token
from google.oauth2 import service_account
from pydantic import BaseModel, ConfigDict

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
for _p in (_HERE, _HERE.parent):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from data_log.log_calculations import compute_distance, compute_mileage, compute_total_cost
from data_log.sheet_values import normalise_row

LOG_FIELDS = {
    "trip_log": "driver start_location end_location start_km end_km distance_km trip_status purpose remarks starting_time reaching_time",
    "fuel_log": "odometer_km fuel_type fuel_qty rate_per_ltr total_cost fuel_station mileage_km_per_l bill_no location time remarks",
    "maintenance_log": "odometer_km maintenance_type vendor cost next_service_date status remarks bill_no",
    "incident_log": "driver location incident_type damage_loss police_case insurance_claim status",
    "service_log": "driver_name last_odometer_km odometer_km service_type failure_remarks",
}
TABS = {
    "trip_log": "Trip_Log", "fuel_log": "Fuel_Log", "maintenance_log": "Maintenance_Log",
    "incident_log": "Incident_Log", "service_log": "Self_Service_Log",
    "driver_master": "Driver_Master", "vehicle_master": "Vehicle_Master",
}
ALIASES = {
    "rowid": "row_id", "usermail": "user_mail", "useremail": "user_mail",
    "emailaddress": "email", "emailid": "email", "drivermail": "email",
    "vehicleno": "vehicle_no", "vehicle": "vehicle_no",
    "vehiclenumber": "vehicle_no", "registrationno": "vehicle_no",
    "registrationnumber": "vehicle_no", "destination": "end_location",
    "fuelqtyl": "fuel_qty", "rateltr": "rate_per_ltr", "mileagekml": "mileage_km_per_l", "vehicleregistrationno": "vehicle_no",
    "vehicleregistrationnumber": "vehicle_no", "kmpl": "mileage_km_per_l",
    "price": "cost", "requestid": "request_id",
}
for fields in LOG_FIELDS.values():
    ALIASES.update({field.replace("_", ""): field for field in fields.split()})
ALIASES.update({"drivername": "driver_name", "driveremail": "email", "remarksimageurl": "remarks_image_url"})

SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
DRIVE = "https://www.googleapis.com/drive/v3/files"
MAX_IMAGE = 4 * 1024 * 1024
PAGE_SIZE = 50


def _clean_env(*names: str) -> str:
    """Read the first non-empty env var, stripping whitespace and accidental quotes."""
    for name in names:
        value = os.getenv(name, "").strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1].strip()
        if value:
            return value
    return ""


def canonical(label):
    compact = re.sub(r"[^a-z0-9]", "", label.casefold())
    return ALIASES.get(compact, re.sub(r"[^a-z0-9]+", "_", label.casefold()).strip("_"))


def column(index):
    name = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name


def email_of(row):
    return str(row.get("user_mail") or row.get("email") or "").strip().casefold()


def status_of(value):
    return " ".join(str(value or "").split()).casefold()


def sheet_date(value):
    if isinstance(value, (int, float)):
        from datetime import datetime, timedelta
        return (datetime(1899, 12, 30) + timedelta(days=value)).strftime("%d/%m/%Y")
    return value


@dataclass
class Snapshot:
    loaded: float
    headers: list
    rows: list
    by_id: dict
    by_owner: dict
    owner_ids: dict
    by_request: dict
    readings: dict
    next_id: int
    vehicles: dict


class SheetsStore:
    def __init__(self, session, mapping, folder="", ttl=30, header_overrides=None):
        self.session = session
        self.mapping = mapping
        self.folder = folder
        self.header_overrides = header_overrides or {}
        self.ttl = ttl
        self.cache = {}
        self.locks = {kind: RLock() for kind in TABS}
        self.transport_lock = RLock()

    def sheet(self, kind):
        spreadsheet, tab = self.mapping[kind]
        return f"{SHEETS}/{quote(spreadsheet, safe='')}", "'" + tab.replace("'", "''") + "'"

    def google(self, method, url, **kwargs):
        with self.transport_lock:
            response = self.session.request(method, url, timeout=(5, 12), **kwargs)
            response.raise_for_status()
            return response.json()

    def snapshot(self, kind, force=False):
        with self.locks[kind]:
            cached = self.cache.get(kind)
            if cached and not force and time.monotonic() - cached.loaded < self.ttl:
                return cached
            root, tab = self.sheet(kind)
            result = self.google(
                "GET", f"{root}/values/{quote(tab, safe='')}",
                params={"valueRenderOption": "UNFORMATTED_VALUE", "dateTimeRenderOption": "FORMATTED_STRING"},
            )
            values = result.get("values", [])
            if not values:
                raise HTTPException(503, f"{kind} needs a header row.")
            overrides = self.header_overrides.get(kind, {})
            header_row = values[0]
            headers = [overrides.get(str(value), canonical(str(value))) for value in header_row]
            if kind in LOG_FIELDS:
                used_width = max(map(len, values))
                headers.extend([""] * (used_width - len(headers)))
            if kind == "service_log" and "driver_name" not in headers:
                headers = ["driver_name" if name == "driver" else name for name in headers]
            if kind in {"trip_log", "incident_log"} and "driver" not in headers:
                headers = ["driver" if name == "driver_name" else name for name in headers]
            rows, by_id, by_request = [], {}, {}
            by_owner, readings = defaultdict(list), defaultdict(list)
            if kind in LOG_FIELDS:
                required = {"row_id", "vehicle_no", "user_mail", "date", *LOG_FIELDS[kind].split()}
                if kind == "maintenance_log":
                    required.remove("bill_no")
                missing = required.difference(headers)
                if missing or len([h for h in headers if h]) != len(set(headers) - {""}):
                    raise HTTPException(503, f"Check {kind} headers. Missing: {', '.join(sorted(missing)) or 'none'}; header names must be unique.")
            for physical_row, cells in enumerate(values[1:], start=2):
                if not any(value != "" for value in cells):
                    continue
                row = normalise_row({key: value for key, value in zip(headers, cells) if key})
                if kind not in LOG_FIELDS:
                    rows.append(row)
                    continue
                row_id = row.get("row_id")
                if type(row_id) is not int or row_id < 1 or row_id in by_id:
                    raise HTTPException(503, f"{kind} row {physical_row} needs a unique positive Row ID.")
                for field in ("date", "next_service_date"):
                    if field in row:
                        row[field] = sheet_date(row[field])
                by_id[row_id] = physical_row, row
                owner = email_of(row)
                request_id = row.get("request_id")
                if request_id:
                    by_request[owner, str(request_id)] = row_id
                by_owner[owner].append(row)
                field = "end_km" if kind == "trip_log" else "odometer_km"
                value = row.get(field)
                if isinstance(value, (int, float)) and math.isfinite(value):
                    vehicle = str(row.get("vehicle_no", "")).strip().casefold()
                    best = readings[vehicle]
                    best.append((value, row_id))
                    best.sort(reverse=True)
                    del best[2:]
            owner_ids = {}
            for owner, entries in by_owner.items():
                entries.sort(key=lambda row: row["row_id"])
                owner_ids[owner] = [row["row_id"] for row in entries]
            if kind == "driver_master":
                for row in rows:
                    by_id.setdefault(email_of(row), row)
            vehicles = {}
            if kind == "vehicle_master":
                for row in rows:
                    vehicle = str(row.get("vehicle_no") or "").strip()
                    if vehicle:
                        vehicles.setdefault(vehicle.casefold(), vehicle)
            snapshot = Snapshot(
                time.monotonic(), headers, rows, by_id, by_owner, owner_ids,
                by_request, readings, max(by_id, default=0) + 1 if kind in LOG_FIELDS else 0, vehicles,
            )
            self.cache[kind] = snapshot
            return snapshot

    def ensure_write_headers(self, kind, snapshot, entry):
        additions = []
        if "request_id" not in snapshot.headers:
            additions.append(("request_id", "Request ID"))
        if kind == "maintenance_log" and entry.get("bill_no") and "bill_no" not in snapshot.headers:
            additions.append(("bill_no", "Bill No."))
        if not additions:
            return
        root, tab = self.sheet(kind)
        start = len(snapshot.headers) + 1
        self.google("POST", f"{root}/values:batchUpdate", json={
            "valueInputOption": "RAW",
            "data": [
                {"range": f"{tab}!{column(index)}1", "values": [[label]]}
                for index, (_, label) in enumerate(additions, start)
            ],
        })
        snapshot.headers.extend(field for field, _ in additions)

    def odometer(self, kind, vehicle, exclude=None):
        kinds = ("trip_log", "fuel_log", "service_log") if kind == "all" else (kind,)
        candidates = []
        for source in kinds:
            with self.locks[source]:
                try:
                    snapshot = self.snapshot(source)
                except requests.RequestException as exc:
                    status = exc.response.status_code if exc.response is not None else None
                    guidance = {
                        400: "Check the exact bottom tab name in FLEET_SHEETS_JSON.",
                        401: "Check the backend Google credentials.",
                        403: "Check Sheets API access and share the file with the service account.",
                        404: "Check the spreadsheet ID and service account sharing.",
                        429: "Google Sheets rate limit reached. Retry shortly.",
                    }.get(status, "Retry when Google Sheets is reachable.")
                    label = TABS[source]
                    code = f" (Google Sheets HTTP {status})" if status else " (Google Sheets connection error)"
                    logging.getLogger(__name__).warning("Odometer lookup could not read %s, Google status %s", source, status)
                    raise HTTPException(502, f"Could not read {label}{code}. {guidance}") from exc
                readings = snapshot.readings.get(vehicle.strip().casefold(), ())
                candidates.extend(
                    value for value, row_id in readings if kind == "all" or row_id != exclude
                )
        return max(candidates, default=0 if kind == "all" else "")

    def photo_url(self, request_id, raw, mime):
        if not self.folder:
            raise HTTPException(503, "Configure a shared Drive folder for maintenance images.")
        if mime not in ("image/jpeg", "image/png", "image/webp", "image/gif", "image/heic", "image/heif"):
            raise HTTPException(422, "Unsupported image format.")
        try:
            image = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(422, "Invalid image data.") from exc
        if not image or len(image) > MAX_IMAGE:
            raise HTTPException(422, "Images must be under 4 MB.")
        folder = self.folder
        query = f"'{folder}' in parents and trashed = false and appProperties has {{ key='fleet_request' and value='{request_id}' }}"
        found = self.google("GET", DRIVE, params={
            "q": query, "fields": "files(id)", "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        }).get("files", [])
        if found:
            file_id = found[0]["id"]
        else:
            boundary = uuid4().hex
            metadata = json.dumps({
                "name": f"maintenance-{request_id}.{mime.split('/')[1]}",
                "parents": [folder], "appProperties": {"fleet_request": request_id},
            }).encode()
            body = (
                f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode()
                + metadata + f"\r\n--{boundary}\r\nContent-Type: {mime}\r\n\r\n".encode()
                + image + f"\r\n--{boundary}--\r\n".encode()
            )
            file_id = self.google(
                "POST", "https://www.googleapis.com/upload/drive/v3/files",
                params={"uploadType": "multipart", "supportsAllDrives": "true", "fields": "id"},
                headers={"Content-Type": f"multipart/related; boundary={boundary}"}, data=body,
            )["id"]
        return f"https://drive.google.com/open?id={file_id}"

    def write(self, kind, email, driver, payload):
        with self.locks[kind]:
            snapshot = self.snapshot(kind)
            key = str(payload.request_id)
            previous = snapshot.by_request.get((email, key))
            if previous is not None:
                return previous
            entry = dict(payload.entry)
            removed = {"maintenance_log": ("next_service_km",), "incident_log": ("description", "remarks")}
            for field in removed.get(kind, ()):
                if entry.get(field) in (None, ""):
                    entry.pop(field, None)
            valid = {"row_id", "date", "vehicle_no", "user_mail", *LOG_FIELDS[kind].split()}
            photo = entry.pop("remarks_image_base64", None)
            mime = entry.pop("remarks_image_mime_type", None)
            entry.pop("remarks_image_name", None)
            if entry.keys() - valid:
                raise HTTPException(422, "Unknown log fields.")
            for value in entry.values():
                if (isinstance(value, float) and not math.isfinite(value)) or (isinstance(value, str) and len(value) > 10000):
                    raise HTTPException(422, "Invalid or oversized field.")
            if not all(isinstance(entry.get(field), str) and entry[field].strip() for field in ("vehicle_no", "date")):
                raise HTTPException(422, "Vehicle and date are required.")
            registered = self.snapshot("vehicle_master").vehicles
            vehicle_key = entry["vehicle_no"].strip().casefold()
            if payload.action == "insert" and vehicle_key not in registered:
                raise HTTPException(422, "Select a vehicle registered in Vehicle_Master.")
            if vehicle_key in registered:
                entry["vehicle_no"] = registered[vehicle_key]
            numeric_fields = {
                "start_km", "end_km", "distance_km", "odometer_km", "last_odometer_km",
                "fuel_qty", "rate_per_ltr", "total_cost", "mileage_km_per_l", "cost",
            }
            for field in entry.keys() & numeric_fields:
                value = entry[field]
                if value not in (None, "") and (type(value) not in (int, float) or value < 0):
                    raise HTTPException(422, f"{field} must be a non-negative number.")
            if photo and (kind != "maintenance_log" or not isinstance(photo, str) or len(photo) > 4 * ((MAX_IMAGE + 2) // 3)):
                raise HTTPException(422, "Invalid or oversized attachment.")
            root, tab = self.sheet(kind)
            old_entry = {}
            if payload.action == "update":
                if kind != "trip_log":
                    raise HTTPException(405, "Only trips support edits.")
                if type(entry.get("row_id")) is not int or entry["row_id"] < 1:
                    raise HTTPException(422, "A valid trip Row ID is required.")
                old = snapshot.by_id.get(entry["row_id"])
                if old is None or email_of(old[1]) != email:
                    raise HTTPException(404, "Trip not found.")
                if status_of(old[1].get("trip_status")) != "trip started":
                    raise HTTPException(409, "Only started trips can be edited.")
                physical_row, old_entry = old
                if str(old_entry.get("vehicle_no", "")).strip().casefold() != vehicle_key:
                    raise HTTPException(422, "A trip's vehicle cannot change.")
                row_id = entry["row_id"]
            else:
                row_id = snapshot.next_id
            if kind == "trip_log":
                start = entry.get("start_km", old_entry.get("start_km"))
                if payload.action == "insert":
                    previous = self.odometer("trip_log", vehicle_key)
                    if previous != "":
                        start = entry["start_km"] = previous
                end = entry.get("end_km", old_entry.get("end_km"))
                distance = compute_distance(start, end)
                if distance != "" and distance < 0:
                    raise HTTPException(422, "End KM cannot be less than Start KM.")
                entry["distance_km"] = distance
            if kind == "fuel_log":
                quantity = entry.get("fuel_qty")
                reading = entry.get("odometer_km")
                previous = self.odometer("fuel_log", vehicle_key)
                if reading not in (None, "") and previous != "" and reading < previous:
                    raise HTTPException(422, f"Odometer KM cannot be less than the last reading ({previous}).")
                entry["total_cost"] = compute_total_cost(quantity, entry.get("rate_per_ltr"))
                entry["mileage_km_per_l"] = compute_mileage(reading, previous, quantity)
            if kind == "service_log" and entry.get("odometer_km") not in (None, ""):
                previous = self.odometer("all", vehicle_key)
                if entry["odometer_km"] < previous:
                    raise HTTPException(422, f"Odometer KM cannot be less than the last reading ({previous}).")
                entry["last_odometer_km"] = previous
            if kind == "maintenance_log" and entry.get("cost") not in (None, ""):
                entry["cost"] = round(entry["cost"], 2)
            entry["user_mail"] = email
            entry["request_id"] = key
            entry["row_id"] = row_id
            for field in ("driver", "driver_name"):
                if field in valid:
                    entry[field] = driver
            if photo:
                target = "remarks_image_url" if "remarks_image_url" in snapshot.headers else "remarks"
                photo_key = hashlib.sha256(f"{email}:{key}".encode()).hexdigest()
                entry[target] = self.photo_url(photo_key, photo, mime)
            try:
                self.ensure_write_headers(kind, snapshot, entry)
                if payload.action == "insert":
                    range_name = quote(f"{tab}!A1:{column(len(snapshot.headers))}", safe="")
                    result = self.google(
                        "POST", f"{root}/values/{range_name}:append",
                        params={"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"},
                        json={"values": [[entry.get(header) if entry.get(header) is not None else ""
                                          for header in snapshot.headers]]},
                    )
                    updated_range = result.get("updates", {}).get("updatedRange", "")
                    match = re.search(r"!\$?[A-Z]+\$?(\d+)(?::.*)?$", updated_range)
                    if match:
                        physical_row = int(match.group(1))
                        snapshot.by_id[row_id] = physical_row, entry
                        snapshot.by_owner.setdefault(email, []).append(entry)
                        snapshot.owner_ids.setdefault(email, []).append(row_id)
                        snapshot.by_request[email, key] = row_id
                        snapshot.next_id += 1
                        value = entry.get("end_km" if kind == "trip_log" else "odometer_km")
                        if type(value) in (int, float):
                            best = snapshot.readings.setdefault(vehicle_key, [])
                            best.append((value, row_id))
                            best.sort(reverse=True)
                            del best[2:]
                        return row_id
                else:
                    updates = [
                        {"range": f"{tab}!{column(index)}{physical_row}", "values": [[entry[header] if entry[header] is not None else ""]]}
                        for index, header in enumerate(snapshot.headers, start=1) if header in entry
                    ]
                    self.google("POST", f"{root}/values:batchUpdate", json={
                        "valueInputOption": "RAW", "data": updates,
                    })
            except requests.RequestException:
                self.cache.pop(kind, None)
                raise
            self.cache.pop(kind, None)
            return row_id


Scalar = str | int | float | bool | None


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["insert", "update"] = "insert"
    request_id: UUID
    entry: dict[str, Scalar]


class LoginPollRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    login_id: str


def _issue_app_token(secret: str, email: str, driver_name: str, google_sub: str,
                     ttl_seconds: int = 2592000) -> str:
    """Create an app-specific signed bearer token (default 30 days)."""
    now = int(time.time())
    payload = {
        "iss": "vehicle-management-api",
        "aud": "vehicle-management-mobile",
        "sub": google_sub,
        "email": email,
        "driver_name": driver_name,
        "iat": now,
        "exp": now + ttl_seconds,
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def _verify_app_token(secret: str, token: str) -> dict:
    """Verify signature, issuer, audience, issue time and expiry."""
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=["HS256"],
            audience="vehicle-management-mobile",
            issuer="vehicle-management-api",
            options={"require": ["exp", "iat", "sub", "email"]},
            leeway=30,
        )
        return claims
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            401,
            "Your session is invalid or has expired. Please sign in again.",
        ) from exc


def _success_page(app_redirect_url: str = "transportlog://auth/callback") -> str:
    return f"""<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Sign-in complete</title>
    <script>
      window.onload = function() {{
        window.location.href = "{app_redirect_url}";
      }};
    </script>
    </head><body style="font-family:Arial,sans-serif;padding:32px;text-align:center">
    <h2>Google sign-in completed</h2>
    <p>Returning to Kamakhya Vehicle Management...</p>
    <p style="margin-top:24px">
      <a href="{app_redirect_url}" style="display:inline-block;padding:12px 24px;background:#F57C00;color:#fff;text-decoration:none;border-radius:8px;font-weight:bold">
        Return to App
      </a>
    </p>
    </body></html>"""


def _failure_page(app_redirect_url: str = "transportlog://auth/callback") -> str:
    return f"""<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Sign-in could not be completed</title></head><body style="font-family:Arial,sans-serif;padding:32px;text-align:center">
    <h2>Sign-in could not be completed</h2><p>Return to the Vehicle Management app and try again.</p>
    <p style="margin-top:24px">
      <a href="{app_redirect_url}" style="display:inline-block;padding:12px 24px;background:#F57C00;color:#fff;text-decoration:none;border-radius:8px;font-weight:bold">
        Return to App
      </a>
    </p>
    </body></html>"""


def make_app(store=None, secret=None):
    # Temporary OAuth handoff state is process-local. Keep --workers 1 on Render.
    pending_logins: dict[str, dict] = {}
    state_to_login: dict[str, str] = {}
    login_lock = RLock()
    login_start_times: dict[str, list[float]] = defaultdict(list)

    @asynccontextmanager
    async def lifespan(app):
        load_dotenv()

        jwt_secret = (secret or _clean_env("FLEET_JWT_SECRET")).strip()
        if len(jwt_secret) < 32:
            raise RuntimeError("FLEET_JWT_SECRET must be at least 32 characters.")
        app.state.jwt_secret = jwt_secret

        app.state.google_client_id = _clean_env("GOOGLE_CLIENT_ID")
        app.state.google_client_secret = _clean_env("GOOGLE_CLIENT_SECRET")
        app.state.google_redirect_url = _clean_env("GOOGLE_REDIRECT_URL", "GOOGLE_REDIRECT_URI")

        if store is not None:
            app.state.store = store
            yield
            return

        config = json.loads(_clean_env("FLEET_SHEETS_JSON") or "{}")
        default_sheet = _clean_env("FLEET_SPREADSHEET_ID")
        mapping = {}
        for kind, tab in TABS.items():
            override = config.get(kind, {})
            spreadsheet = override.get("spreadsheet_id", default_sheet)
            if not spreadsheet:
                raise RuntimeError(f"Set a spreadsheet ID for {kind}.")
            mapping[kind] = (spreadsheet, override.get("tab", tab))

        folder = _clean_env("FLEET_DRIVE_FOLDER_ID")
        if folder and not re.fullmatch(r"[A-Za-z0-9_-]+", folder):
            raise RuntimeError("Invalid FLEET_DRIVE_FOLDER_ID.")

        scopes = ["https://www.googleapis.com/auth/spreadsheets"]
        if folder:
            scopes.append("https://www.googleapis.com/auth/drive")

        sa_json = _clean_env("GOOGLE_SERVICE_ACCOUNT_JSON")
        if not sa_json:
            cred_env = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
            if cred_env.startswith("{"):
                sa_json = cred_env

        if sa_json:
            credentials = service_account.Credentials.from_service_account_info(
                json.loads(sa_json), scopes=scopes
            )
        else:
            credentials, _ = google.auth.default(scopes=scopes)

        with AuthorizedSession(credentials) as session:
            overrides = {kind: config.get(kind, {}).get("headers", {}) for kind in TABS}
            app.state.store = SheetsStore(session, mapping, folder, header_overrides=overrides)
            yield

    app = FastAPI(title="Fleet Data Log", lifespan=lifespan)

    @app.exception_handler(requests.RequestException)
    async def google_error(_request, exc):
        from fastapi.responses import JSONResponse
        logging.getLogger(__name__).warning("Google API failure (%s)", type(exc).__name__)
        return JSONResponse(
            status_code=502,
            content={"detail": "Google Sheets or Drive is unavailable. Retry from the same form."},
        )

    def _cleanup_login_flows(now: float) -> None:
        expired = [
            login_id for login_id, item in pending_logins.items()
            if now - item["created_at"] > 600
        ]
        for login_id in expired:
            item = pending_logins.pop(login_id, None)
            if item:
                state_to_login.pop(item["state"], None)

    @app.post("/auth/google/start")
    def google_login_start(request: Request):
        """Create a short-lived login handoff and return the Google authorization URL."""
        client_id = request.app.state.google_client_id
        redirect_uri = request.app.state.google_redirect_url
        missing = []
        if not client_id:
            missing.append("GOOGLE_CLIENT_ID")
        if not request.app.state.google_client_secret:
            missing.append("GOOGLE_CLIENT_SECRET")
        if not redirect_uri:
            missing.append("GOOGLE_REDIRECT_URL")
        if missing:
            raise HTTPException(
                503,
                f"Google server-side OAuth is not configured. Missing on Render: {', '.join(missing)}.",
            )

        ip = request.client.host if request.client else "unknown"
        now = time.time()
        with login_lock:
            recent = [stamp for stamp in login_start_times[ip] if now - stamp < 60]
            if len(recent) >= 20:
                raise HTTPException(429, "Too many sign-in attempts. Try again in one minute.")
            recent.append(now)
            login_start_times[ip] = recent
            _cleanup_login_flows(now)

            login_id = secrets.token_urlsafe(32)
            state = secrets.token_urlsafe(32)
            pending_logins[login_id] = {
                "state": state,
                "status": "pending",
                "created_at": now,
                "access_token": None,
                "email": None,
                "driver_name": None,
                "detail": None,
            }
            state_to_login[state] = login_id

        query = urlencode({
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "prompt": "select_account",
        })
        return {
            "login_id": login_id,
            "authorization_url": "https://accounts.google.com/o/oauth2/v2/auth?" + query,
            "expires_in": 600,
        }

    @app.get("/auth/google/callback", response_class=HTMLResponse)
    def google_login_callback(
        request: Request,
        state: str = Query(default=""),
        code: str = Query(default=""),
        error: str | None = Query(default=None),
    ):
        """Google redirects here; the Web OAuth client secret never leaves Render."""
        now = time.time()
        with login_lock:
            login_id = state_to_login.pop(state, None)
            login_state = pending_logins.get(login_id) if login_id else None

        if not login_state or now - login_state["created_at"] > 600:
            return HTMLResponse(_failure_page(), status_code=400)

        if error or not code:
            with login_lock:
                login_state["status"] = "denied"
                login_state["detail"] = "Google sign-in was cancelled or denied."
            return HTMLResponse(_failure_page(), status_code=400)

        if not hmac.compare_digest(state, login_state["state"]):
            with login_lock:
                login_state["status"] = "denied"
                login_state["detail"] = "Invalid sign-in state. Please retry."
            return HTMLResponse(_failure_page(), status_code=400)

        try:
            token_response = requests.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": request.app.state.google_client_id,
                    "client_secret": request.app.state.google_client_secret,
                    "redirect_uri": request.app.state.google_redirect_url,
                    "grant_type": "authorization_code",
                },
                timeout=(5, 20),
            )
            token_response.raise_for_status()
            token_data = token_response.json()
            google_id_token_value = token_data.get("id_token")
            if not google_id_token_value:
                raise ValueError("Google did not return an ID token.")

            claims = google_id_token.verify_oauth2_token(
                google_id_token_value,
                GoogleAuthRequest(),
                request.app.state.google_client_id,
            )

            email = str(claims.get("email") or "").strip().casefold()
            email_verified = claims.get("email_verified") is True or str(
                claims.get("email_verified", "")
            ).strip().casefold() == "true"
            google_sub = str(claims.get("sub") or "").strip()

            if not email or not google_sub or not email_verified:
                raise PermissionError("Google did not provide a verified email identity.")

            sheets = request.app.state.store
            driver_row = sheets.snapshot("driver_master", force=True).by_id.get(email)
            if not driver_row:
                raise PermissionError("This Google account is not registered in Driver_Master.")

            driver_name = str(
                driver_row.get("driver_name")
                or driver_row.get("driver")
                or driver_row.get("name")
                or ""
            ).strip()
            if not driver_name or status_of(driver_row.get("status")) not in {"true", "1"}:
                raise PermissionError(
                    "Driver_Master must contain a name and Status=TRUE for this account."
                )

            ttl = int(_clean_env("FLEET_SESSION_TTL_SECONDS") or "2592000")  # 30 days
            ttl = min(max(ttl, 900), 7776000)  # cap at 90 days
            app_token = _issue_app_token(
                request.app.state.jwt_secret,
                email=email,
                driver_name=driver_name,
                google_sub=google_sub,
                ttl_seconds=ttl,
            )

            with login_lock:
                login_state.update({
                    "status": "authenticated",
                    "access_token": app_token,
                    "email": email,
                    "driver_name": driver_name,
                    "detail": None,
                })

            return HTMLResponse(_success_page())

        except PermissionError as exc:
            with login_lock:
                login_state["status"] = "denied"
                login_state["detail"] = str(exc)
            return HTMLResponse(_failure_page(), status_code=403)
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "Google OAuth callback failed (%s)", type(exc).__name__
            )
            with login_lock:
                login_state["status"] = "denied"
                login_state["detail"] = "Google sign-in could not be completed. Please try again."
            return HTMLResponse(_failure_page(), status_code=400)

    @app.post("/auth/google/poll")
    def google_login_poll(payload: LoginPollRequest):
        """The mobile app polls using its high-entropy, short-lived login ID."""
        now = time.time()
        with login_lock:
            _cleanup_login_flows(now)
            item = pending_logins.get(payload.login_id)

            if not item:
                return {"status": "expired"}

            age = now - item["created_at"]
            if age > 600:
                pending_logins.pop(payload.login_id, None)
                state_to_login.pop(item["state"], None)
                return {"status": "expired"}

            if item["status"] == "pending":
                return {"status": "pending"}

            if item["status"] == "denied":
                pending_logins.pop(payload.login_id, None)
                return {"status": "denied", "detail": item["detail"]}

            pending_logins.pop(payload.login_id, None)
            return {
                "status": "authenticated",
                "access_token": item["access_token"],
                "email": item["email"],
                "driver_name": item["driver_name"],
            }

    def driver(
        request: Request,
        authorization: Annotated[str | None, Header()] = None,
    ):
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "Please sign in with Google.")
        token = authorization[7:].strip()
        if not token:
            raise HTTPException(401, "Please sign in with Google.")

        claims = _verify_app_token(request.app.state.jwt_secret, token)
        email = str(claims["email"]).strip().casefold()
        sheets = request.app.state.store

        row = sheets.snapshot("driver_master").by_id.get(email)
        if row:
            name = str(
                row.get("driver_name")
                or row.get("driver")
                or row.get("name")
                or ""
            ).strip()
            if name and status_of(row.get("status")) in {"true", "1"}:
                return sheets, email, name

        raise HTTPException(403, "Driver_Master must contain an active entry for this Google account.")

    @app.get("/")
    def root():
        return {"service": "Fleet Data Log API", "status": "running"}

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/session")
    def session(identity=Depends(driver)):
        sheets, email, name = identity
        vehicles = sheets.snapshot("vehicle_master").vehicles
        return {
            "allowed": True,
            "email": email,
            "driver_name": name,
            "vehicles": list(vehicles.values()),
        }

    @app.get("/logs/{kind}")
    def entries(
        kind: str,
        before: Annotated[int | None, Query(gt=0)] = None,
        refresh: bool = False,
        identity=Depends(driver),
    ):
        if kind not in LOG_FIELDS:
            raise HTTPException(404, "Unknown log.")
        sheets, email, _ = identity
        with sheets.locks[kind]:
            snapshot = sheets.snapshot(kind, force=refresh)
            rows = snapshot.by_owner.get(email, ())
            ids = snapshot.owner_ids.get(email, ())
            end = len(rows) if before is None else bisect_left(ids, before)
            start = max(0, end - PAGE_SIZE)
            page = [
                {k: v for k, v in row.items() if k != "request_id"}
                for row in reversed(rows[start:end])
            ]
            return {"rows": page, "next_before": ids[start] if start else None}

    @app.get("/odometer/{kind}")
    def odometer(
        kind: str,
        vehicle: Annotated[str, Query(min_length=1, max_length=128)],
        exclude: int | None = None,
        identity=Depends(driver),
    ):
        if kind not in {"trip_log", "fuel_log", "all"}:
            raise HTTPException(404, "Unknown odometer lookup.")
        sheets, _, _ = identity
        return {"value": sheets.odometer(kind, vehicle, exclude)}

    @app.post("/logs/{kind}")
    def write(kind: str, payload: Submission, identity=Depends(driver)):
        if kind not in LOG_FIELDS:
            raise HTTPException(404, "Unknown log.")
        sheets, email, name = identity
        return {"success": True, "row_id": sheets.write(kind, email, name, payload)}

    return app


app = make_app()