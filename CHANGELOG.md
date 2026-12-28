# Changelog

All notable changes to **selfhosted-salah-tracker** will be documented in this file.

## [1.0.0] - 2026-12-24

### Added
- Clean-room Flask + SQLite (WAL mode) application designed for single-container self-hosting.
- Multi-user household tracking with quick **Switch User** actions and safe profile deletion moved to `/settings`.
- Historical date navigation (`Prev`, date picker capped at today, `Next`, `Today`) with matching prayer timings for the chosen date.
- Web-based `/settings` page supporting:
  - Latitude/Longitude or City/Country lookup via Aladhan API
  - Custom IANA timezone validation
  - Common calculation methods and Shafi/Hanafi Asr juristic school
  - Per-prayer manual minute offsets (`-120` to `+120`)
  - 12-hour or 24-hour display format and household title customization
  - Optional daily reflection display toggle (provider configured via env: `builtin`, `ollama`, or `openai_compatible`)
- Persistent SQLite-backed prayer timings cache for fast date switching and graceful offline fallback.
- Responsive desktop sidebar and mobile navigation bar with web app manifest (`Add to Home Screen`).
- Built-in analytics page with current streak, best streak, 30-day completion rate, per-prayer breakdown, 7-day bar chart, and 30-day heatmap (no external CDN JS required).
- JSON API (`/api/v1/*`) and `/healthz` endpoint for monitoring and dashboards.
- Auto-generated persistent session secret key stored in `./data/.secret_key`.
- Automated unit test suite and GitHub Actions workflow.
