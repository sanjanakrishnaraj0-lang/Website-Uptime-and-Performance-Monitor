"""Core website health checking, SSL inspection, and scheduled monitoring."""

from __future__ import annotations

import logging
import socket
import ssl
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import requests

import alerts
import database

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_SECONDS = 10
SSL_TIMEOUT_SECONDS = 5
USER_AGENT = "WebsiteUptimeMonitor/1.0 (+https://github.com/example/uptime-monitor)"


def normalize_url(raw_url: str) -> str:
    """Ensure a user-supplied URL has an http/https scheme."""
    cleaned = raw_url.strip()
    if not cleaned:
        return ""
    if not cleaned.startswith(("http://", "https://")):
        cleaned = f"https://{cleaned}"
    return cleaned


def is_valid_url(url: str) -> bool:
    """Validate that a URL uses http/https and includes a hostname."""
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def check_site(url: str, timeout: int = REQUEST_TIMEOUT_SECONDS) -> tuple[int | None, float | None, bool, str | None]:
    """
    Send an HTTP GET request to the target URL and measure latency.

    Returns:
        (status_code, response_time_ms, is_up, error_message)
    """
    start = time.perf_counter()
    try:
        response = requests.get(
            url,
            timeout=timeout,
            allow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        )
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        is_up = response.status_code < 400
        error_msg = None if is_up else f"HTTP {response.status_code} {response.reason}".strip()
        return response.status_code, elapsed_ms, is_up, error_msg
    except requests.Timeout:
        return None, None, False, f"Request timed out after {timeout}s"
    except requests.ConnectionError as exc:
        return None, None, False, f"Connection failed: {exc.__class__.__name__}"
    except requests.RequestException as exc:
        return None, None, False, str(exc)[:200]


def check_ssl_expiry(url: str, timeout: int = SSL_TIMEOUT_SECONDS) -> tuple[int | None, str | None, str | None]:
    """
    Inspect the TLS/SSL certificate expiration for an HTTPS URL.

    Returns:
        (days_remaining, expiry_date_iso, error_message)
    """
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        return None, None, "Not an HTTPS URL"

    hostname = parsed.hostname
    port = parsed.port or 443

    context = ssl.create_default_context()
    try:
        with socket.create_connection((hostname, port), timeout=timeout) as sock:
            with context.wrap_socket(sock, server_hostname=hostname) as tls_sock:
                cert = tls_sock.getpeercert()

        not_after = cert.get("notAfter")
        if not not_after:
            return None, None, "Certificate missing notAfter field"

        # OpenSSL format example: 'May 10 23:59:59 2027 GMT'
        expiry_dt = datetime.strptime(not_after, "%b %d %H:%M:%S %Y %Z").replace(
            tzinfo=timezone.utc
        )
        days_remaining = (expiry_dt - datetime.now(timezone.utc)).days
        return days_remaining, expiry_dt.strftime("%Y-%m-%d"), None
    except Exception as exc:
        return None, None, str(exc)[:180]


def check_and_record_site(site: dict[str, Any]) -> dict[str, Any]:
    """
    Execute an uptime + SSL check for a single site, persist results,
    and fire alerts only when state transitions (UP <-> DOWN).
    """
    site_id = site["id"]
    url = site["url"]
    name = site["name"]
    previous_state = site.get("last_state")

    status_code, response_ms, is_up, error_msg = check_site(url)
    database.save_check(
        site_id=site_id,
        status_code=status_code,
        response_time_ms=response_ms,
        is_up=is_up,
        error_message=error_msg,
    )

    if url.startswith("https://"):
        days_left, expiry_date, ssl_err = check_ssl_expiry(url)
        database.update_site_ssl(site_id, days_left, expiry_date, ssl_err)

    new_state = "up" if is_up else "down"
    database.update_site_state(site_id, new_state)

    # State-change alerting: avoid alert fatigue on repeated failures.
    if previous_state == "up" and new_state == "down":
        alerts.notify_state_change(
            site_id=site_id,
            site_name=name,
            url=url,
            event_type="DOWN",
            reason=error_msg or f"Status {status_code}",
        )
    elif previous_state is None and new_state == "down":
        alerts.notify_state_change(
            site_id=site_id,
            site_name=name,
            url=url,
            event_type="DOWN",
            reason=error_msg or f"Status {status_code}",
        )
    elif previous_state == "down" and new_state == "up":
        alerts.notify_state_change(
            site_id=site_id,
            site_name=name,
            url=url,
            event_type="RECOVERED",
            reason=f"HTTP {status_code} ({response_ms} ms)",
        )

    return {
        "site_id": site_id,
        "name": name,
        "url": url,
        "status_code": status_code,
        "response_time_ms": response_ms,
        "is_up": is_up,
        "error_message": error_msg,
    }


def run_all_checks() -> list[dict[str, Any]]:
    """Run health checks across every monitored site in the database."""
    sites = database.get_all_sites()
    results = []
    for site in sites:
        try:
            results.append(check_and_record_site(site))
        except Exception:
            logger.exception("Unexpected error checking site %s", site.get("url"))
    return results
