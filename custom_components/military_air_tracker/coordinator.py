"""Polling, history and alerting."""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import datetime, timedelta
import logging
import math
import re
from urllib.parse import quote

import aiohttp

from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_add_external_statistics
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    ALERT_EXPIRY_SECONDS, CONF_API_KEY, CONF_CALLSIGNS, CONF_DAILY_LIMIT, CONF_DISCORD, CONF_INTERVAL,
    CONF_NOTIFY, CONF_PROVIDER, CONF_REGISTRATIONS, CONF_SQUAWKS, DEFAULT_INTERVAL, DEFAULT_SQUAWKS, DOMAIN,
    EVENT_ALERT, PROVIDERS, WATCH_KINDS,
)
from .countries import NAMES
from .discord import async_send as async_send_discord
from .model import HourBucket, airborne_counts, find_alerts, matches, parse, split_list, usable

_LOGGER = logging.getLogger(__name__)
REQUEST_SPACING = 2.0  # stated limit is about 1/s, but 1.1 s still drew HTTP 429
RETRY_DELAY = 5.0
MAX_RETRY_DELAY = 30.0


class ApiError(Exception):
    """A request failed."""


async def _throttle(hass: HomeAssistant) -> None:
    """Space out all requests, including the setup check and the first poll."""
    state = hass.data.setdefault(f"{DOMAIN}_throttle", {"lock": asyncio.Lock(), "last": 0.0})
    async with state["lock"]:
        wait = state["last"] + REQUEST_SPACING - hass.loop.time()
        if wait > 0:
            await asyncio.sleep(wait)
        state["last"] = hass.loop.time()


async def fetch(hass: HomeAssistant, provider: str, api_key: str, path: str) -> list[dict]:
    """GET one v2 endpoint and return its aircraft list."""
    info = PROVIDERS[provider]
    headers = {"User-Agent": "ha-military-air-tracker", "Accept": "application/json"}
    if provider == "adsbx":
        headers["X-RapidAPI-Key"] = api_key
        headers["X-RapidAPI-Host"] = "adsbexchange-com1.p.rapidapi.com"
    elif provider == "adsblol" and api_key:
        headers["x-api-key"] = api_key
    # RapidAPI paths are conventionally slash-terminated.
    url = f"{info['base']}/{path}" + ("/" if provider == "adsbx" else "")
    try:
        for attempt in (1, 2):
            await _throttle(hass)
            async with async_get_clientsession(hass).get(
                url, headers=headers, timeout=aiohttp.ClientTimeout(total=45)
            ) as response:
                if response.status == 200:
                    body = await response.json(content_type=None)
                    break
                if response.status != 429 or attempt == 2:
                    raise ApiError(f"HTTP {response.status} from {path}")
                try:
                    delay = float(response.headers.get("Retry-After", RETRY_DELAY))
                except ValueError:
                    delay = RETRY_DELAY
            if delay > MAX_RETRY_DELAY:
                raise ApiError(f"HTTP 429 from {path}")
            await asyncio.sleep(delay)
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise ApiError(f"{type(err).__name__} from {path}") from err
    aircraft = body.get("ac", body.get("aircraft")) if isinstance(body, dict) else None
    if aircraft is None and isinstance(body, dict) and body.get("total") == 0:
        return []
    if not isinstance(aircraft, list):
        raise ApiError(f"Unexpected response from {path}")
    return aircraft


class Coordinator(DataUpdateCoordinator[dict]):
    """One poll: military list, then watched squawks and callsigns worldwide."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        # Saved options replace the setup data as a whole, so cleared fields stay cleared.
        cfg = dict(entry.options or entry.data)
        self.provider = cfg[CONF_PROVIDER]
        self.api_key = cfg.get(CONF_API_KEY, "")
        self.squawks = [s for s in split_list(cfg.get(CONF_SQUAWKS, DEFAULT_SQUAWKS))
                        if re.fullmatch(r"[0-7]{4}", s)]
        self.callsigns = split_list(cfg.get(CONF_CALLSIGNS))
        self.registrations = split_list(cfg.get(CONF_REGISTRATIONS))
        self.notify = cfg.get(CONF_NOTIFY, "")
        self.discord = split_list(cfg.get(CONF_DISCORD))
        # Exact callsigns are searched worldwide; wildcards only match aircraft already fetched.
        exact = [c for c in self.callsigns if re.fullmatch(r"[A-Z0-9]+", c)]
        squawk_path = PROVIDERS[self.provider]["squawk"]
        self.paths = ["mil"] + [f"{squawk_path}/{s}" for s in self.squawks] + [
            f"callsign/{quote(c)}" for c in exact] + [
            f"{PROVIDERS[self.provider]['reg']}/{quote(r)}" for r in self.registrations
            if re.fullmatch(r"[A-Z0-9-]+", r)]
        limit = cfg.get(CONF_DAILY_LIMIT, PROVIDERS[self.provider]["daily_limit"])
        minutes = cfg.get(CONF_INTERVAL, DEFAULT_INTERVAL)
        if limit:
            minutes = max(minutes, math.ceil(1440 * len(self.paths) / limit))
        self.interval_minutes = minutes
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN,
                         update_interval=timedelta(minutes=minutes))
        self.store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.bucket = HourBucket()
        self.known: set[str] = set()
        self.day: str | None = None
        self.seen_today: dict[str, list[str]] = {}  # hex: [country, type]
        self.alerts: dict[str, dict] = {}
        self.type_names: dict[str, str] = {}
        self.last_seen: dict[str, dict] = {}  # "by:pattern": last matching aircraft
        self._results: dict[str, list[dict]] = {}  # last good response per watch path
        self._result_times: dict[str, datetime] = {}

    async def async_load(self) -> None:
        data = await self.store.async_load() or {}
        self.bucket = HourBucket(data.get("bucket"))
        self.known = set(data.get("known", []))
        self.day = data.get("day")
        self.seen_today = data.get("seen_today", {})
        self.alerts = data.get("alerts", {})
        self.type_names = data.get("type_names", {})
        self.last_seen = data.get("last_seen", {})

    async def async_save(self) -> None:
        await self.store.async_save({
            "bucket": self.bucket.as_dict(), "known": sorted(self.known), "day": self.day,
            "seen_today": self.seen_today, "alerts": self.alerts,
            "type_names": self.type_names, "last_seen": self.last_seen,
        })

    async def _fetch(self, path: str) -> list[dict]:
        return [a for a in await fetch(self.hass, self.provider, self.api_key, path) if usable(a)]

    async def _async_update_data(self) -> dict:
        try:
            military = [parse(a) | {"military": True} for a in await self._fetch("mil")]
        except ApiError as err:
            raise UpdateFailed(str(err)) from err

        failed = []
        for path in self.paths[1:]:
            try:
                self._results[path] = [parse(a) for a in await self._fetch(path)]
                self._result_times[path] = dt_util.utcnow()
            except ApiError as err:
                # Keep the last good answer so a failed request never clears an alert.
                _LOGGER.warning("%s", err)
                failed.append(path)
                age = dt_util.utcnow() - self._result_times.get(path, dt_util.utcnow())
                if age.total_seconds() > ALERT_EXPIRY_SECONDS:
                    self._results.pop(path, None)  # too old to trust: report unknown

        now = dt_util.utcnow()
        self.type_names |= {a["type"]: a["description"] for a in military if a["description"]}
        self._record(now, military)
        alerts = self._update_alerts(now, military, failed)
        tracked = self._tracked(now, military)
        await self.async_save()

        countries, types = airborne_counts(military)
        return {
            "airborne": sum(countries.values()),
            "on_ground": sum(a["on_ground"] for a in military),
            "countries": countries,
            "types": types,
            "unique_today": len(self.seen_today),
            "unique_countries": Counter(v[0] for v in self.seen_today.values()),
            "unique_types": Counter(v[1] for v in self.seen_today.values()),
            "alerts": alerts,
            "tracked": tracked,
            "failed": failed,
            "checked": {p for p in self.paths[1:] if p in self._results},
            "updated": now,
        }

    def _record(self, now: datetime, military: list[dict]) -> None:
        today = dt_util.now().date().isoformat()
        if today != self.day:
            self.day, self.seen_today = today, {}
        for a in military:
            if not a["on_ground"]:
                self.seen_today[a["hex"]] = [a["country"], a["type"]]

        countries, types = airborne_counts(military)
        counts = {"total": sum(countries.values())}
        counts |= {f"country_{_slug(k)}": v for k, v in countries.items()}
        counts |= {f"type_{_slug(k)}": v for k, v in types.items()}
        self.bucket.add(now, counts, self.known)
        self.known |= set(counts)

        start = datetime.fromisoformat(self.bucket.hour)
        for key, row in self.bucket.rows().items():
            async_add_external_statistics(self.hass, {
                "source": DOMAIN,
                "statistic_id": f"{DOMAIN}:{key}",
                "name": _statistic_name(key),
                "unit_of_measurement": "aircraft",
                "unit_class": None,
                "mean_type": StatisticMeanType.ARITHMETIC,
                "has_sum": False,
            }, [{"start": start, **row}])

    def _merged(self, military: list[dict]) -> list[dict]:
        by_hex = {a["hex"]: a for a in military}
        for results in self._results.values():
            for a in results:
                by_hex.setdefault(a["hex"], a)
        return list(by_hex.values())

    def _tracked(self, now: datetime, military: list[dict]) -> list[dict]:
        """One row per watched aircraft that is seen, else one row per pattern."""
        aircraft = self._merged(military)
        rows, keys = [], set()
        for by, patterns, path in (
            ("callsign", self.callsigns, "callsign"),
            ("registration", self.registrations, PROVIDERS[self.provider]["reg"]),
        ):
            for pattern in patterns:
                key = f"{by}:{pattern}"
                keys.add(key)
                base = {"pattern": pattern, "by": by,
                        "wildcard": any(c in pattern for c in "*?[")}
                found = [a for a in aircraft if matches(a, by, pattern)]
                for a in found[:25]:
                    row = {**base, **a, "status": "ground" if a["on_ground"] else "airborne",
                           "last_seen": now.isoformat(),
                           "url": PROVIDERS[self.provider]["map"] + a["hex"]}
                    rows.append(row)
                    self.last_seen[key] = row
                if found:
                    continue
                query = f"{path}/{quote(pattern)}"
                status = "unknown" if query in self.paths and query not in self._results else "not_seen"
                rows.append({**self.last_seen.get(key, {}), **base, "status": status})
        self.last_seen = {k: v for k, v in self.last_seen.items() if k in keys}
        return rows

    def _update_alerts(self, now: datetime, military: list[dict], failed: list[str]) -> list[dict]:
        current = find_alerts(
            self._merged(military), self.squawks, self.callsigns, self.registrations)
        stamp = now.timestamp()
        for key, alert in current.items():
            previous = self.alerts.get(key)
            alert["first_seen"] = previous["first_seen"] if previous else now.isoformat()
            alert["last_seen"] = stamp
            alert["url"] = PROVIDERS[self.provider]["map"] + alert["hex"]
            self.alerts[key] = alert
            # One notification when an aircraft matches both watch lists.
            duplicate = alert["kind"] in WATCH_KINDS and any(
                k != key and v["hex"] == alert["hex"] and v["kind"] in WATCH_KINDS
                for k, v in self.alerts.items())
            if not previous and not duplicate:
                self._announce(alert)
        expiry = max(ALERT_EXPIRY_SECONDS, self.interval_minutes * 150)
        self.alerts = {k: v for k, v in self.alerts.items()
                       if stamp - v["last_seen"] < expiry}
        return [v | {"active": k in current} for k, v in self.alerts.items()]

    def _announce(self, alert: dict) -> None:
        data = {k: alert[k] for k in (
            "kind", "hex", "callsign", "registration", "type", "country", "squawk",
            "military", "lat", "lon", "altitude", "url")}
        self.hass.bus.async_fire(EVENT_ALERT, data)
        if self.discord:
            self.hass.async_create_task(async_send_discord(
                self.hass, self.discord, alert, NAMES.get(alert["country"], "Unknown")))
        if not self.notify:
            return
        domain, _, service = self.notify.partition(".")
        if not self.hass.services.has_service(domain, service):
            _LOGGER.warning("Notify action %s not found", self.notify)
            return
        who = alert["callsign"] or alert["registration"] or alert["hex"]
        self.hass.async_create_task(self.hass.services.async_call(domain, service, {
            "title": f"Aircraft alert: {alert['kind'].replace('_', ' ')}",
            "message": f"{who} ({alert['type']}, {NAMES.get(alert['country'], 'Unknown')}) "
                       f"squawk {alert['squawk'] or '-'} {alert['url']}",
        }))


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_") or "unkn"


def _statistic_name(key: str) -> str:
    if key == "total":
        return "Military airborne: total"
    group, _, code = key.partition("_")
    label = NAMES.get(code.upper(), code.upper()) if group == "country" else code.upper()
    return f"Military airborne: {label}"
