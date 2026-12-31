"""RESOL DeltaSol controllers behind a VBus/LAN adapter."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er

from .client import VBusAuthError, VBusError
from .const import CONF_ALLOW_WRITE
from .coordinator import DeltaSolConfigEntry, DeltaSolCoordinator

# These only exist when the user has allowed writing.
CONTROLS = [Platform.NUMBER, Platform.SELECT]


def _remove_controls(hass: HomeAssistant, entry: DeltaSolConfigEntry) -> None:
    """Forget controls from a time when writing was allowed."""
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.domain in CONTROLS:
            registry.async_remove(entity.entity_id)


async def async_setup_entry(hass: HomeAssistant, entry: DeltaSolConfigEntry) -> bool:
    """Connect to the adapter and create the entities."""
    coordinator = DeltaSolCoordinator(hass, entry)
    try:
        await coordinator.async_start()
    except VBusAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except VBusError as err:
        raise ConfigEntryNotReady(str(err)) from err
    except TimeoutError as err:
        raise ConfigEntryNotReady("The controller sent no measurements") from err
    if entry.options.get(CONF_ALLOW_WRITE, False):
        coordinator.platforms = [Platform.SENSOR, *CONTROLS]
    else:
        coordinator.platforms = [Platform.SENSOR]
        _remove_controls(hass, entry)
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, coordinator.platforms)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: DeltaSolConfigEntry) -> bool:
    """Remove the entities; the connection task ends with the entry."""
    return await hass.config_entries.async_unload_platforms(
        entry, entry.runtime_data.platforms
    )
