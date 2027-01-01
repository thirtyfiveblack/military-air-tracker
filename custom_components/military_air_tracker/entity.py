"""Shared entity base."""

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import Coordinator


class TrackerEntity(CoordinatorEntity[Coordinator]):
    _attr_has_entity_name = True
    # Lists change every poll; keeping them out of the recorder avoids database bloat.
    _unrecorded_attributes = frozenset(
        {"by_country", "by_type", "aircraft", "entries", "failed_queries", "last_update", "mat_role"})

    def __init__(self, coordinator: Coordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_translation_key = key
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.config_entry.entry_id)},
            name="Military Air Tracker", entry_type=DeviceEntryType.SERVICE)
