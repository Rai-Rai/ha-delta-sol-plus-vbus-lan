"""What all entities have in common."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_STORE_1, CONF_STORE_2, DOMAIN
from .coordinator import DeltaSolCoordinator


class DeltaSolEntity(CoordinatorEntity[DeltaSolCoordinator]):
    """One value of the controller."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: DeltaSolCoordinator, description: EntityDescription
    ) -> None:
        """Name the entity after the user's stores."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        self._attr_translation_placeholders = {
            "store_1": entry.data[CONF_STORE_1],
            "store_2": entry.data[CONF_STORE_2],
        }
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            manufacturer="RESOL",
            model="DeltaSol BS Plus V2",
            model_id="0x427B",
            name="DeltaSol",
        )
