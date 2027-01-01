"""Count sensors."""

from homeassistant.components.sensor import SensorEntity, SensorStateClass

from .countries import NAMES
from .entity import TrackerEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([AirborneSensor(entry.runtime_data, "airborne"),
                        UniqueSensor(entry.runtime_data, "unique_today"),
                        TrackedSensor(entry.runtime_data, "tracked")])


def _countries(counter) -> list[dict]:
    return [{"code": k, "name": NAMES.get(k, "Unknown"), "count": v,
             "statistic": f"military_air_tracker:country_{k.lower()}"}
            for k, v in counter.most_common()]


def _types(counter, names) -> list[dict]:
    from .coordinator import _slug

    return [{"code": k, "name": names.get(k, ""), "count": v, "statistic": f"military_air_tracker:type_{_slug(k)}"}
            for k, v in counter.most_common()]


class CountSensor(TrackerEntity, SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "aircraft"
    _attr_icon = "mdi:airplane"


class AirborneSensor(CountSensor):
    @property
    def native_value(self) -> int:
        return self.coordinator.data["airborne"]

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        return {
            "mat_role": "airborne",
            "on_ground": data["on_ground"],
            "by_country": _countries(data["countries"]),
            "by_type": _types(data["types"], self.coordinator.type_names),
            "poll_minutes": self.coordinator.interval_minutes,
            "last_update": data["updated"].isoformat(),
        }


class UniqueSensor(CountSensor):
    @property
    def native_value(self) -> int:
        return self.coordinator.data["unique_today"]

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        return {"mat_role": "unique", "by_country": _countries(data["unique_countries"]),
                "by_type": _types(data["unique_types"], self.coordinator.type_names)}


class TrackedSensor(CountSensor):
    """Number of watched aircraft currently seen, military or not."""

    @property
    def native_value(self) -> int:
        return len({a["hex"] for a in self.coordinator.data["tracked"]
                    if a["status"] in ("airborne", "ground")})

    @property
    def extra_state_attributes(self) -> dict:
        keys = ("pattern", "by", "wildcard", "status", "hex", "callsign", "registration", "type",
                "description", "country", "squawk", "altitude", "speed", "last_seen", "url")
        return {"mat_role": "tracked",
                "entries": [{k: a.get(k) for k in keys} for a in self.coordinator.data["tracked"][:100]]}
