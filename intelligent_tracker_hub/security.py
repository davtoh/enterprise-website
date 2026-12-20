from datetime import datetime, timezone as dt_timezone
import hashlib
import hmac
import json
import math
from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime

DEFAULT_TIMESTAMP_TOLERANCE_SECONDS = 300


def get_timestamp_tolerance_seconds() -> int:
    """Retrieve allowed clock-skew window in seconds for X-Tracker-Timestamp validation."""
    return int(
        getattr(
            settings,
            "INTELLIGENT_TRACKER_TIMESTAMP_TOLERANCE",
            DEFAULT_TIMESTAMP_TOLERANCE_SECONDS,
        )
    )


def get_tracker_secret_key() -> str:
    """Retrieve the configured HMAC secret key for Intelligent Tracker edge nodes."""
    return getattr(
        settings,
        "INTELLIGENT_TRACKER_SECRET_KEY",
        "default-dev-tracker-secret-key-change-in-prod",
    )


def calculate_hmac_signature(payload_bytes: bytes, secret: str = None) -> str:
    """
    Computes an HMAC-SHA256 hexadecimal digest for the given payload bytes.
    """
    if secret is None:
        secret = get_tracker_secret_key()
    key = secret.encode("utf-8")
    return hmac.new(key, payload_bytes, hashlib.sha256).hexdigest()


def verify_hmac_signature(payload_bytes: bytes, signature_header: str, secret: str = None) -> bool:
    """
    Validates the X-Tracker-Signature header against the calculated HMAC-SHA256.
    Supports both raw hexadecimal digest and 'sha256=<hex>' format.
    Uses constant-time comparison to protect against timing attacks.
    """
    if not signature_header:
        return False

    if secret is None:
        secret = get_tracker_secret_key()

    if not secret:
        return False

    received_sig = signature_header.strip()
    if received_sig.lower().startswith("sha256="):
        received_sig = received_sig[7:].strip()

    expected_sig = calculate_hmac_signature(payload_bytes, secret)
    return hmac.compare_digest(expected_sig.lower(), received_sig.lower())


def parse_tracker_timestamp(timestamp_header: str) -> datetime | None:
    """Parse X-Tracker-Timestamp from ISO-8601 UTC/offset string or Unix epoch seconds."""
    raw = (timestamp_header or "").strip()
    if not raw:
        return None
    try:
        epoch = float(raw)
        if not math.isfinite(epoch):
            return None
        return datetime.fromtimestamp(epoch, tz=dt_timezone.utc)
    except (ValueError, OSError, OverflowError):
        pass
    normalized = raw.replace("Z", "+00:00")
    parsed = parse_datetime(normalized)
    if parsed is None:
        return None
    if timezone.is_naive(parsed):
        return timezone.make_aware(parsed, dt_timezone.utc)
    return parsed.astimezone(dt_timezone.utc)


def is_timestamp_within_window(
    timestamp_header: str,
    tolerance_seconds: int | None = None,
    *,
    now: datetime | None = None,
) -> bool:
    """Return True if timestamp parses cleanly and falls within replay tolerance window."""
    parsed = parse_tracker_timestamp(timestamp_header)
    if parsed is None:
        return False
    tolerance = (
        get_timestamp_tolerance_seconds()
        if tolerance_seconds is None
        else tolerance_seconds
    )
    ref_now = now or timezone.now()
    return abs((ref_now - parsed).total_seconds()) <= tolerance


def calculate_timestamped_hmac(
    payload_bytes: bytes,
    timestamp: str,
    secret: str | None = None,
) -> str:
    """Compute HMAC-SHA256 over the canonical '<timestamp>.<body>' signing payload."""
    canonical = f"{timestamp.strip()}.".encode("utf-8") + payload_bytes
    return calculate_hmac_signature(canonical, secret=secret)


def verify_timestamped_hmac(
    payload_bytes: bytes,
    signature_header: str,
    timestamp_header: str = "",
    secret: str | None = None,
    tolerance_seconds: int | None = None,
) -> bool:
    """
    Validate HMAC-SHA256 signature with optional X-Tracker-Timestamp replay protection.
    Omitting timestamp_header preserves backwards compatibility with body-only signatures.
    """
    ts_clean = (timestamp_header or "").strip()
    if not ts_clean:
        return verify_hmac_signature(payload_bytes, signature_header, secret=secret)
    if not is_timestamp_within_window(ts_clean, tolerance_seconds=tolerance_seconds):
        return False
    canonical = f"{ts_clean}.".encode("utf-8") + payload_bytes
    return verify_hmac_signature(
        canonical, signature_header, secret=secret
    ) or verify_hmac_signature(payload_bytes, signature_header, secret=secret)


class WebhookDispatcher:
    """Edge-compatible signing helper producing X-Tracker-Timestamp and X-Tracker-Signature headers."""

    def __init__(self, secret_key: str | None = None, default_headers: dict | None = None):
        self.secret_key = secret_key
        self.default_headers = dict(default_headers or {})

    def build_headers(self, payload_bytes: bytes, timestamp: str | None = None) -> dict[str, str]:
        """Return signed HTTP headers for an outbound webhook payload."""
        ts_val = timestamp or timezone.now().astimezone(dt_timezone.utc).isoformat()
        sig = calculate_timestamped_hmac(payload_bytes, ts_val, secret=self.secret_key)
        headers = {
            "Content-Type": "application/json",
            "X-Tracker-Timestamp": ts_val,
            "X-Tracker-Signature": f"sha256={sig}",
        }
        headers.update(self.default_headers)
        return headers

    def sign_payload(
        self,
        payload: dict | bytes | str,
        timestamp: str | None = None,
    ) -> tuple[bytes, dict[str, str]]:
        """Serialize payload if needed and return (payload_bytes, signed_headers)."""
        if isinstance(payload, bytes):
            payload_bytes = payload
        elif isinstance(payload, str):
            payload_bytes = payload.encode("utf-8")
        else:
            payload_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        return payload_bytes, self.build_headers(payload_bytes, timestamp=timestamp)


def get_client_ip(request) -> str:
    """Extracts client IP address safely considering reverse proxies."""
    x_forwarded_for = request.META.get("HTTP_X_FORWARDED_FOR")
    if x_forwarded_for:
        return x_forwarded_for.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "")
