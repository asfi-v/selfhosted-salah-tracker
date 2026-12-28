import hashlib
import json
from datetime import date, datetime, timedelta, timezone
import requests

from . import db
from .config import CALCULATION_METHODS, PRAYER_NAMES

ALADHAN_BASE = "https://api.aladhan.com/v1"


def _clean_hhmm(raw: str) -> str:
    clean = str(raw or "").strip().split(" ")[0]
    try:
        datetime.strptime(clean, "%H:%M")
        return clean
    except ValueError:
        return "--:--"


def apply_minute_offset(hhmm_str: str, offset_minutes: int) -> str:
    clean = str(hhmm_str).strip().split(" ")[0]
    base_dt = datetime.strptime(clean, "%H:%M")
    adjusted = base_dt + timedelta(minutes=int(offset_minutes or 0))
    return adjusted.strftime("%H:%M")


def format_display_time(hhmm_24: str, time_format: str = "24h") -> str:
    if not hhmm_24 or hhmm_24 == "--:--":
        return "--:--"
    if time_format == "12h":
        try:
            dt = datetime.strptime(hhmm_24, "%H:%M")
            return dt.strftime("%I:%M %p").lstrip("0")
        except ValueError:
            return hhmm_24
    return hhmm_24


def _build_cache_key(target_date: date, settings: dict) -> str:
    relevant = {
        "date": target_date.isoformat(),
        "mode": settings["mode"],
        "latitude": settings["latitude"],
        "longitude": settings["longitude"],
        "city": settings["city"].lower(),
        "country": settings["country"].lower(),
        "timezone": settings["timezone"],
        "method": settings["method"],
        "school": settings["school"],
        "offsets": settings["offsets"],
    }
    digest = hashlib.sha256(json.dumps(relevant, sort_keys=True).encode("utf-8")).hexdigest()[:24]
    return f"{target_date.isoformat()}:{digest}"


def _empty_timings() -> dict:
    return {name: "--:--" for name in PRAYER_NAMES}


def _fetch_aladhan_raw(target_date: date, settings: dict) -> dict | None:
    date_param = target_date.strftime("%d-%m-%Y")
    params = {
        "method": settings["method"],
        "school": settings["school"],
        "timezonestring": settings["timezone"],
    }
    if settings["mode"] == "coords" and settings["latitude"] and settings["longitude"]:
        url = f"{ALADHAN_BASE}/timings/{date_param}"
        params["latitude"] = settings["latitude"]
        params["longitude"] = settings["longitude"]
    else:
        url = f"{ALADHAN_BASE}/timingsByCity/{date_param}"
        params["city"] = settings["city"]
        params["country"] = settings["country"]

    try:
        response = requests.get(url, params=params, timeout=8)
        response.raise_for_status()
        return response.json()["data"]
    except Exception:
        return None


def fetch_prayer_timings(
    target_date: date,
    settings: dict,
    *,
    force_refresh: bool = False,
    use_cache: bool = True,
) -> tuple[dict, bool]:
    """Return (timings_24h_dict, is_live_or_cached_ok)."""
    cache_key = _build_cache_key(target_date, settings)
    if use_cache and not force_refresh:
        cached = db.get_cached_timings(cache_key)
        if cached and all(name in cached for name in PRAYER_NAMES):
            return cached, True

    data = _fetch_aladhan_raw(target_date, settings)
    if not data:
        return _empty_timings(), False

    try:
        raw_timings = data["timings"]
        adjusted = {
            name: apply_minute_offset(raw_timings[name], settings["offsets"].get(name, 0))
            for name in PRAYER_NAMES
        }
        if use_cache:
            db.set_cached_timings(cache_key, adjusted, datetime.now(timezone.utc).isoformat())
        return adjusted, True
    except Exception:
        return _empty_timings(), False


def _attach_iqamah(bundle: dict, settings: dict) -> dict:
    iqamah_offsets = settings.get("iqamah_offsets", {})
    iqamah = {}
    for name in PRAYER_NAMES:
        t = bundle["timings"].get(name, "--:--")
        iqamah[name] = apply_minute_offset(t, iqamah_offsets.get(name, 0)) if t != "--:--" else "--:--"
    return {
        **bundle,
        "iqamah": iqamah,
        "jumuah": settings.get("jumuah_time", "13:15"),
        "method_name": CALCULATION_METHODS.get(settings["method"], ""),
    }


def fetch_display_schedule(target_date: date, settings: dict, *, force_refresh: bool = False) -> tuple[dict, bool]:
    """Return rich prayer schedule (timings, iqamah, sunrise, sunset, midnight, hijri)."""
    cache_key = f"display:{_build_cache_key(target_date, settings)}"
    if not force_refresh:
        cached = db.get_cached_timings(cache_key)
        if cached and "timings" in cached and all(name in cached["timings"] for name in PRAYER_NAMES):
            return _attach_iqamah(cached, settings), True

    data = _fetch_aladhan_raw(target_date, settings)
    if not data:
        fallback = {
            "timings": _empty_timings(),
            "sunrise": "--:--",
            "sunset": "--:--",
            "midnight": "--:--",
            "hijri": "",
        }
        return _attach_iqamah(fallback, settings), False

    try:
        raw_timings = data["timings"]
        adjusted = {
            name: apply_minute_offset(raw_timings[name], settings["offsets"].get(name, 0))
            for name in PRAYER_NAMES
        }
        h = data.get("date", {}).get("hijri", {})
        h_month = h.get("month", {}).get("en", "")
        h_day = h.get("day", "")
        h_year = h.get("year", "")
        hijri = f"{h_month} {h_day}, {h_year} AH".strip() if h_month and h_day and h_year else ""

        bundle = {
            "timings": adjusted,
            "sunrise": _clean_hhmm(raw_timings.get("Sunrise", "")),
            "sunset": _clean_hhmm(raw_timings.get("Sunset", "")),
            "midnight": _clean_hhmm(raw_timings.get("Midnight", "")),
            "hijri": hijri,
        }
        db.set_cached_timings(cache_key, bundle, datetime.now(timezone.utc).isoformat())
        return _attach_iqamah(bundle, settings), True
    except Exception:
        fallback = {
            "timings": _empty_timings(),
            "sunrise": "--:--",
            "sunset": "--:--",
            "midnight": "--:--",
            "hijri": "",
        }
        return _attach_iqamah(fallback, settings), False


def find_next_prayer(timings_24h: dict, local_now: datetime) -> dict | None:
    """Determine the upcoming prayer name and time remaining for today."""
    current_minutes = local_now.hour * 60 + local_now.minute
    for name in PRAYER_NAMES:
        raw = timings_24h.get(name, "")
        if not raw or raw == "--:--":
            continue
        try:
            hh, mm = (int(part) for part in raw.split(":"))
        except ValueError:
            continue
        prayer_minutes = hh * 60 + mm
        if prayer_minutes > current_minutes:
            diff = prayer_minutes - current_minutes
            hours, mins = divmod(diff, 60)
            eta = f"{hours}h {mins}m" if hours else f"{mins}m"
            return {"name": name, "time_24h": raw, "eta": eta, "minutes_left": diff}
    return None
