"""Short-lived assertions between the trusted Flet host and FastAPI."""
import hashlib
import hmac
import time


def signature(secret: str, email: str, timestamp: str) -> str:
    return hmac.new(
        secret.encode(), f"{timestamp}\n{email}".encode(), hashlib.sha256
    ).hexdigest()


def headers_for(secret: str, email: str) -> dict[str, str]:
    timestamp = str(int(time.time()))
    return {
        "X-Driver-Email": email,
        "X-Signed-At": timestamp,
        "X-Signature": signature(secret, email, timestamp),
    }
