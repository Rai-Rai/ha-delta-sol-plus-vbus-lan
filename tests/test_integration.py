"""The integration inside Home Assistant, against the simulated adapter."""

import asyncio
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigEntryState,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.deltasol_vbus.const import DOMAIN

from .conftest import RECORDED, FakeAdapter


def config(adapter: FakeAdapter, **changes) -> dict:
    return {
        "host": "127.0.0.1",
        "port": adapter.port,
        "password": "vbus",
        "store_1_name": "Warmwasserspeicher",
        "store_2_name": "Heizungspuffer",
    } | changes


async def wait_for(condition, seconds: float = 5) -> None:
    async with asyncio.timeout(seconds):
        while not condition():
            await asyncio.sleep(0.02)


async def setup(
    hass: HomeAssistant, adapter: FakeAdapter, options=None, **changes
) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="DeltaSol",
        data=config(adapter, **changes),
        options=options or {},
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    return entry


def state(hass: HomeAssistant, name: str, kind: str = "sensor") -> str | None:
    found = hass.states.get(f"{kind}.deltasol_{name}")
    return found.state if found else None


async def test_sensors(hass: HomeAssistant, adapter: FakeAdapter) -> None:
    entry = await setup(hass, adapter)
    assert entry.state is ConfigEntryState.LOADED
    await wait_for(
        lambda: state(hass, "warmwasserspeicher_maximum_temperature") == "60.0"
    )
    assert state(hass, "collector_temperature") == "6.3"
    assert state(hass, "warmwasserspeicher_temperature") == "12.2"
    assert state(hass, "heizungspuffer_temperature") == "25.7"
    assert state(hass, "heizungspuffer_maximum_temperature") == "60.0"
    assert state(hass, "loading_priority") == "su2"
    # Only reads and releases were sent, and every turn ended with a release.
    await wait_for(lambda: adapter.received[-1][0] == 0x0600)
    assert {command for command, _ in adapter.received} == {0x0300, 0x0600}
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_stores_are_not_swapped(
    hass: HomeAssistant, adapter: FakeAdapter
) -> None:
    adapter.settings |= {444: 550, 438: 700}
    entry = await setup(hass, adapter)
    await wait_for(lambda: state(hass, "heizungspuffer_maximum_temperature") == "70.0")
    assert state(hass, "warmwasserspeicher_maximum_temperature") == "55.0"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_priority_su1(hass: HomeAssistant, adapter: FakeAdapter) -> None:
    adapter.settings[21] = 2
    entry = await setup(hass, adapter)
    await wait_for(lambda: state(hass, "loading_priority") == "su1")
    await hass.config_entries.async_unload(entry.entry_id)


async def test_unanswered_setting(hass: HomeAssistant, adapter: FakeAdapter) -> None:
    del adapter.settings[444]
    entry = await setup(hass, adapter)
    await wait_for(lambda: state(hass, "loading_priority") == "su2")
    assert state(hass, "warmwasserspeicher_maximum_temperature") == "unknown"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_reconnect(hass: HomeAssistant, adapter: FakeAdapter) -> None:
    with patch("custom_components.deltasol_vbus.coordinator.RECONNECT_DELAYS", (0.1,)):
        entry = await setup(hass, adapter)
        await adapter.stop()
        await wait_for(lambda: state(hass, "collector_temperature") == "unavailable")
        await adapter.start()
        await wait_for(lambda: state(hass, "collector_temperature") == "6.3")
        await hass.config_entries.async_unload(entry.entry_id)


async def test_password_changed_while_running(
    hass: HomeAssistant, adapter: FakeAdapter
) -> None:
    with patch("custom_components.deltasol_vbus.coordinator.RECONNECT_DELAYS", (0.1,)):
        entry = await setup(hass, adapter)
        adapter.password = "secret"
        adapter.drop()
        flows = hass.config_entries.flow.async_progress
        await wait_for(lambda: [f["context"]["source"] for f in flows()] == ["reauth"])
        assert state(hass, "collector_temperature") == "unavailable"
        await hass.config_entries.async_unload(entry.entry_id)


async def test_lost_reply_is_asked_again(
    hass: HomeAssistant, adapter: FakeAdapter
) -> None:
    adapter.lost_replies = 2
    with patch("custom_components.deltasol_vbus.client.REPLY_TIMEOUTS", (0.1,) * 3):
        entry = await setup(hass, adapter)
        await wait_for(lambda: state(hass, "loading_priority") == "su2")
        assert state(hass, HOT_WATER) == "60.0"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_silent_bus(hass: HomeAssistant, adapter: FakeAdapter) -> None:
    with patch("custom_components.deltasol_vbus.client.SILENCE_TIMEOUT", 0.3):
        entry = await setup(hass, adapter)
        adapter.talking = False
        await wait_for(lambda: state(hass, "collector_temperature") == "unavailable")
        await hass.config_entries.async_unload(entry.entry_id)


async def test_setup_failures(hass: HomeAssistant, adapter: FakeAdapter) -> None:
    entry = await setup(hass, adapter, password="wrong")
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert [
        f["context"]["source"] for f in hass.config_entries.flow.async_progress()
    ] == ["reauth"]
    await adapter.stop()
    other = await setup(hass, adapter)
    assert other.state is ConfigEntryState.SETUP_RETRY


async def test_dialog(hass: HomeAssistant, adapter: FakeAdapter) -> None:
    async def submit(flow_id, data):
        return await hass.config_entries.flow.async_configure(flow_id, data)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await submit(result["flow_id"], config(adapter, password="wrong"))
    assert result["errors"] == {"password": "invalid_auth"}
    result = await submit(result["flow_id"], config(adapter, port=1))
    assert result["errors"] == {"base": "cannot_connect"}
    result = await submit(result["flow_id"], config(adapter))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    again = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    again = await submit(again["flow_id"], config(adapter))
    assert again["reason"] == "already_configured"

    await wait_for(lambda: entry.state is ConfigEntryState.LOADED)
    change = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
    )
    change = await submit(change["flow_id"], config(adapter, store_1_name="Boiler"))
    assert change["reason"] == "reconfigure_successful"
    assert entry.data["store_1_name"] == "Boiler"
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(entry.entry_id)


async def test_new_password(hass: HomeAssistant, adapter: FakeAdapter) -> None:
    adapter.password = "secret"
    entry = await setup(hass, adapter)
    (flow,) = hass.config_entries.flow.async_progress()
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"password": "secret"}
    )
    assert result["reason"] == "reauth_successful"
    await wait_for(lambda: entry.state is ConfigEntryState.LOADED)
    await hass.config_entries.async_unload(entry.entry_id)


BRAND = Path(__file__).parents[1] / "custom_components" / DOMAIN / "brand"
HOT_WATER = "warmwasserspeicher_maximum_temperature"
BUFFER = "heizungspuffer_maximum_temperature"


async def set_number(hass: HomeAssistant, name: str, value: float) -> None:
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": f"number.deltasol_{name}", "value": value},
        blocking=True,
    )


async def set_priority(hass: HomeAssistant, option: str) -> None:
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": "select.deltasol_loading_priority", "option": option},
        blocking=True,
    )


@pytest.fixture
async def ready(hass: HomeAssistant, adapter: FakeAdapter):
    entry = await setup(hass, adapter, {"allow_write": True})
    await wait_for(lambda: state(hass, "loading_priority", "select") == "su2")
    yield entry
    if entry.state is ConfigEntryState.LOADED:
        await hass.config_entries.async_unload(entry.entry_id)


async def test_write(hass: HomeAssistant, adapter: FakeAdapter, ready) -> None:
    await set_number(hass, HOT_WATER, 55)
    assert state(hass, HOT_WATER, "number") == "55.0"
    await set_number(hass, BUFFER, 80)
    assert state(hass, BUFFER, "number") == "80.0"
    await set_priority(hass, "su1")
    assert state(hass, "loading_priority", "select") == "su1"
    assert adapter.writes == [(444, 550), (438, 800), (21, 2)]
    await wait_for(lambda: adapter.received[-1][0] == 0x0600)


async def test_limits(hass: HomeAssistant, adapter: FakeAdapter, ready) -> None:
    for name, value in ((HOT_WATER, 61), (HOT_WATER, 3), (BUFFER, 81)):
        with pytest.raises(ServiceValidationError):
            await set_number(hass, name, value)
    with pytest.raises(ServiceValidationError):
        await set_number(hass, HOT_WATER, 55.5)
    with pytest.raises(ServiceValidationError):
        await set_priority(hass, "alternating_1")
    assert adapter.writes == []


async def test_same_value_is_not_written(
    hass: HomeAssistant, adapter: FakeAdapter, ready
) -> None:
    await set_number(hass, HOT_WATER, 60)
    assert adapter.writes == []


async def test_ignored_write(hass: HomeAssistant, adapter: FakeAdapter, ready) -> None:
    adapter.on_write = "ignore"
    with pytest.raises(HomeAssistantError):
        await set_number(hass, HOT_WATER, 55)
    assert state(hass, HOT_WATER, "number") == "60.0"
    assert adapter.writes == [(444, 550)]


async def test_write_without_reply(
    hass: HomeAssistant, adapter: FakeAdapter, ready
) -> None:
    adapter.on_write = "no_reply"
    with patch("custom_components.deltasol_vbus.client.WRITE_REPLY_TIMEOUT", 0.1):
        await set_number(hass, HOT_WATER, 55)
    assert state(hass, HOT_WATER, "number") == "55.0"
    assert adapter.writes == [(444, 550)]


async def test_connection_lost_while_writing(
    hass: HomeAssistant, adapter: FakeAdapter, ready
) -> None:
    adapter.on_write = "drop"
    with patch("custom_components.deltasol_vbus.coordinator.RECONNECT_DELAYS", (0.1,)):
        with pytest.raises(HomeAssistantError):
            await set_number(hass, HOT_WATER, 55)
        await wait_for(lambda: adapter.connections == 2)
        await wait_for(lambda: state(hass, "collector_temperature") == "6.3")
        await asyncio.sleep(0.3)
    assert adapter.writes == [(444, 550)]  # never sent again


async def test_expired_write_is_dropped(
    hass: HomeAssistant, adapter: FakeAdapter, ready
) -> None:
    adapter.talking = False
    with (
        patch("custom_components.deltasol_vbus.client.WRITE_TIMEOUT", 0.3),
        pytest.raises(HomeAssistantError),
    ):
        await asyncio.sleep(0.2)
        await set_number(hass, HOT_WATER, 55)
    adapter.talking = True
    await asyncio.sleep(0.4)
    assert adapter.writes == []


async def test_too_many_writes(
    hass: HomeAssistant, adapter: FakeAdapter, ready
) -> None:
    for number in range(10):
        await set_priority(hass, ("su1", "su2")[number % 2])
    with pytest.raises(HomeAssistantError):
        await set_priority(hass, "su1")
    assert len(adapter.writes) == 10


async def test_other_system(hass: HomeAssistant, adapter: FakeAdapter) -> None:
    adapter.data = RECORDED[:17] + b"\x06" + RECORDED[18:]
    entry = await setup(hass, adapter, {"allow_write": True})
    with pytest.raises(ServiceValidationError):
        await set_number(hass, HOT_WATER, 55)
    assert adapter.writes == []
    await hass.config_entries.async_unload(entry.entry_id)


async def test_writing_is_off_until_confirmed(
    hass: HomeAssistant, adapter: FakeAdapter
) -> None:
    entry = await setup(hass, adapter)
    await wait_for(lambda: state(hass, "loading_priority") == "su2")
    assert state(hass, HOT_WATER) == "60.0"
    assert not hass.states.async_entity_ids(["number", "select"])
    with pytest.raises(ServiceValidationError):
        await entry.runtime_data.async_write(444, 550)

    options = hass.config_entries.options
    on = {"settings_interval": 5, "allow_write": True}
    flow = await options.async_init(entry.entry_id)
    flow = await options.async_configure(flow["flow_id"], on)
    assert flow["step_id"] == "confirm_write"
    assert flow["description_placeholders"]["store_1"] == "Warmwasserspeicher"
    flow = await options.async_configure(flow["flow_id"], {"confirm": False})
    assert flow["errors"] == {"confirm": "not_confirmed"}
    assert entry.options == {}
    assert adapter.writes == []
    result = await options.async_configure(flow["flow_id"], {"confirm": True})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options == on
    await wait_for(lambda: state(hass, HOT_WATER, "number") == "60.0")
    assert state(hass, HOT_WATER) == "60.0"
    await set_number(hass, HOT_WATER, 55)
    assert adapter.writes == [(444, 550)]

    # Already on: no second question. Switched off: the controls are gone.
    flow = await options.async_init(entry.entry_id)
    result = await options.async_configure(
        flow["flow_id"], on | {"settings_interval": 7}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    flow = await options.async_init(entry.entry_id)
    await options.async_configure(flow["flow_id"], on | {"allow_write": False})
    await hass.async_block_till_done()
    assert not hass.states.async_entity_ids(["number", "select"])
    domains = {
        e.domain
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    }
    assert domains == {"sensor"}
    assert adapter.writes == [(444, 550)]
    await hass.config_entries.async_unload(entry.entry_id)


async def refreshed_after(hass: HomeAssistant, adapter: FakeAdapter, minutes) -> bool:
    """Change a value at the controller and see whether it is read in time."""
    adapter.settings[21] = 5 - adapter.settings[21]
    before = state(hass, "loading_priority", "select")
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=minutes))
    await asyncio.sleep(0.5)
    return state(hass, "loading_priority", "select") != before


@pytest.fixture
def _patient():
    """Moving the clock must not look like a silent bus."""
    with patch("custom_components.deltasol_vbus.client.SILENCE_TIMEOUT", 100000):
        yield


async def test_settings_interval(
    hass: HomeAssistant, adapter: FakeAdapter, _patient, ready
) -> None:
    assert not await refreshed_after(hass, adapter, 4.8)
    adapter.settings[21] = 3
    assert await refreshed_after(hass, adapter, 5.1)

    flow = await hass.config_entries.options.async_init(ready.entry_id)
    for wrong in (0, 61):
        with pytest.raises(InvalidData):
            await hass.config_entries.options.async_configure(
                flow["flow_id"], {"settings_interval": wrong, "allow_write": True}
            )
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"settings_interval": 2, "allow_write": True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert ready.options == {"settings_interval": 2, "allow_write": True}
    await wait_for(lambda: ready.state is ConfigEntryState.LOADED)
    await wait_for(lambda: state(hass, "loading_priority", "select") == "su1")
    await asyncio.sleep(0.5)
    assert await refreshed_after(hass, adapter, 2.1)


async def test_target_differences(hass: HomeAssistant, adapter: FakeAdapter) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="DeltaSol", data=config(adapter))
    entry.add_to_hass(hass)
    for key in ("target_1", "target_2"):
        er.async_get(hass).async_get_or_create(
            "sensor",
            DOMAIN,
            f"{entry.entry_id}_{key}",
            config_entry=entry,
            suggested_object_id=f"deltasol_{key}",
            disabled_by=None,
        )
    await hass.config_entries.async_setup(entry.entry_id)
    await wait_for(lambda: state(hass, "target_2") == "11.0")
    assert state(hass, "target_1") == "10.0"
    await hass.config_entries.async_unload(entry.entry_id)


async def test_icon(hass: HomeAssistant, hass_client) -> None:
    assert await async_setup_component(hass, "brands", {})
    client = await hass_client()
    for image in ("icon.png", "icon@2x.png"):
        response = await client.get(f"/api/brands/integration/{DOMAIN}/{image}")
        assert response.status == 200
        assert await response.read() == (BRAND / image).read_bytes()


async def test_priority_0(hass: HomeAssistant, adapter: FakeAdapter, ready) -> None:
    await set_priority(hass, "parallel")
    assert adapter.writes == [(21, 4)]
    assert state(hass, "loading_priority", "select") == "parallel"
    assert state(hass, "loading_priority") == "parallel"


@pytest.mark.parametrize(
    ("raw", "name"), [(4, "parallel"), (5, "alternating_1"), (6, "alternating_2")]
)
async def test_priority_set_at_the_controller(
    hass: HomeAssistant, adapter: FakeAdapter, raw: int, name: str
) -> None:
    adapter.settings[21] = raw
    entry = await setup(hass, adapter, {"allow_write": True})
    await wait_for(lambda: state(hass, "loading_priority") == name)
    select = hass.states.get("select.deltasol_loading_priority")
    assert select.state == name
    assert name in select.attributes["options"]
    await set_priority(hass, name)
    assert adapter.writes == []
    await set_priority(hass, "su2")
    assert adapter.writes == [(21, 3)]
    select = hass.states.get("select.deltasol_loading_priority")
    assert select.attributes["options"] == ["su1", "su2", "parallel"]
    await hass.config_entries.async_unload(entry.entry_id)
