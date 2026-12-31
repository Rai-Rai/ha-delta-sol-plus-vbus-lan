"""Setup dialog."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, UnitOfTime
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import voluptuous as vol

from .client import VBusAuthError, VBusError, async_test_connection
from .const import (
    CONF_ALLOW_WRITE,
    CONF_SETTINGS_INTERVAL,
    CONF_STORE_1,
    CONF_STORE_2,
    DEFAULT_PASSWORD,
    DEFAULT_PORT,
    DEFAULT_SETTINGS_INTERVAL,
    DEFAULT_STORE_1,
    DEFAULT_STORE_2,
    DOMAIN,
    MAX_SETTINGS_INTERVAL,
    MIN_SETTINGS_INTERVAL,
)

PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
            int, vol.Range(min=1, max=65535)
        ),
        vol.Required(CONF_PASSWORD, default=DEFAULT_PASSWORD): PASSWORD,
        vol.Required(CONF_STORE_1, default=DEFAULT_STORE_1): str,
        vol.Required(CONF_STORE_2, default=DEFAULT_STORE_2): str,
    }
)

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(
            CONF_SETTINGS_INTERVAL, default=DEFAULT_SETTINGS_INTERVAL
        ): vol.All(
            NumberSelector(
                NumberSelectorConfig(
                    min=MIN_SETTINGS_INTERVAL,
                    max=MAX_SETTINGS_INTERVAL,
                    step=1,
                    unit_of_measurement=UnitOfTime.MINUTES,
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Coerce(int),
        ),
        vol.Required(CONF_ALLOW_WRITE, default=False): BooleanSelector(),
    }
)
CONFIRM = "confirm"


async def _check(data: Mapping[str, Any]) -> dict[str, str]:
    try:
        values = await async_test_connection(
            data[CONF_HOST], data[CONF_PORT], data[CONF_PASSWORD]
        )
    except VBusAuthError:
        return {CONF_PASSWORD: "invalid_auth"}
    except VBusError:
        return {"base": "cannot_connect"}
    return {} if values else {"base": "no_controller"}


class DeltaSolConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the adapter and the names of both stores."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> DeltaSolOptionsFlow:
        """Offer the options behind the Configure button."""
        return DeltaSolOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add an adapter."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._async_abort_entries_match({CONF_HOST: user_input[CONF_HOST]})
            if not (errors := await _check(user_input)):
                return self.async_create_entry(title="DeltaSol", data=user_input)
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address, password or store names."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            # The running entry may hold the adapter's only connection.
            await self.hass.config_entries.async_unload(entry.entry_id)
            if not (errors := await _check(user_input)):
                return self.async_update_reload_and_abort(entry, data=user_input)
            self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                SCHEMA, user_input or entry.data
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start when the adapter refuses the password."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new password."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None and not (
            errors := await _check({**entry.data, **user_input})
        ):
            return self.async_update_reload_and_abort(entry, data_updates=user_input)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD}),
            errors=errors,
        )


class DeltaSolOptionsFlow(OptionsFlowWithReload):
    """Change how often settings are read and whether they may be written."""

    _new_options: dict[str, Any]

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options."""
        if user_input is not None:
            if user_input[CONF_ALLOW_WRITE] and not self.config_entry.options.get(
                CONF_ALLOW_WRITE, False
            ):
                self._new_options = user_input
                return await self.async_step_confirm_write()
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, self.config_entry.options
            ),
        )

    async def async_step_confirm_write(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Warn before writing is switched on; it needs an explicit yes."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input[CONFIRM]:
                return self.async_create_entry(data=self._new_options)
            errors[CONFIRM] = "not_confirmed"
        return self.async_show_form(
            step_id="confirm_write",
            data_schema=vol.Schema(
                {vol.Required(CONFIRM, default=False): BooleanSelector()}
            ),
            description_placeholders={
                "store_1": self.config_entry.data[CONF_STORE_1],
                "store_2": self.config_entry.data[CONF_STORE_2],
            },
            errors=errors,
        )
