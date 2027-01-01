"""Map markers for flagged squawks and tracked aircraft, only while they are seen."""

from homeassistant.components.geo_location import GeolocationEvent
from homeassistant.core import callback

from .const import DOMAIN, TRACKED_SOURCE, WATCH_KINDS

MAX_MARKERS = 50


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coordinator = entry.runtime_data
    markers: dict[tuple[str, str], AircraftMarker] = {}

    @callback
    def sync() -> None:
        current: dict[tuple[str, str], dict] = {}
        if coordinator.last_update_success:
            data = coordinator.data
            flagged = [(DOMAIN, x) for x in data["alerts"]
                       if x["active"] and x["kind"] not in WATCH_KINDS]
            tracked = [(TRACKED_SOURCE, x) for x in data["tracked"]
                       if x["status"] in ("airborne", "ground")]
            for source, aircraft in flagged + tracked:
                if aircraft["lat"] is not None and aircraft["lon"] is not None:
                    if len(current) < MAX_MARKERS:
                        current.setdefault((source, aircraft["hex"]), aircraft)
        for key in list(markers):
            if key not in current:
                hass.async_create_task(markers.pop(key).async_remove(force_remove=True))
        new = []
        for key, alert in current.items():
            if key in markers:
                markers[key].set_alert(alert)
                markers[key].async_write_ha_state()
            else:
                markers[key] = AircraftMarker(key[0], alert)
                new.append(markers[key])
        if new:
            async_add_entities(new)

    entry.async_on_unload(coordinator.async_add_listener(sync))
    sync()


class AircraftMarker(GeolocationEvent):
    # No unique_id on purpose: nothing is left behind in the entity registry.
    _attr_should_poll = False
    _attr_icon = "mdi:airplane-alert"

    def __init__(self, source: str, alert: dict) -> None:
        self._source = source
        self.set_alert(alert)

    def set_alert(self, alert: dict) -> None:
        self._alert = alert
        who = alert["callsign"] or alert["registration"] or alert["hex"]
        self._attr_name = f"{who} {alert['squawk']}".strip()

    @property
    def source(self) -> str:
        return self._source

    @property
    def latitude(self) -> float:
        return self._alert["lat"]

    @property
    def longitude(self) -> float:
        return self._alert["lon"]

    @property
    def unit_of_measurement(self) -> str | None:
        return self.hass.config.units.length_unit if self.hass else None

    @property
    def distance(self) -> float | None:
        if self.hass is None:
            return None
        # Already converted to the configured length unit.
        value = self.hass.config.distance(self.latitude, self.longitude)
        return None if value is None else round(value, 1)

    @property
    def extra_state_attributes(self) -> dict:
        keys = ("kind", "callsign", "registration", "type", "description", "country",
                "squawk", "altitude", "url")
        return {k: self._alert.get(k) for k in keys}
