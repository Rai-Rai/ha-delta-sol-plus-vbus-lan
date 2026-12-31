"""Keeps the connection open and passes values to the entities."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from itertools import chain, repeat
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .client import (
    VBusAuthError,
    VBusClient,
    VBusConnectionError,
    VBusError,
    VBusWriteDisabledError,
    VBusWriteLimitError,
)
from .const import (
    CONF_ALLOW_WRITE,
    CONF_SETTINGS_INTERVAL,
    DEFAULT_SETTINGS_INTERVAL,
    DOMAIN,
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
    RECONNECT_DELAYS,
    TESTED_SYSTEM,
)
from .protocol import Measurements

_LOGGER = logging.getLogger(__name__)

# Read when connecting and then at the interval the user chose.
SETTINGS = (
    PARAM_MAX_STORE_1,
    PARAM_MAX_STORE_2,
    PARAM_PRIORITY,
    PARAM_SWITCH_ON_1,
    PARAM_SWITCH_OFF_1,
    PARAM_TARGET_1,
    PARAM_SWITCH_ON_2,
    PARAM_SWITCH_OFF_2,
    PARAM_MIN_SPEED_1,
    PARAM_TARGET_2,  # last, so that a missing answer delays nothing else
)

type DeltaSolConfigEntry = ConfigEntry[DeltaSolCoordinator]


@dataclass(frozen=True, slots=True)
class DeltaSolData:
    """Everything known about the controller."""

    measurements: Measurements
    settings: dict[int, int] = field(default_factory=dict)


class DeltaSolCoordinator(DataUpdateCoordinator[DeltaSolData]):
    """Receives pushed data; there is no polling of measurements."""

    config_entry: DeltaSolConfigEntry
    platforms: list[Platform]  # those that were set up, for unloading

    def __init__(self, hass: HomeAssistant, entry: DeltaSolConfigEntry) -> None:
        """Create the client."""
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, always_update=False
        )
        self.client = VBusClient(
            entry.data[CONF_HOST],
            entry.data[CONF_PORT],
            entry.data[CONF_PASSWORD],
            self._measurements_received,
            self._settings_received,
            allow_write=entry.options.get(CONF_ALLOW_WRITE, False),
        )
        self._settings: dict[int, int] = {}
        self._first_data = asyncio.Event()

    async def async_start(self) -> None:
        """Connect, start listening and wait for the first measurements."""
        await self.client.connect()
        self.client.request_settings(SETTINGS)
        self.config_entry.async_create_background_task(
            self.hass, self._run(), f"{DOMAIN} connection"
        )
        minutes = self.config_entry.options.get(
            CONF_SETTINGS_INTERVAL, DEFAULT_SETTINGS_INTERVAL
        )
        self.config_entry.async_on_unload(
            async_track_time_interval(
                self.hass, self._refresh_settings, timedelta(minutes=minutes)
            )
        )
        async with asyncio.timeout(20):
            await self._first_data.wait()

    async def async_write(self, parameter: int, value: int) -> None:
        """Change a setting; errors are shown to the user."""
        if self.data.measurements.system != TESTED_SYSTEM:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="untested_system"
            )
        try:
            await self.client.write_setting(parameter, value)
        except ValueError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="value_not_allowed"
            ) from err
        except VBusWriteDisabledError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="writing_disabled"
            ) from err
        except VBusWriteLimitError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="too_many_writes"
            ) from err
        except VBusConnectionError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="connection_lost"
            ) from err
        except VBusError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_failed",
                translation_placeholders={"reason": str(err)},
            ) from err

    async def _run(self) -> None:
        """Listen for as long as the entry is loaded, and reconnect when needed."""
        try:
            while True:
                try:
                    await self.client.run()
                except VBusError as err:
                    self.async_set_update_error(err)
                await self.client.close()
                await self._reconnect()
                self.client.request_settings(SETTINGS)
        except VBusAuthError:
            self.config_entry.async_start_reauth(self.hass)
        finally:
            await self.client.close()

    async def _reconnect(self) -> None:
        """Try until it works, with growing delays. Only a wrong password ends it."""
        for delay in chain(RECONNECT_DELAYS, repeat(RECONNECT_DELAYS[-1])):
            await asyncio.sleep(delay)
            try:
                await self.client.connect()
            except VBusAuthError:
                raise
            except VBusError as err:
                _LOGGER.debug("Reconnect failed: %s", err)
            else:
                return

    @callback
    def _refresh_settings(self, _now: datetime) -> None:
        self.client.request_settings(SETTINGS)

    @callback
    def _measurements_received(self, values: Measurements) -> None:
        self.async_set_updated_data(DeltaSolData(values, self._settings))
        self._first_data.set()

    @callback
    def _settings_received(self, values: dict[int, int]) -> None:
        self._settings = {**self._settings, **values}
        if self.data:
            self.async_set_updated_data(replace(self.data, settings=self._settings))
