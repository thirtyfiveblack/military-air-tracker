"""Alert binary sensors."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity

from .const import PROVIDERS
from .entity import TrackerEntity

FIELDS = ("kind", "hex", "callsign", "registration", "type", "description", "country", "squawk",
          "military", "lat", "lon", "altitude", "first_seen", "url")
SQUAWK_FOR = {"hijack": "7500", "radio_failure": "7600", "emergency": "7700"}


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coordinator = entry.runtime_data
    keys = [k for k, s in SQUAWK_FOR.items() if s in coordinator.squawks]
    if coordinator.callsigns:
        keys.append("callsign")
    if coordinator.registrations:
        keys.append("registration")
    async_add_entities(AlertSensor(coordinator, key) for key in keys)


class AlertSensor(TrackerEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.SAFETY

    @property
    def _matches(self) -> list[dict]:
        return [a for a in self.coordinator.data["alerts"]
                if a["kind"] == self._key and a["active"]]

    @property
    def is_on(self) -> bool | None:
        if self._matches:
            return True
        squawk = SQUAWK_FOR.get(self._key)
        if squawk:
            path = f"{PROVIDERS[self.coordinator.provider]['squawk']}/{squawk}"
            if path not in self.coordinator.data["checked"]:
                return None  # never successfully checked, so not "safe"
        return False

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "mat_role": "alert",
            "aircraft": [{f: a.get(f) for f in FIELDS} for a in self._matches[:25]],
            "failed_queries": self.coordinator.data["failed"],
        }
