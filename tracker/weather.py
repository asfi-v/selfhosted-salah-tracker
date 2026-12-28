import json
import os
import tempfile
import time
from datetime import datetime
import requests

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
CACHE_TTL_SECONDS = 1800  # 30 minutes


def _location_signature(settings: dict) -> str:
    if settings.get("mode") == "coords":
        return f"coords:{settings.get('latitude')}:{settings.get('longitude')}:{settings.get('timezone')}"
    return f"city:{settings.get('city', '').strip().lower()}:{settings.get('country', '').strip().lower()}:{settings.get('timezone')}"


def _read_cache(cache_path: str) -> dict | None:
    if not os.path.exists(cache_path):
        return None
    try:
        with open(cache_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _write_cache(cache_path: str, payload: dict) -> None:
    directory = os.path.dirname(cache_path)
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
        os.replace(tmp_path, cache_path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def _resolve_coordinates(settings: dict) -> tuple[float, float, str] | None:
    if settings.get("mode") == "coords":
        try:
            lat = float(settings["latitude"])
            lon = float(settings["longitude"])
            return lat, lon, f"{lat:.2f}, {lon:.2f}"
        except (KeyError, TypeError, ValueError):
            return None

    city = settings.get("city", "").strip()
    country = settings.get("country", "").strip().lower()
    if not city:
        return None

    try:
        resp = requests.get(
            GEOCODE_URL,
            params={"name": city, "count": 5, "language": "en", "format": "json"},
            timeout=6,
        )
        resp.raise_for_status()
        results = resp.json().get("results") or []
        if not results:
            return None
        chosen = results[0]
        if country:
            for item in results:
                if str(item.get("country", "")).strip().lower() == country:
                    chosen = item
                    break
        label_parts = [chosen.get("name"), chosen.get("country")]
        label = ", ".join(part for part in label_parts if part)
        return float(chosen["latitude"]), float(chosen["longitude"]), label
    except Exception:
        return None


def fetch_weather_forecast(settings: dict, data_dir: str) -> dict:
    cache_path = os.path.join(data_dir, "weather_cache.json")
    sig = _location_signature(settings)
    cached = _read_cache(cache_path)

    if cached and cached.get("sig") == sig:
        if time.time() - float(cached.get("fetched_at", 0)) < CACHE_TTL_SECONDS:
            return cached

    coords = _resolve_coordinates(settings)
    if coords is None:
        if cached and cached.get("sig") == sig:
            return cached
        return {"current": None, "days": [], "source": "Open-Meteo"}

    lat, lon, resolved_label = coords
    try:
        resp = requests.get(
            FORECAST_URL,
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,weather_code",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "forecast_days": 7,
                "timezone": settings.get("timezone") or "UTC",
            },
            timeout=6,
        )
        resp.raise_for_status()
        raw = resp.json()
        daily = raw.get("daily", {})
        days = []
        for d_str, code, tmax, tmin, rain in zip(
            daily.get("time", []),
            daily.get("weather_code", []),
            daily.get("temperature_2m_max", []),
            daily.get("temperature_2m_min", []),
            daily.get("precipitation_probability_max", []),
        ):
            days.append(
                {
                    "date": d_str,
                    "label": datetime.fromisoformat(d_str).strftime("%a"),
                    "weather_code": code,
                    "max": round(tmax) if tmax is not None else None,
                    "min": round(tmin) if tmin is not None else None,
                    "rain": rain,
                }
            )
        cur = raw.get("current", {})
        payload = {
            "sig": sig,
            "fetched_at": time.time(),
            "location": resolved_label,
            "current": {
                "temp": round(cur["temperature_2m"]) if cur.get("temperature_2m") is not None else None,
                "weather_code": cur.get("weather_code", 0),
            },
            "today_min": days[0]["min"] if days else None,
            "today_max": days[0]["max"] if days else None,
            "days": days,
            "source": "Open-Meteo",
        }
        _write_cache(cache_path, payload)
        return payload
    except Exception:
        if cached and cached.get("sig") == sig:
            return cached
        return {"current": None, "days": [], "source": "Open-Meteo"}
