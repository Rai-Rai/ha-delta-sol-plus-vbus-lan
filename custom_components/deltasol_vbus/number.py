"""The maximum temperatures of both stores."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import PARAM_MAX_STORE_1, PARAM_MAX_STORE_2
from .coordinator import DeltaSolConfigEntry
from .entity import DeltaSolEntity
from .protocol import WRITABLE

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class DeltaSolNumberDescription(NumberEntityDescription):
    """Adds the parameter."""

    parameter: int


def _maximum(key: str, parameter: int) -> DeltaSolNumberDescription:
    allowed = WRITABLE[parameter]
    return DeltaSolNumberDescription(
        key=key,
        translation_key=key,
        parameter=parameter,
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=allowed[0] / 10,
        native_max_value=allowed[-1] / 10,
        native_step=1,
        mode=NumberMode.BOX,
    )


NUMBERS = (
    _maximum("max_store_1", PARAM_MAX_STORE_1),
    _maximum("max_store_2", PARAM_MAX_STORE_2),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DeltaSolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create both numbers."""
    async_add_entities(
        DeltaSolNumber(entry.runtime_data, description) for description in NUMBERS
    )


class DeltaSolNumber(DeltaSolEntity, NumberEntity):
    """A temperature that can be changed. It always shows the controller's value."""

    entity_description: DeltaSolNumberDescription

    @property
    def native_value(self) -> float | None:
        """Return the value last read from the controller."""
        raw = self.coordinator.data.settings.get(self.entity_description.parameter)
        return None if raw is None else raw / 10

    async def async_set_native_value(self, value: float) -> None:
        """Write the value and wait for the controller to confirm it."""
        await self.coordinator.async_write(
            self.entity_description.parameter, round(value * 10)
        )
