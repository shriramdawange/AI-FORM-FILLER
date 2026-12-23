"""Minimal iCalendar (ICS) parser for importing calendar events.

Supports the VEVENT subset produced by Google/Apple/Outlook exports:
UID, SUMMARY, DTSTART/DTEND (date, floating, Zulu, or TZID), LOCATION,
DESCRIPTION. No external dependencies; falls back gracefully per-event.
"""
import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import config


def _unfold(text: str) -> list[str]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    for line in lines:
        if line[:1] in (" ", "\t") and out:
            out[-1] += line[1:]
        elif line.strip():
            out.append(line)
    return out


def _parse_dt(value: str, params: dict, tz: ZoneInfo) -> datetime | None:
    value = value.strip().strip('"')
    fmts = ("%Y%m%dT%H%M%S", "%Y%m%dT%H%M")
    try:
        if re.fullmatch(r"\d{8}", value):  # all-day date
            d = datetime.strptime(value, "%Y%m%d").date()
            return datetime.combine(d, time(9, 0), tzinfo=tz)
        is_zulu = value.endswith("Z")
        core = value[:-1] if is_zulu else value
        for fmt in fmts:
            try:
                dt = datetime.strptime(core, fmt)
                break
            except ValueError:
                continue
        else:
            return None
        zone = timezone.utc if is_zulu else _tz_from_params(params, tz)
        return dt.replace(tzinfo=zone).astimezone(tz)
    except Exception:
        return None


def _tz_from_params(params: dict, default: ZoneInfo) -> ZoneInfo:
    raw = params.get("TZID", "").strip('"')
    if raw:
        try:
            return ZoneInfo(raw)
        except Exception:
            return default
    return default


def _unescape(s: str) -> str:
    return (s.replace("\\n", "\n").replace("\\,", ",")
             .replace("\\;", ";").replace("\\\\", "\\").strip())


def parse_ics(text: str, tz_name: str | None = None) -> list[dict]:
    """Returns [{uid,title,starts_at,end_at ISO strings in local tz,location,description}]."""
    try:
        tz = ZoneInfo(tz_name or config.FOUNDER_TZ)
    except Exception:
        tz = ZoneInfo("Asia/Kolkata")
    events: list[dict] = []
    current: dict | None = None
    for line in _unfold(text):
        if line.strip().upper() == "BEGIN:VEVENT":
            current = {}
            continue
        if line.strip().upper() == "END:VEVENT":
            if current and current.get("_dtstart") and current.get("title"):
                end = current.get("_dtend") or (current["_dtstart"] + timedelta(hours=1))
                events.append({
                    "uid": current.get("uid") or f"{current['title']}-{current['_dtstart'].isoformat()}",
                    "title": current["title"],
                    "starts_at": current["_dtstart"].isoformat(),
                    "ends_at": end.isoformat(),
                    "location": current.get("location", ""),
                    "description": current.get("description", ""),
                })
            current = None
            continue
        if current is None or ":" not in line:
            continue
        name_part, value = line.split(":", 1)
        bits = name_part.split(";")
        name = bits[0].upper()
        params = {}
        for b in bits[1:]:
            if "=" in b:
                k, v = b.split("=", 1)
                params[k.upper()] = v
        if name == "UID":
            current["uid"] = value.strip()
        elif name == "SUMMARY":
            current["title"] = _unescape(value)
        elif name == "LOCATION":
            current["location"] = _unescape(value)
        elif name == "DESCRIPTION":
            current["description"] = _unescape(value)
        elif name == "DTSTART":
            current["_dtstart"] = _parse_dt(value, params, tz)
        elif name == "DTEND":
            current["_dtend"] = _parse_dt(value, params, tz)
    return events
