"""The store that is filled first."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import PARAM_PRIORITY, PRIORITIES, PRIORITY_NAMES, SELECTABLE_PRIORITIES
from .coordinator import DeltaSolConfigEntry
from .entity import DeltaSolEntity

PARALLEL_UPDATES = 1

PRIORITY = SelectEntityDescription(
    key="priority", translation_key="priority", options=list(SELECTABLE_PRIORITIES)
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DeltaSolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the select."""
    async_add_entities([DeltaSolPriority(entry.runtime_data, PRIORITY)])


class DeltaSolPriority(DeltaSolEntity, SelectEntity):
    """The priority. It always shows the controller's value."""

    @property
    def options(self) -> list[str]:
        """Return the choices, and a priority set at the controller while it is active."""
        current = self.current_option
        if current is None or current in SELECTABLE_PRIORITIES:
            return list(SELECTABLE_PRIORITIES)
        return [*SELECTABLE_PRIORITIES, current]

    @property
    def current_option(self) -> str | None:
        """Return the priority, or None for an unexpected value."""
        return PRIORITY_NAMES.get(self.coordinator.data.settings.get(PARAM_PRIORITY))

    async def async_select_option(self, option: str) -> None:
        """Write the priority and wait for the controller to confirm it."""
        if option not in SELECTABLE_PRIORITIES:
            return  # only offered because it is already active
        await self.coordinator.async_write(PARAM_PRIORITY, PRIORITIES[option])
