"""Flask web application and background scheduler for Website Uptime Monitor."""

from __future__ import annotations

import atexit
import logging
import os
import sqlite3
from typing import Any

from apscheduler.schedulers.background import BackgroundScheduler
from flask import Flask, flash, jsonify, redirect, render_template, request, url_for

try:
    from dotenv import load_dotenv

    _ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if os.path.exists(_ENV_PATH):
        load_dotenv(_ENV_PATH)
except ImportError:
    pass

import alerts
import database
import monitor

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

CHECK_INTERVAL_MINUTES = max(1, int(os.environ.get("CHECK_INTERVAL_MINUTES", "1")))

app = Flask(__name__)
app.secret_key = os.environ.get(
    "FLASK_SECRET_KEY",
    "dev-uptime-monitor-secret-key"
)

_scheduler: BackgroundScheduler | None = None


def build_summary_payload() -> dict[str, Any]:
    """Compute top-level dashboard metrics and site rows."""
    sites = database.get_dashboard_sites()
    total_sites = len(sites)
    up_count = sum(
        1 for s in sites if s["latest_check"] and s["latest_check"]["is_up"] == 1
    )
    down_count = sum(
        1 for s in sites if s["latest_check"] and s["latest_check"]["is_up"] == 0
    )
    pending_count = total_sites - up_count - down_count

    latencies = [
        s["latest_check"]["response_time_ms"]
        for s in sites
        if s["latest_check"] and s["latest_check"]["response_time_ms"] is not None
    ]
    avg_response_ms = round(sum(latencies) / len(latencies), 1) if latencies else None

    uptimes_24h = [s["uptime_24h"] for s in sites if s["uptime_24h"] is not None]
    overall_uptime_24h = (
        round(sum(uptimes_24h) / len(uptimes_24h), 2) if uptimes_24h else None
    )

    recent_alerts = database.get_recent_alerts(limit=15)
    return {
        "stats": {
            "total_sites": total_sites,
            "up_count": up_count,
            "down_count": down_count,
            "pending_count": pending_count,
            "avg_response_ms": avg_response_ms,
            "overall_uptime_24h": overall_uptime_24h,
            "check_interval_minutes": CHECK_INTERVAL_MINUTES,
        },
        "sites": sites,
        "alerts": recent_alerts,
        "alert_channels": alerts.get_alert_channel_status(),
    }


def start_scheduler() -> None:
    """Initialize and start APScheduler once for periodic background checks."""
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        return

    scheduler = BackgroundScheduler(daemon=True)
    scheduler.add_job(
        func=monitor.run_all_checks,
        trigger="interval",
        minutes=CHECK_INTERVAL_MINUTES,
        id="periodic_site_checks",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.start()
    _scheduler = scheduler
    atexit.register(lambda: scheduler.shutdown(wait=False) if scheduler.running else None)
    logger.info("Background check scheduler started (every %s min).", CHECK_INTERVAL_MINUTES)

# Initialize database before accepting requests.
database.init_db()

logger.info("Using SQLite database: %s", database.get_db_path())

# Start background monitoring.
start_scheduler()

@app.route("/")
def index():
    """Render the main monitoring dashboard."""
    payload = build_summary_payload()
    return render_template("index.html", **payload)


@app.route("/add", methods=["POST"])
def add_site():
    """Add a new website to monitor and run an initial check."""
    name = (request.form.get("name") or "").strip()
    raw_url = (request.form.get("url") or "").strip()
    url = monitor.normalize_url(raw_url)

    if not name or not monitor.is_valid_url(url):
        flash("Please provide a valid site name and HTTP/HTTPS URL.", "error")
        return redirect(url_for("index"))

    try:
        site_id = database.add_site(name, url)
    except sqlite3.IntegrityError:
        flash(f"'{url}' is already being monitored.", "error")
        return redirect(url_for("index"))

    site = database.get_site_by_id(site_id)
    if site:
        result = monitor.check_and_record_site(site)
        state_label = "UP" if result["is_up"] else "DOWN"
        flash(f"Added '{name}' and ran initial check: {state_label}.", "success")

    return redirect(url_for("index"))


@app.route("/delete/<int:site_id>", methods=["POST"])
def delete_site(site_id: int):
    """Remove a monitored website and its history."""
    site = database.get_site_by_id(site_id)
    if not site:
        flash("Site not found.", "error")
        return redirect(url_for("index"))

    database.delete_site(site_id)
    flash(f"Removed '{site['name']}' from monitoring.", "success")
    return redirect(url_for("index"))


@app.route("/check/<int:site_id>", methods=["POST"])
def check_single_site(site_id: int):
    """Run an on-demand check for a single site."""
    site = database.get_site_by_id(site_id)
    if not site:
        if request.headers.get("Accept") == "application/json":
            return jsonify({"error": "Site not found"}), 404
        flash("Site not found.", "error")
        return redirect(url_for("index"))

    result = monitor.check_and_record_site(site)
    if request.headers.get("Accept") == "application/json":
        return jsonify(result)

    status_text = "UP" if result["is_up"] else "DOWN"
    flash(f"Checked '{site['name']}': {status_text}.", "success")
    return redirect(url_for("index"))


@app.route("/check-now", methods=["POST"])
def check_all_now():
    """Run an immediate check across all monitored sites."""
    results = monitor.run_all_checks()
    if request.headers.get("Accept") == "application/json":
        return jsonify({"checked": len(results), "results": results})

    flash(f"Completed manual check for {len(results)} site(s).", "success")
    return redirect(url_for("index"))


@app.route("/api/history/<int:site_id>")
def api_history(site_id: int):
    """Return JSON check history and uptime stats for Chart.js."""
    site = database.get_site_by_id(site_id)
    if not site:
        return jsonify({"error": "Site not found"}), 404

    days_param = request.args.get("days", "1")
    days = int(days_param) if days_param in ("1", "7", "30") else 1
    limit = 300 if days > 1 else 150

    history = database.get_site_history(site_id, days=days, limit=limit)
    recent_checks = list(reversed(history[-25:]))

    return jsonify(
        {
            "site": site,
            "days": days,
            "uptime": {
                "24h": database.calculate_uptime_percentage(site_id, 1),
                "7d": database.calculate_uptime_percentage(site_id, 7),
                "30d": database.calculate_uptime_percentage(site_id, 30),
            },
            "history": history,
            "recent_checks": recent_checks,
        }
    )


@app.route("/api/summary")
def api_summary():
    """Return full dashboard summary as JSON for auto-refresh."""
    return jsonify(build_summary_payload())


def create_app(start_background_scheduler: bool = True) -> Flask:
    """Application factory helper for WSGI servers and testing."""
    database.init_db()
    if start_background_scheduler:
        start_scheduler()
    return app


if __name__ == "__main__":
    database.init_db()
    debug_mode = os.environ.get("FLASK_DEBUG", "false").lower() in ("1", "true", "yes")
    # Avoid duplicate schedulers when Flask reloader spawns a child process.
    if not debug_mode or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        start_scheduler()
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=debug_mode, load_dotenv=False)
