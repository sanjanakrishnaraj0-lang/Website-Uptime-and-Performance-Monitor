"""SQLite database helpers for the Website Uptime and Performance Monitor."""

from __future__ import annotations

import os
import sqlite3
import logging

logger = logging.getLogger(__name__)
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "uptime.db")


def get_db_path() -> str:
    """Return the configured SQLite database path."""
    return os.environ.get("UPTIME_DB_PATH", DEFAULT_DB_PATH)



@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with foreign keys enabled."""
    db_path = get_db_path()

    # Ensure the database directory exists.
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)

    conn = sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")

    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()



def utc_now_str() -> str:
    """Return current UTC timestamp formatted consistently for SQLite comparisons."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")



def init_db() -> None:
    """Create database tables and indexes if missing."""
    with get_connection() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS sites (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                url TEXT NOT NULL UNIQUE,
                last_state TEXT DEFAULT NULL,
                ssl_expiry_days INTEGER DEFAULT NULL,
                ssl_expiry_date TEXT DEFAULT NULL,
                ssl_error TEXT DEFAULT NULL,
                ssl_checked_at TEXT DEFAULT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS checks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                site_id INTEGER NOT NULL,
                status_code INTEGER DEFAULT NULL,
                response_time_ms REAL DEFAULT NULL,
                is_up INTEGER NOT NULL,
                error_message TEXT DEFAULT NULL,
                checked_at TEXT NOT NULL,
                FOREIGN KEY (site_id)
                    REFERENCES sites (id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS alert_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                site_id INTEGER DEFAULT NULL,
                site_name TEXT NOT NULL,
                url TEXT NOT NULL,
                event_type TEXT NOT NULL,
                channel TEXT NOT NULL,
                message TEXT NOT NULL,
                sent_at TEXT NOT NULL,
                FOREIGN KEY (site_id)
                    REFERENCES sites (id) ON DELETE SET NULL
            );

            CREATE INDEX IF NOT EXISTS idx_checks_site_time
                ON checks (site_id, checked_at DESC);

            CREATE INDEX IF NOT EXISTS idx_alerts_sent_at
                ON alert_logs (sent_at DESC);
        """)

        tables = conn.execute("""
            SELECT name FROM sqlite_master
            WHERE type = 'table'
        """).fetchall()

        table_names = [row["name"] for row in tables]

        if "sites" not in table_names:
            raise RuntimeError("Database initialization failed: sites table missing.")

        logger.info("Database initialized successfully.")



def add_site(name: str, url: str) -> int:
    """Insert a new site to monitor and return its ID."""
    now = utc_now_str()
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO sites (name, url, created_at) VALUES (?, ?, ?)",
            (name.strip(), url.strip(), now),
        )
        return int(cur.lastrowid)


def delete_site(site_id: int) -> bool:
    """Delete a monitored site and its cascading check history."""
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM sites WHERE id = ?", (site_id,))
        return cur.rowcount > 0


def get_all_sites() -> list[dict[str, Any]]:
    """Return all monitored sites ordered by creation."""
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM sites ORDER BY id ASC"
        ).fetchall()
        return [dict(row) for row in rows]


def get_site_by_id(site_id: int) -> dict[str, Any] | None:
    """Return a single site by ID or None if not found."""
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM sites WHERE id = ?", (site_id,)
        ).fetchone()
        return dict(row) if row else None


def save_check(
    site_id: int,
    status_code: int | None,
    response_time_ms: float | None,
    is_up: bool,
    error_message: str | None = None,
    checked_at: str | None = None,
) -> int:
    """Record a single check result for a site."""
    timestamp = checked_at or utc_now_str()
    with get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO checks (
                site_id, status_code, response_time_ms, is_up, error_message, checked_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                site_id,
                status_code,
                response_time_ms,
                1 if is_up else 0,
                error_message,
                timestamp,
            ),
        )
        return int(cur.lastrowid)


def update_site_state(site_id: int, new_state: str) -> None:
    """Persist the latest known UP/DOWN state for state-change alert detection."""
    with get_connection() as conn:
        conn.execute(
            "UPDATE sites SET last_state = ? WHERE id = ?",
            (new_state, site_id),
        )


def update_site_ssl(
    site_id: int,
    expiry_days: int | None,
    expiry_date: str | None,
    ssl_error: str | None = None,
) -> None:
    """Update cached SSL certificate expiry metadata for a site."""
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE sites
            SET ssl_expiry_days = ?,
                ssl_expiry_date = ?,
                ssl_error = ?,
                ssl_checked_at = ?
            WHERE id = ?
            """,
            (expiry_days, expiry_date, ssl_error, utc_now_str(), site_id),
        )


def calculate_uptime_percentage(site_id: int, days: int) -> float | None:
    """Calculate (successful checks / total checks) * 100 over the last N days."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN is_up = 1 THEN 1 ELSE 0 END) AS up_count
            FROM checks
            WHERE site_id = ? AND checked_at >= ?
            """,
            (site_id, cutoff),
        ).fetchone()

    total = row["total"] if row else 0
    if not total:
        return None
    up_count = row["up_count"] or 0
    return round((up_count / total) * 100, 2)


def get_latest_check(site_id: int) -> dict[str, Any] | None:
    """Return the most recent check row for a site."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT * FROM checks
            WHERE site_id = ?
            ORDER BY checked_at DESC, id DESC
            LIMIT 1
            """,
            (site_id,),
        ).fetchone()
        return dict(row) if row else None


def get_site_history(
    site_id: int, days: int = 1, limit: int = 200
) -> list[dict[str, Any]]:
    """Return chronological check history for charts and tables."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, site_id, status_code, response_time_ms, is_up, error_message, checked_at
            FROM (
                SELECT * FROM checks
                WHERE site_id = ? AND checked_at >= ?
                ORDER BY checked_at DESC, id DESC
                LIMIT ?
            )
            ORDER BY checked_at ASC, id ASC
            """,
            (site_id, cutoff, limit),
        ).fetchall()
        return [dict(row) for row in rows]


def get_dashboard_sites() -> list[dict[str, Any]]:
    """Return all sites enriched with latest check and 24h/7d/30d uptime percentages."""
    sites = get_all_sites()
    enriched: list[dict[str, Any]] = []
    for site in sites:
        latest = get_latest_check(site["id"])
        site["latest_check"] = latest
        site["uptime_24h"] = calculate_uptime_percentage(site["id"], 1)
        site["uptime_7d"] = calculate_uptime_percentage(site["id"], 7)
        site["uptime_30d"] = calculate_uptime_percentage(site["id"], 30)
        enriched.append(site)
    return enriched


def save_alert_log(
    site_id: int | None,
    site_name: str,
    url: str,
    event_type: str,
    channel: str,
    message: str,
) -> None:
    """Record an emitted alert event in the database."""
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO alert_logs (site_id, site_name, url, event_type, channel, message, sent_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (site_id, site_name, url, event_type, channel, message, utc_now_str()),
        )


def get_recent_alerts(limit: int = 20) -> list[dict[str, Any]]:
    """Return recent alert events ordered newest-first."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT * FROM alert_logs
            ORDER BY sent_at DESC, id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]
