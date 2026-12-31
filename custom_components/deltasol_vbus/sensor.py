"""Sensors for measurements and settings."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfEnergy,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    PARAM_MAX_STORE_1,
    PARAM_MAX_STORE_2,
    PARAM_MIN_SPEED_1,
    PARAM_PRIORITY,
    PARAM_SWITCH_OFF_1,
    PARAM_SWITCH_OFF_2,
    PARAM_SWITCH_ON_1,
    PARAM_SWITCH_ON_2,
    PARAM_TARGET_1,
    PARAM_TARGET_2,
    PRIORITY_NAMES,
)
from .coordinator import DeltaSolConfigEntry, DeltaSolData
from .entity import DeltaSolEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class DeltaSolSensorDescription(SensorEntityDescription):
    """Adds how to get the value."""

    value: Callable[[DeltaSolData], float | int | str | None]


def _temperature(key: str, *, enabled: bool = True) -> DeltaSolSensorDescription:
    return DeltaSolSensorDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        entity_registry_enabled_default=enabled,
        value=lambda data: getattr(data.measurements, key),
    )


def _measurement(
    key: str,
    *,
    unit: str | None = None,
    device_class: SensorDeviceClass | None = None,
    state_class: SensorStateClass | None = None,
    diagnostic: bool = False,
    enabled: bool = True,
) -> DeltaSolSensorDescription:
    return DeltaSolSensorDescription(
        key=key,
        translation_key=key,
        native_unit_of_measurement=unit,
        device_class=device_class,
        state_class=state_class,
        entity_category=EntityCategory.DIAGNOSTIC if diagnostic else None,
        entity_registry_enabled_default=enabled,
        value=lambda data: getattr(data.measurements, key),
    )


def _setting(
    key: str,
    parameter: int,
    *,
    unit: str,
    scale: int = 10,
    device_class: SensorDeviceClass | None = None,
    enabled: bool = False,
) -> DeltaSolSensorDescription:
    def _value(data: DeltaSolData) -> float | int | None:
        raw = data.settings.get(parameter)
        if raw is None:
            return None
        return raw if scale == 1 else raw / scale

    return DeltaSolSensorDescription(
        key=key,
        translation_key=key,
        native_unit_of_measurement=unit,
        device_class=device_class,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=enabled,
        value=_value,
    )


DIFFERENCE = SensorDeviceClass.TEMPERATURE_DELTA

SENSORS: tuple[DeltaSolSensorDescription, ...] = (
    _temperature("temperature_1"),
    _temperature("temperature_2"),
    _temperature("temperature_3"),
    _temperature("temperature_4", enabled=False),
    _measurement(
        "relay_1_speed", unit=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT
    ),
    _measurement(
        "relay_2_speed", unit=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT
    ),
    _measurement(
        "relay_1_hours",
        unit=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        diagnostic=True,
    ),
    _measurement(
        "relay_2_hours",
        unit=UnitOfTime.HOURS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.TOTAL_INCREASING,
        diagnostic=True,
    ),
    _measurement(
        "heat_quantity",
        unit=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        enabled=False,
    ),
    _measurement("error_mask", diagnostic=True),
    _measurement("system", diagnostic=True),
    _setting(
        "max_store_1",
        PARAM_MAX_STORE_1,
        unit=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        enabled=True,
    ),
    _setting(
        "max_store_2",
        PARAM_MAX_STORE_2,
        unit=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        enabled=True,
    ),
    DeltaSolSensorDescription(
        key="priority",
        translation_key="priority",
        device_class=SensorDeviceClass.ENUM,
        options=list(PRIORITY_NAMES.values()),
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda data: PRIORITY_NAMES.get(data.settings.get(PARAM_PRIORITY)),
    ),
    _setting(
        "switch_on_1",
        PARAM_SWITCH_ON_1,
        unit=UnitOfTemperature.KELVIN,
        device_class=DIFFERENCE,
    ),
    _setting(
        "switch_off_1",
        PARAM_SWITCH_OFF_1,
        unit=UnitOfTemperature.KELVIN,
        device_class=DIFFERENCE,
    ),
    _setting(
        "target_1",
        PARAM_TARGET_1,
        unit=UnitOfTemperature.KELVIN,
        device_class=DIFFERENCE,
    ),
    _setting(
        "switch_on_2",
        PARAM_SWITCH_ON_2,
        unit=UnitOfTemperature.KELVIN,
        device_class=DIFFERENCE,
    ),
    _setting(
        "switch_off_2",
        PARAM_SWITCH_OFF_2,
        unit=UnitOfTemperature.KELVIN,
        device_class=DIFFERENCE,
    ),
    _setting(
        "target_2",
        PARAM_TARGET_2,
        unit=UnitOfTemperature.KELVIN,
        device_class=DIFFERENCE,
    ),
    _setting("min_speed_1", PARAM_MIN_SPEED_1, unit=PERCENTAGE, scale=1),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: DeltaSolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create all sensors."""
    async_add_entities(
        DeltaSolSensor(entry.runtime_data, description) for description in SENSORS
    )


class DeltaSolSensor(DeltaSolEntity, SensorEntity):
    """One value of the controller."""

    entity_description: DeltaSolSensorDescription

    @property
    def native_value(self) -> float | int | str | None:
        """Return the current value."""
        return self.entity_description.value(self.coordinator.data)
