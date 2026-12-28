# selfhosted-salah-tracker

A lightweight, single-container, multi-user **daily prayer tracker** built for families, roommates, and homelabs. Track the five daily prayers across any past date, customize calculation rules straight from the web UI, and review 30-day consistency—all stored locally in SQLite inside a single `./data` folder.

> **Community Inspiration:** This project is an independent, clean-room rewrite inspired by [SalahCircle](https://github.com/Mdrafi4632/SalahCircle) by Mdrafi4632. It contains no upstream source files and was built from scratch for simple Docker self-hosting.

## Features

- **Single-container Docker stack** — Flask + Gunicorn + SQLite (WAL mode) in one slim Python 3.12 container with a built-in health check.
- **One persistent volume** — Settings, prayer logs, timing cache, and the auto-generated session key all live in `./data`.
- **Household-friendly multi-user design** — Fast **Switch User** buttons in the sidebar (and mobile dropdown) with no accidental delete buttons on the main tracker; profile removal is tucked safely inside `/settings`.
- **Historical date tracking** — Jump to any past date with `Prev`, `Next`, `Today`, or a calendar date picker to backfill missed logs. Toggling a prayer or switching users keeps you on the date you selected, and future dates are blocked.
- **Full prayer-time settings in the browser (`/settings`)**:
  - Choose **Latitude / Longitude** or **City & Country** lookup (powered by the [Aladhan API](https://aladhan.com/prayer-times-api))
  - Custom **IANA timezone** (validated server-side with `tzdata`)
  - **Calculation method** (Karachi, ISNA, MWL, Umm Al-Qura, Egyptian, Gulf, Kuwait, Qatar, Singapore, UOIF France, Diyanet Turkey, Moonsighting Committee)
  - **Juristic school (Asr)**: Shafi / Standard or Hanafi
  - **Manual per-prayer minute offsets** (`-120` to `+120` min) to match your local masjid
  - **12-hour / 24-hour** clock format & custom **Tracker Title**
- **Built-in analytics (zero external CDN scripts)** — Current streak, best streak, 30-day completion rate, per-prayer horizontal bars, 7-day bar chart, and a 30-day heatmap.
- **Offline-first reflections (optional AI)** — Defaults to curated offline reminders (`builtin`). Optionally point to your local **Ollama** instance or any **OpenAI-compatible** endpoint.
- **Mobile & PWA ready** — Dedicated mobile navigation bar and `manifest.webmanifest` so family members can add it to their phone's Home Screen.
- **Zero telemetry, zero required API keys** — Works right after `docker compose up -d`.
- **JSON API & healthcheck** — `/healthz`, `/api/v1/status`, `/api/v1/users`, `/api/v1/prayers/<id>`, `/api/v1/prayers/<id>/toggle`, `/api/v1/social`, and `/api/v1/analytics/<id>`.

## Quick Start (Docker Compose)

```bash
git clone https://github.com/asfi-v/selfhosted-salah-tracker.git
cd selfhosted-salah-tracker
mkdir -p data
docker compose up -d --build
```

Open **`http://<your-server-ip>:5022`** in your browser:

1. Create your first profile on the welcome screen.
2. Open **Settings** (`/settings`) to set your coordinates (or city/country), timezone, calculation method, Asr school, and optional masjid offsets.
3. Return to **Today** (`/`) and share the URL with your household.

> **Linux permission tip:** The container runs as non-root UID/GID `1000:1000`. If Docker creates `./data` as `root` on first boot, run:
> ```bash
> sudo chown -R 1000:1000 ./data
> docker compose restart
> ```

### Optional `.env` Configuration

Docker Compose works without a `.env` file, but you can copy `.env.example` to `.env` to override defaults:

```bash
cp .env.example .env
```

| Variable | Default | Description |
| :--- | :--- | :--- |
| `APP_PORT` | `5022` | Host port mapped to container port `5022`. |
| `TZ` | `UTC` | Default container timezone (override inside `/settings`). |
| `SECRET_KEY` | *(auto)* | Optional fixed session key; auto-generated in `./data/.secret_key` if empty. |
| `TRUST_PROXY` | `1` | Enables `ProxyFix` headers for reverse proxies / Tailscale Serve. |
| `REFLECTION_MODE` | `builtin` | `builtin`, `ollama`, or `openai_compatible`. |
| `OLLAMA_URL` | `http://host.docker.internal:11434` | Local Ollama endpoint when `REFLECTION_MODE=ollama`. |
| `AI_BASE_URL` | *(empty)* | Base URL (e.g., `https://.../v1`) for `openai_compatible` mode. |
| `AI_API_KEY` | *(empty)* | API key for `openai_compatible` mode. |
| `AI_MODEL` | *(empty)* | Model name for `ollama` or `openai_compatible` mode. |

## Networking: Home Wi-Fi vs. Tailscale / Reverse Proxy

By default, `docker-compose.yml` binds `"${APP_PORT:-5022}:5022"` so the app is reachable from both your local Wi-Fi (`http://<LAN-IP>:5022`) and local reverse proxies.

### Tailscale Serve Example (HTTPS)

```bash
sudo tailscale serve --bg --https=8446 http://127.0.0.1:5022
```

If you want to expose the tracker **only** through a reverse proxy or Tailscale (blocking direct LAN HTTP access), change the `ports:` line in `docker-compose.yml` to:

```yaml
ports:
  - "127.0.0.1:${APP_PORT:-5022}:5022"
```

### Pairing With a Prayer Wallboard (e.g., Salah Screen)

Running a wallboard display like Salah Screen on the same host? Generate a QR code pointing to your tracker's LAN or Tailscale HTTPS URL and add it as a custom slide on the wallboard so family members can scan and check off prayers right from their phone.

## Security Notes

This tracker is intentionally designed for **trusted home networks and private VPNs** (Tailscale, WireGuard, LAN). Profiles do **not** require passwords so switching users on a shared tablet or phone stays fast.

- Do **not** port-forward port `5022` directly to the public internet.
- If exposing beyond your home LAN, place it behind a VPN or an SSO/auth proxy (such as Authentik, Authelia, or Caddy basic auth).
- All database queries use parameterized SQL, prayer toggles use `POST` forms (no prefetch GET toggling), and profile deletion requires an explicit `POST` action inside `/settings`.

## Persistent Data & Backups

Everything worth backing up lives in `./data/`:

- `./data/tracker.db` — Users, prayer logs, and cached prayer timings
- `./data/settings.json` — Location, timezone, calculation method, school, offsets, and display preferences
- `./data/.secret_key` — Session signing key (if `SECRET_KEY` env var is unset)

To back up cleanly, stop briefly or snapshot the folder:

```bash
docker compose stop && tar czf salah-backup.tar.gz data && docker compose start
```

## Local Development & Tests

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
DATA_DIR=./data python run.py
```

Run the test suite (offline, zero external calls):

```bash
python -m unittest discover -s tests -v
```

## API Endpoints

All endpoints return JSON:

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/healthz` | Health probe (`{"status": "ok"}`) |
| `GET` | `/api/v1/status` | App metadata, local date, timezone, and timings |
| `GET` | `/api/v1/users` | List all household profiles |
| `GET` | `/api/v1/prayers/<user_id>?date=YYYY-MM-DD` | Prayer log for a user on a given date |
| `POST` | `/api/v1/prayers/<user_id>/toggle` | Toggle a prayer (`{"prayer_name": "Fajr", "prayer_date": "YYYY-MM-DD"}`) |
| `GET` | `/api/v1/social?date=YYYY-MM-DD` | Household progress summary for a date |
| `GET` | `/api/v1/analytics/<user_id>` | Streaks, 7-day trend, per-prayer rates, and 30-day heatmap |

## License

Released under the [MIT License](LICENSE).

## Acknowledgements

- Prayer timings provided by the [Aladhan Prayer Times API](https://aladhan.com/prayer-times-api).
- Concept inspired by [SalahCircle](https://github.com/Mdrafi4632/SalahCircle) by Mdrafi4632.
