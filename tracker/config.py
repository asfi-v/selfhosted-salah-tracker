import copy
import json
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

PRAYER_NAMES = ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha")

DEFAULT_SETTINGS = {
    "app_title": "Salah Tracker",
    "mode": "coords",
    "latitude": "21.4225",
    "longitude": "39.8262",
    "city": "Makkah",
    "country": "Saudi Arabia",
    "timezone": "Asia/Riyadh",
    "method": 4,
    "school": 0,
    "time_format": "24h",
    "show_reflections": True,
    "jumuah_time": "13:15",
    "offsets": {
        "Fajr": 0,
        "Dhuhr": 0,
        "Asr": 0,
        "Maghrib": 0,
        "Isha": 0,
    },
    "iqamah_offsets": {
        "Fajr": 30,
        "Dhuhr": 30,
        "Asr": 15,
        "Maghrib": 0,
        "Isha": 30,
    },
}

CALCULATION_METHODS = {
    1: "University of Islamic Sciences, Karachi",
    2: "Islamic Society of North America (ISNA)",
    3: "Muslim World League (MWL)",
    4: "Umm Al-Qura University, Makkah",
    5: "Egyptian General Authority of Survey",
    8: "Gulf Region",
    9: "Kuwait",
    10: "Qatar",
    11: "Majlis Ugama Islam Singapura",
    12: "Union Organization Islamic de France (UOIF)",
    13: "Diyanet (Turkey)",
    15: "Moonsighting Committee Worldwide",
}

COMMON_TIMEZONES = [
    "UTC",
    "Asia/Kolkata",
    "Asia/Riyadh",
    "Asia/Dubai",
    "Asia/Karachi",
    "Asia/Dhaka",
    "Asia/Kuala_Lumpur",
    "Asia/Singapore",
    "Asia/Jakarta",
    "Europe/London",
    "Europe/Paris",
    "Europe/Berlin",
    "Europe/Istanbul",
    "Africa/Cairo",
    "America/New_York",
    "America/Chicago",
    "America/Denver",
    "America/Los_Angeles",
    "America/Toronto",
    "Australia/Sydney",
]


def _default_copy() -> dict:
    return copy.deepcopy(DEFAULT_SETTINGS)


def _valid_hhmm(value: str) -> str:
    text = str(value or "").strip()
    try:
        datetime.strptime(text, "%H:%M")
        return text
    except ValueError:
        return DEFAULT_SETTINGS["jumuah_time"]


def load_settings(settings_path: str) -> dict:
    os.makedirs(os.path.dirname(settings_path), exist_ok=True)
    if not os.path.exists(settings_path):
        defaults = _default_copy()
        save_settings(settings_path, defaults)
        return defaults

    try:
        with open(settings_path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
        if not isinstance(raw, dict):
            return _default_copy()
    except (OSError, json.JSONDecodeError):
        return _default_copy()

    merged = _default_copy()
    for key in DEFAULT_SETTINGS:
        if key in ("offsets", "iqamah_offsets"):
            continue
        if key in raw:
            merged[key] = raw[key]

    offsets = raw.get("offsets") if isinstance(raw.get("offsets"), dict) else {}
    for prayer in PRAYER_NAMES:
        try:
            merged["offsets"][prayer] = int(offsets.get(prayer, 0))
        except (TypeError, ValueError):
            merged["offsets"][prayer] = 0

    iqamah = raw.get("iqamah_offsets") if isinstance(raw.get("iqamah_offsets"), dict) else {}
    for prayer in PRAYER_NAMES:
        default_val = DEFAULT_SETTINGS["iqamah_offsets"][prayer]
        try:
            val = int(iqamah.get(prayer, default_val))
            merged["iqamah_offsets"][prayer] = max(0, min(120, val))
        except (TypeError, ValueError):
            merged["iqamah_offsets"][prayer] = default_val

    merged["jumuah_time"] = _valid_hhmm(merged.get("jumuah_time", DEFAULT_SETTINGS["jumuah_time"]))

    try:
        merged["method"] = int(merged["method"])
    except (TypeError, ValueError):
        merged["method"] = DEFAULT_SETTINGS["method"]
    if merged["method"] not in CALCULATION_METHODS:
        merged["method"] = DEFAULT_SETTINGS["method"]

    try:
        merged["school"] = int(merged["school"])
    except (TypeError, ValueError):
        merged["school"] = DEFAULT_SETTINGS["school"]
    if merged["school"] not in (0, 1):
        merged["school"] = 0

    if merged["mode"] not in ("coords", "city"):
        merged["mode"] = "coords"
    if merged["time_format"] not in ("12h", "24h"):
        merged["time_format"] = "24h"

    merged["show_reflections"] = bool(merged["show_reflections"])
    merged["app_title"] = str(merged["app_title"]).strip()[:48] or DEFAULT_SETTINGS["app_title"]
    return merged


def save_settings(settings_path: str, settings: dict) -> None:
    os.makedirs(os.path.dirname(settings_path), exist_ok=True)
    tmp_path = f"{settings_path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as handle:
        json.dump(settings, handle, indent=2)
    os.replace(tmp_path, settings_path)


def validate_settings_form(form_data) -> tuple[dict | None, str | None]:
    app_title = (form_data.get("app_title") or "Salah Tracker").strip()[:48] or "Salah Tracker"
    mode = (form_data.get("mode") or "coords").strip()
    if mode not in ("coords", "city"):
        return None, "Location mode must be Coordinates or City & Country."

    latitude = (form_data.get("latitude") or "").strip()
    longitude = (form_data.get("longitude") or "").strip()
    city = (form_data.get("city") or "").strip()
    country = (form_data.get("country") or "").strip()

    if mode == "coords":
        try:
            lat_num = float(latitude)
            lon_num = float(longitude)
        except ValueError:
            return None, "Latitude and longitude must be valid decimal numbers."
        if not (-90.0 <= lat_num <= 90.0):
            return None, "Latitude must be between -90 and 90."
        if not (-180.0 <= lon_num <= 180.0):
            return None, "Longitude must be between -180 and 180."
        latitude = f"{lat_num:.6f}".rstrip("0").rstrip(".") or "0"
        longitude = f"{lon_num:.6f}".rstrip("0").rstrip(".") or "0"
    else:
        if not city or not country:
            return None, "Both city and country are required in City & Country mode."

    tz_name = (form_data.get("timezone") or "UTC").strip()
    try:
        ZoneInfo(tz_name)
    except Exception:
        return None, f"Invalid IANA timezone: '{tz_name}' (for example: Asia/Kolkata or Europe/London)."

    try:
        method = int(form_data.get("method", DEFAULT_SETTINGS["method"]))
    except ValueError:
        return None, "Calculation method must be a valid number."
    if method not in CALCULATION_METHODS:
        return None, "Selected calculation method is not supported."

    try:
        school = int(form_data.get("school", 0))
    except ValueError:
        return None, "Juristic school must be Shafi/Standard or Hanafi."
    if school not in (0, 1):
        return None, "Juristic school must be Shafi/Standard or Hanafi."

    time_format = (form_data.get("time_format") or "24h").strip()
    if time_format not in ("12h", "24h"):
        time_format = "24h"

    offsets = {}
    iqamah_offsets = {}
    for prayer in PRAYER_NAMES:
        raw_offset = (form_data.get(f"offset_{prayer}") or "0").strip()
        try:
            val = int(raw_offset)
        except ValueError:
            return None, f"Manual offset for {prayer} must be a whole number of minutes."
        if not (-120 <= val <= 120):
            return None, f"Manual offset for {prayer} must be between -120 and +120 minutes."
        offsets[prayer] = val

        default_iq = DEFAULT_SETTINGS["iqamah_offsets"][prayer]
        raw_iq = form_data.get(f"iqamah_{prayer}")
        if raw_iq is None or str(raw_iq).strip() == "":
            iqamah_offsets[prayer] = default_iq
        else:
            try:
                iq_val = int(str(raw_iq).strip())
            except ValueError:
                return None, f"Iqamah delay for {prayer} must be a whole number of minutes."
            if not (0 <= iq_val <= 120):
                return None, f"Iqamah delay for {prayer} must be between 0 and 120 minutes."
            iqamah_offsets[prayer] = iq_val

    raw_jumuah = (form_data.get("jumuah_time") or DEFAULT_SETTINGS["jumuah_time"]).strip()
    try:
        datetime.strptime(raw_jumuah, "%H:%M")
        jumuah_time = raw_jumuah
    except ValueError:
        return None, "Jumu'ah time must be in HH:MM (24-hour) format, e.g., 13:15."

    cleaned = {
        "app_title": app_title,
        "mode": mode,
        "latitude": latitude,
        "longitude": longitude,
        "city": city,
        "country": country,
        "timezone": tz_name,
        "method": method,
        "school": school,
        "time_format": time_format,
        "show_reflections": form_data.get("show_reflections") in ("on", "true", "1", "yes"),
        "jumuah_time": jumuah_time,
        "offsets": offsets,
        "iqamah_offsets": iqamah_offsets,
    }
    return cleaned, None


def get_local_now(settings: dict) -> datetime:
    tz_name = settings.get("timezone") or "UTC"
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone.utc
    return datetime.now(tz)
