"""Open-Meteo weather connector (no API key, no account)."""

from __future__ import annotations

import logging
from typing import Any

import httpx

log = logging.getLogger(__name__)

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

_WMO = {
    0: "ясно",
    1: "в основном ясно",
    2: "переменная облачность",
    3: "пасмурно",
    45: "туман",
    48: "туман с изморозью",
    51: "небольшая морось",
    53: "морось",
    55: "сильная морось",
    56: "ледяная морось",
    57: "сильная ледяная морось",
    61: "небольшой дождь",
    63: "дождь",
    65: "сильный дождь",
    66: "ледяной дождь",
    67: "сильный ледяной дождь",
    71: "небольшой снег",
    73: "снег",
    75: "сильный снег",
    77: "снежные зёрна",
    80: "небольшие ливни",
    81: "ливни",
    82: "сильные ливни",
    85: "небольшие снегопады",
    86: "сильные снегопады",
    95: "гроза",
    96: "гроза с градом",
    99: "сильная гроза с градом",
}


class WeatherError(RuntimeError):
    pass


def geocode(city: str) -> dict[str, Any]:
    city = city.strip()
    if not city:
        raise WeatherError("Город не указан.")
    try:
        response = httpx.get(
            GEOCODE_URL,
            params={"name": city, "count": 1, "language": "ru", "format": "json"},
            timeout=10.0,
        )
        response.raise_for_status()
        results = response.json().get("results") or []
        if not results:
            raise WeatherError(f"Город «{city}» не найден.")
        item = results[0]
        return {
            "name": str(item.get("name") or city),
            "country": str(item.get("country") or ""),
            "admin": str(item.get("admin1") or ""),
            "lat": float(item["latitude"]),
            "lon": float(item["longitude"]),
        }
    except WeatherError:
        raise
    except Exception as exc:
        raise WeatherError(f"Не удалось найти город: {exc}") from exc


def fetch_weather(
    city: str,
    lat: float | None = None,
    lon: float | None = None,
) -> tuple[dict[str, Any], str]:
    location: dict[str, Any] = {}
    if lat is None or lon is None:
        location = geocode(city)
        lat, lon = location["lat"], location["lon"]
        label = location["name"]
    else:
        label = city.strip() or "Ваш город"
    try:
        response = httpx.get(
            FORECAST_URL,
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                "timezone": "auto",
                "forecast_days": 1,
            },
            timeout=10.0,
        )
        response.raise_for_status()
        data = response.json()
        current = data.get("current") or {}
        daily = data.get("daily") or {}
        temperature = current.get("temperature_2m")
        feels = current.get("apparent_temperature")
        code = int(current.get("weather_code") or 0)
        description = _WMO.get(code, "погода без описания")
        high = (daily.get("temperature_2m_max") or [None])[0]
        low = (daily.get("temperature_2m_min") or [None])[0]
        precip = (daily.get("precipitation_probability_max") or [None])[0]
        parts = [f"{label}: {description}"]
        if temperature is not None:
            parts.append(f"{round(float(temperature))}°C")
        if feels is not None and feels != temperature:
            parts.append(f"ощущается {round(float(feels))}°C")
        if high is not None and low is not None:
            parts.append(f"днём {round(float(high))}°, ночью {round(float(low))}°")
        if precip is not None:
            parts.append(f"осадки {round(float(precip))}%")
        text = ", ".join(parts) + "."
        return {
            "city": label,
            "lat": lat,
            "lon": lon,
            "temperature": temperature,
            "description": description,
        }, text
    except Exception as exc:
        raise WeatherError(f"Не удалось получить погоду: {exc}") from exc
