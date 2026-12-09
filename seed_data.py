"""Populate sample sites, 30-day check history, and alerts for live demos."""

from __future__ import annotations

import argparse
import random
from datetime import datetime, timedelta, timezone

import database

SAMPLE_SITES = [
    {
        "name": "Google",
        "url": "https://www.google.com",
        "base_ms": 110.0,
        "jitter_ms": 35.0,
        "fail_rate": 0.005,
        "ssl_days": 78,
    },
    {
        "name": "GitHub",
        "url": "https://github.com",
        "base_ms": 185.0,
        "jitter_ms": 55.0,
        "fail_rate": 0.02,
        "ssl_days": 142,
    },
    {
        "name": "Python.org",
        "url": "https://www.python.org",
        "base_ms": 210.0,
        "jitter_ms": 60.0,
        "fail_rate": 0.0,
        "ssl_days": 22,  # Intentionally < 30 days to showcase SSL expiry warning badge
    },
    {
        "name": "Broken Demo Site",
        "url": "https://thissitedoesnotexist123.invalid",
        "base_ms": 0.0,
        "jitter_ms": 0.0,
        "fail_rate": 1.0,
        "ssl_days": None,
    },
]


def clear_database() -> None:
    """Remove all existing sites, checks, and alert logs."""
    with database.get_connection() as conn:
        conn.execute("DELETE FROM alert_logs")
        conn.execute("DELETE FROM checks")
        conn.execute("DELETE FROM sites")


def seed(reset: bool = False) -> None:
    """Insert sample monitoring data across the past 30 days."""
    database.init_db()
    if reset:
        clear_database()

    rng = random.Random(42)
    now = datetime.now(timezone.utc)
    existing_urls = {s["url"] for s in database.get_all_sites()}

    # Build timestamps: every 6h for days 2-30, every 30m for last 24h
    timestamps: list[datetime] = []
    cursor = now - timedelta(days=30)
    while cursor < now - timedelta(hours=24):
        timestamps.append(cursor)
        cursor += timedelta(hours=6)
    cursor = now - timedelta(hours=24)
    while cursor <= now:
        timestamps.append(cursor)
        cursor += timedelta(minutes=30)

    inserted_sites = 0
    inserted_checks = 0

    for spec in SAMPLE_SITES:
        if spec["url"] in existing_urls:
            continue

        site_id = database.add_site(spec["name"], spec["url"])
        inserted_sites += 1

        if spec["ssl_days"] is not None:
            exp_date = (now + timedelta(days=spec["ssl_days"])).strftime("%Y-%m-%d")
            database.update_site_ssl(site_id, spec["ssl_days"], exp_date, None)
        else:
            database.update_site_ssl(
                site_id, None, None, "ConnectionError: Hostname could not be resolved"
            )

        prev_state: str | None = None
        for idx, ts in enumerate(timestamps):
            ts_str = ts.strftime("%Y-%m-%d %H:%M:%S")
            # Simulate a brief GitHub outage ~6 hours ago so alerts & charts look realistic
            forced_outage = (
                spec["name"] == "GitHub" and idx in (len(timestamps) - 13, len(timestamps) - 12)
            )
            is_down = forced_outage or (rng.random() < spec["fail_rate"])

            if is_down:
                code = 503 if spec["fail_rate"] < 1.0 else None
                err = "HTTP 503 Service Unavailable" if code else "Connection failed: NameResolutionError"
                database.save_check(site_id, code, None, False, err, checked_at=ts_str)
                cur_state = "down"
                if prev_state in (None, "up"):
                    database.save_alert_log(
                        site_id, spec["name"], spec["url"], "DOWN", "dashboard", err
                    )
            else:
                ms = round(max(25.0, rng.gauss(spec["base_ms"], spec["jitter_ms"])), 2)
                database.save_check(site_id, 200, ms, True, None, checked_at=ts_str)
                cur_state = "up"
                if prev_state == "down":
                    database.save_alert_log(
                        site_id,
                        spec["name"],
                        spec["url"],
                        "RECOVERED",
                        "dashboard",
                        f"HTTP 200 ({ms} ms)",
                    )

            prev_state = cur_state
            inserted_checks += 1

        if prev_state:
            database.update_site_state(site_id, prev_state)

    print(
        f"Seed complete: added {inserted_sites} site(s) and {inserted_checks} sample check(s)."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Seed sample uptime check history for dashboard demo."
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Clear existing sites/checks/alerts before seeding.",
    )
    args = parser.parse_args()
    seed(reset=args.reset)
