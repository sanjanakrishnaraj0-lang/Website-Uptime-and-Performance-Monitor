# PulseWatch — Website Uptime & Performance Monitor

A beginner-friendly, full-stack **Website Uptime & Performance Monitor** built with **Python, Flask, SQLite, APScheduler, and Chart.js**.

It periodically checks a list of websites, records HTTP status codes, response times, up/down status, and SSL certificate expiry dates in SQLite, displays live dashboards with interactive latency charts and uptime percentages (`24h`, `7d`, `30d`), and triggers **state-change alerts** (`UP ↔ DOWN`) to prevent alert spam.

## 🚀 Live Demo

**[PulseWatch — Open Live Dashboard](https://website-uptime-and-performance-monitor-8de2.onrender.com/)**

---

## Features

### Core Features
- **Add & Remove Websites**: Manage monitored URLs from the web dashboard (automatic `https://` normalization and duplicate protection).
- **Automated Periodic Checks**: `APScheduler` runs background HTTP health checks every `1` to `N` minutes (`CHECK_INTERVAL_MINUTES`).
- **Live Status & Latency Recording**: Records HTTP status code, response time in milliseconds (`ms`), `is_up` flag (`status_code < 400`), and error notes on failure/timeout.
- **Interactive Dashboard**: Summary KPI cards, color-coded `UP`/`DOWN` status badges, recent check log table, and 30-second auto-refresh.

### Extended Features
- **Uptime Percentages (`24h`, `7d`, `30d`)**: Computed using `(successful checks / total checks) × 100`.
- **Response-Time Charts**: Interactive **Chart.js** graphs per website across `24h`, `7d`, and `30d` windows, highlighting failed checks in red.
- **SSL Certificate Expiry Checker**: Inspects HTTPS TLS certificates via Python's built-in `ssl` + `socket` modules and warns when expiry is under 30 days.
- **State-Change Alerts**: Triggers notifications only on state transitions (`UP → DOWN` and `DOWN → RECOVERED`), logged in the dashboard's Alert Feed and optionally sent via **Email (SMTP)** or **Telegram Bot**.

---

## Architecture

```mermaid
flowchart LR
    U[User Browser] <-->|HTTP / JSON| F[Flask App - app.py]
    S[APScheduler Background Job] -->|Every N min| M[Monitor Engine - monitor.py]
    F -->|Add / Delete / Manual Check| M
    M -->|HTTP GET + TLS Check| W[Target Websites]
    M -->|Save Check & SSL Info| D[(SQLite - uptime.db)]
    F -->|Query History & Uptime %| D
    M -->|On UP <-> DOWN Flip| A[Alert Dispatcher - alerts.py]
    A -->|Log| D
    A -->|Optional| E[Email SMTP / Telegram]
```

---

## Project Structure

```text
Website Uptime and Performance Monitor/
├── app.py              # Flask routes, API endpoints, and APScheduler setup
├── monitor.py          # HTTP health checker, SSL expiry check, state-change logic
├── database.py         # SQLite schema, CRUD helpers, uptime % & history queries
├── alerts.py           # Dashboard alert logging, Email (smtplib), Telegram Bot
├── seed_data.py        # Optional script to populate 30 days of sample demo data
├── requirements.txt    # Python dependencies
├── .env.example        # Sample environment config for Email & Telegram alerts
├── templates/
│   └── index.html      # Dashboard UI (Jinja2 + Chart.js)
└── static/
    ├── css/style.css   # Responsive dark-theme styling
    └── js/dashboard.js # Chart.js rendering, range toggles, and live auto-refresh
```

---

## Quick Start

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

### 2. (Optional) Seed Sample Demo Data
You do **not** need an external dataset—this app collects its own live monitoring data automatically. However, if you want instant `24h / 7d / 30d` charts for a presentation or viva:
```bash
python seed_data.py
```
*(Use `python seed_data.py --reset` to wipe existing records and re-seed.)*

### 3. Run the Application
```bash
python app.py
```
Open **http://127.0.0.1:5000** in your browser.

---

## Enabling Email or Telegram Alerts (Optional)

1. Copy `.env.example` to `.env`:
   ```bash
   copy .env.example .env
   ```
2. Set `ALERT_EMAIL_ENABLED=true` with your SMTP credentials (for Gmail, use an App Password), or set `TELEGRAM_ENABLED=true` with your `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
3. Restart `python app.py`. The header pills on the dashboard will show **Email ON** / **Telegram ON**.

---

## API Endpoints

| Route | Method | Purpose |
|---|---|---|
| `/` | `GET` | Render the monitoring dashboard |
| `/add` | `POST` | Add a website and run its first check |
| `/delete/<id>` | `POST` | Remove a website and its check history |
| `/check/<id>` | `POST` | Run an on-demand check for one website |
| `/check-now` | `POST` | Run an immediate check for all websites |
| `/api/history/<id>?days=1\|7\|30` | `GET` | Return JSON check history and uptime % for Chart.js |
| `/api/summary` | `GET` | Return JSON summary metrics, sites, and alerts |

---

## Viva / Presentation Notes
- **Why timeouts matter**: Without `timeout=10` on `requests.get()`, a hanging server could block the scheduler thread indefinitely.
- **Why state-change alerts**: Alerting only when `last_state` flips (`UP → DOWN` or `DOWN → RECOVERED`) avoids spamming the user every minute during an ongoing outage.
- **Limitations**: Checks run from a single server location (a local network issue looks like a site outage), and SQLite is best suited for single-instance deployments.
- **Future Scope**: Multi-region worker probes, Docker containerization, user authentication, webhook integrations (Slack/Discord), and PostgreSQL support.