"""Map markers for flagged aircraft. They exist only while the alert is active."""

from homeassistant.components.geo_location import GeolocationEvent
from homeassistant.core import callback

from .const import DOMAIN

MAX_MARKERS = 50


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coordinator = entry.runtime_data
    markers: dict[str, AircraftMarker] = {}

    @callback
    def sync() -> None:
        if not coordinator.last_update_success:
            current = {}
        else:
            # Squawk alerts first, so a broad callsign pattern cannot crowd them out.
            alerts = sorted(coordinator.data["alerts"], key=lambda a: a["kind"] == "callsign")
            current = {}
            for alert in alerts:
                if alert["active"] and alert["lat"] is not None and alert["lon"] is not None:
                    if len(current) < MAX_MARKERS:
                        current.setdefault(alert["hex"], alert)
        for hex_id in list(markers):
            if hex_id not in current:
                hass.async_create_task(markers.pop(hex_id).async_remove(force_remove=True))
        new = []
        for hex_id, alert in current.items():
            if hex_id in markers:
                markers[hex_id].set_alert(alert)
                markers[hex_id].async_write_ha_state()
            else:
                markers[hex_id] = AircraftMarker(alert)
                new.append(markers[hex_id])
        if new:
            async_add_entities(new)

    entry.async_on_unload(coordinator.async_add_listener(sync))
    sync()


class AircraftMarker(GeolocationEvent):
    # No unique_id on purpose: nothing is left behind in the entity registry.
    _attr_should_poll = False
    _attr_icon = "mdi:airplane-alert"

    def __init__(self, alert: dict) -> None:
        self.set_alert(alert)

    def set_alert(self, alert: dict) -> None:
        self._alert = alert
        who = alert["callsign"] or alert["registration"] or alert["hex"]
        self._attr_name = f"{who} {alert['squawk']}".strip()

    @property
    def source(self) -> str:
        return DOMAIN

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
