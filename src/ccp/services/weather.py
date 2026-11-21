"""轻量工具：实时天气（Open-Meteo，无需 API Key）。"""
from __future__ import annotations

import logging
import re

import httpx

logger = logging.getLogger(__name__)

WEATHER_CODES = {
    0: "晴", 1: "大部晴朗", 2: "多云", 3: "阴", 45: "雾", 48: "雾凇",
    51: "小毛毛雨", 53: "毛毛雨", 55: "大毛毛雨", 56: "冻毛毛雨", 57: "强冻毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨", 66: "冻雨", 67: "强冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "雪粒",
    80: "阵雨", 81: "强阵雨", 82: "暴雨", 85: "阵雪", 86: "强阵雪",
    95: "雷阵雨", 96: "雷阵雨伴冰雹", 99: "强雷阵雨伴冰雹",
}

WEATHER_WORDS = ("天气", "气温", "温度", "下雨", "降雨", "预报", "冷不冷", "热不热", "穿什么")
ADMIN_RE = re.compile(r"([\u4e00-\u9fa5]{2,6}?(?:区|县|市))")
AFTER_RE = re.compile(r"(?:预报|查|问|看|一下)\s*([\u4e00-\u9fa5]{2,8})")
BEFORE_RE = re.compile(r"([\u4e00-\u9fa5]{2,8})(?:的)?(?:今天|明天|后天|现在)?(?:天气|气温|温度|预报)")


def wants_weather(text: str) -> bool:
    return any(w in (text or "") for w in WEATHER_WORDS)


def guess_city(text: str) -> str:
    text = text or ""
    for rx in (ADMIN_RE, AFTER_RE, BEFORE_RE):
        m = rx.search(text)
        if m:
            city = m.group(1)
            if city and city not in ("今天", "明天", "后天", "现在", "一下", "天气", "气温"):
                return city
    return ""


async def weather_report(city: str) -> str:
    if not city:
        return ""
    candidates = [city]
    stripped = re.sub(r"(区|县|市)$", "", city)
    for c in (stripped, city[:3], city[:2], city[-3:], city[-2:]):
        if c and c not in candidates and c not in ("城区", "市区", "县城", "郊区"):
            candidates.append(c)
    async with httpx.AsyncClient(timeout=10.0) as client:
        loc = None
        for name in candidates:
            geo = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": name, "count": 1, "language": "zh", "format": "json"},
            )
            results = (geo.json() or {}).get("results") or []
            if results:
                loc = results[0]
                break
        if loc is None:
            return ""
        lat, lon = loc["latitude"], loc["longitude"]
        name = loc.get("name") or city
        admin = loc.get("admin1") or ""
        fc = await client.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code",
                "timezone": "Asia/Shanghai",
                "forecast_days": 3,
            },
        )
        f = fc.json() or {}
    cur = f.get("current") or {}
    daily = f.get("daily") or {}
    code = int(cur.get("weather_code") or 0)
    lines = [
        f"{name}{('·' + admin) if admin else ''} 实时：{WEATHER_CODES.get(code, str(code))}，"
        f"{cur.get('temperature_2m')}°C，湿度 {cur.get('relative_humidity_2m')}%，"
        f"风速 {cur.get('wind_speed_10m')} km/h"
    ]
    dates = daily.get("time") or []
    for i, d in enumerate(dates[:3]):
        label = ["今天", "明天", "后天"][i] if i < 3 else d
        c = int((daily.get("weather_code") or [0])[i] or 0)
        lines.append(
            f"{label}（{d}）：{WEATHER_CODES.get(c, str(c))}，"
            f"{(daily.get('temperature_2m_min') or [None])[i]}~{(daily.get('temperature_2m_max') or [None])[i]}°C，"
            f"降水概率 {(daily.get('precipitation_probability_max') or [None])[i]}%"
        )
    return "\n".join(lines)