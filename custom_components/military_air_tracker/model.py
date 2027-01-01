"""Pure parsing, filtering and aggregation (no Home Assistant imports)."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from fnmatch import fnmatchcase
import re

from .const import SQUAWK_KINDS
from .countries import country_for

MAX_AGE_SECONDS = 60
_GROUND_TYPES = {"GND", "TWR", "SERV"}


def split_list(text: str | None) -> list[str]:
    return list(dict.fromkeys(p.upper() for p in re.split(r"[,\s]+", text or "") if p))


def parse(raw: dict) -> dict:
    """Normalise one readsb/ADSBx v2 aircraft record."""
    hex_id = str(raw.get("hex", "")).lower()
    return {
        "hex": hex_id,
        "callsign": str(raw.get("flight") or "").strip().upper(),
        "registration": raw.get("r") or "",
        "type": str(raw.get("t") or "").strip().upper() or "UNKN",
        "description": raw.get("desc") or "",
        "country": country_for(hex_id),
        "squawk": str(raw.get("squawk") or ""),
        "emergency": raw.get("emergency") or "none",
        "military": bool(int(raw.get("dbFlags") or 0) & 1),
        "on_ground": raw.get("alt_baro") == "ground",
        "altitude": raw.get("alt_baro"),
        "speed": raw.get("gs"),
        "lat": raw.get("lat"),
        "lon": raw.get("lon"),
    }


def usable(raw: dict) -> bool:
    """Drop stale records and ground vehicles/towers."""
    if not raw.get("hex"):
        return False
    if (raw.get("seen") or 0) > MAX_AGE_SECONDS:
        return False
    if str(raw.get("t") or "").upper() in _GROUND_TYPES:
        return False
    return not str(raw.get("category") or "").startswith("C")


def airborne_counts(aircraft: list[dict]) -> tuple[Counter, Counter]:
    flying = [a for a in aircraft if not a["on_ground"]]
    return Counter(a["country"] for a in flying), Counter(a["type"] for a in flying)


def matches(a: dict, by: str, pattern: str) -> bool:
    """Match a watch pattern. Registrations ignore hyphens (VH-OJA = VHOJA)."""
    value = a[by].upper()
    if by == "registration":
        value, pattern = value.replace("-", ""), pattern.replace("-", "")
    return bool(value) and fnmatchcase(value, pattern)


def find_alerts(aircraft: list[dict], squawks: list[str], callsigns: list[str],
                registrations: list[str] = ()) -> dict[str, dict]:
    """Return {"hex|kind": alert}. Military membership is kept on each alert."""
    found: dict[str, dict] = {}
    for a in aircraft:
        kinds = []
        if a["squawk"] in squawks:
            kinds.append(SQUAWK_KINDS.get(a["squawk"], f"squawk_{a['squawk']}"))
        for by, patterns in (("callsign", callsigns), ("registration", registrations)):
            if any(matches(a, by, p) for p in patterns):
                kinds.append(by)
        for kind in kinds:
            found[f"{a['hex']}|{kind}"] = {**a, "kind": kind}
    return found


class HourBucket:
    """Running mean/min/max of concurrent counts within one clock hour."""

    def __init__(self, data: dict | None = None) -> None:
        data = data or {}
        self.hour: str | None = data.get("hour")
        self.samples: int = data.get("samples", 0)
        self.values: dict[str, list[int]] = data.get("values", {})  # key: [sum, min, max]

    def add(self, when: datetime, counts: dict[str, int], known: set[str]) -> None:
        hour = when.replace(minute=0, second=0, microsecond=0).isoformat()
        if hour != self.hour:
            self.hour, self.samples, self.values = hour, 0, {}
        for key in known | set(counts):
            value = counts.get(key, 0)
            if key not in self.values:
                # A key first seen mid-hour was zero in the earlier samples.
                self.values[key] = [value, 0 if self.samples else value, value]
            else:
                total, low, high = self.values[key]
                self.values[key] = [total + value, min(low, value), max(high, value)]
        self.samples += 1

    def rows(self) -> dict[str, dict]:
        return {
            key: {"mean": total / self.samples, "min": low, "max": high}
            for key, (total, low, high) in self.values.items()
        }

    def as_dict(self) -> dict:
        return {"hour": self.hour, "samples": self.samples, "values": self.values}
