# DeltaSol VBus (Community) for Home Assistant

> **This is a community project.** It is not made, supported or endorsed by RESOL – Elektronische Regelungen GmbH.
> RESOL, DeltaSol and VBus are names of their respective owner and are only used here to say which devices this
> integration works with. Please do not contact RESOL for support with it. You use it at your own risk.

This integration connects a DeltaSol BS Plus V2 solar controller to Home Assistant through a RESOL VBus/LAN adapter.
It talks directly to the adapter in your own network. No cloud and no extra program are needed.

## What you get

- Temperatures of the collector and both stores
- Pump and valve output, operating hours, heat quantity and error code
- Maximum temperature of both stores and the priority, and controls to change them if you allow it
- Temperature differences and minimum pump speed as sensors, which are switched off at first

Measured values arrive from the controller about every two seconds. Settings are read every
five minutes. You can change this to 1 to 60 minutes with **Configure** on the integration's page.

## Screenshots

Home Assistant shows the names in your own language. These pictures come from a German system, where the stores
are named "Brauchwasser" (hot water) and "Heizungspuffer" (heating buffer).

| Controls (only if you allow changes) | Sensors | Diagnostics |
|---|---|---|
| ![Controls: maximum temperature of both stores and the priority](docs/images/controls.png) | ![Sensors: temperatures of both stores and the collector, output of both relays](docs/images/sensors.png) | ![Diagnostics: maximum temperatures, error code, operating hours, system number and priority](docs/images/diagnostics.png) |

The grey entries are switched off at first. You can enable them in Home Assistant.

## Installation

### With HACS

[![Open this repository in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Rai-Rai&repository=ha-delta-sol-plus-vbus-lan&category=integration)

1. Open HACS and search for "DeltaSol VBus", or use the button above.
2. Download "DeltaSol VBus (Community)" and restart Home Assistant.

If the search doesn't find it, open **Custom repositories** in the menu with the three dots and add
`https://github.com/Rai-Rai/ha-delta-sol-plus-vbus-lan` with the type **Integration**.

### By hand

Copy the folder `custom_components/deltasol_vbus` into the `custom_components` folder next to your
`configuration.yaml`, and restart Home Assistant. To update, replace the folder and restart again.

### Setup

1. Open **Settings > Devices & services > Add integration** and search for "DeltaSol VBus".
2. Enter the IP address and password of the adapter. The port is 7053. The factory password is `vbus`.
3. Name the two stores. Store 1 is sensor S2, store 2 is sensor S3.

It needs Home Assistant 2026.10 or later.

## Changing settings

**This is switched off at first, and the integration only reads.** To allow changes, open
**Settings > Devices & services > DeltaSol VBus (Community) > Configure**, switch on "Allow changing settings on the
controller" and confirm the warning. You can switch it off again in the same place.

> **Warning:** Everyone who can use your Home Assistant, and every automation, can then change how the heating
> system works. Wrong values can leave you without hot water or make it hot enough to scald. Water that stays
> too cool can let legionella grow. This integration does not replace any safety device of the system.

Three settings can then be changed:

| Setting | On the display | Allowed |
|---|---|---|
| Maximum temperature of store 1 (sensor S2, hot water tank) | S1MAX | 4 to 60 °C |
| Maximum temperature of store 2 (sensor S3, heating buffer) | S2MAX | 4 to 80 °C |
| Which store is filled first | PRIO | Su1, Su2 or 0 |

The priorities of the controller are:

| On the display | Meaning | In Home Assistant |
|---|---|---|
| Su1 / Su2 | Store 1 / store 2 first, the other one only when it has reached its maximum | can be selected |
| 0 | Both stores alike. In system 5, the colder store is loaded first, in steps | can be selected |
| 1 / 2 | Alternating: store 1 / store 2 first, the other one for a while when it cannot be loaded | only shown, set it at the controller |

The upper limits are fixed in the code. They apply to the store number, not to the name you give a store.

> **Check your system first:** the limits assume that store 1 is the hot water tank and store 2 the heating buffer.
> If it is the other way round in your system, the 60 °C limit does not protect your hot water.

After each change the integration reads the value back and shows an error if the controller did not take it.
A change is sent once and never repeated later.

At most 10 changes per hour are sent, to protect the memory of the controller. Avoid automations that
change these settings all the time.

## Good to know

- The controller reports itself on the bus as "DeltaSol BS 2009" (address 0x427B). Only this controller is supported.
- Changing settings only works with system 5 (two stores with a valve), because it was only tested with that.
- An unconnected sensor shows as unknown.
- If another program is connected to the adapter at the same time, one of them may get no data.

## Development

    pip install -r requirements_test.txt
    pytest
    ruff check .
    ruff format --check .

The tests use a simulated adapter and never contact a real one.

| File | What it does |
|---|---|
| `protocol.py` | Builds and reads the messages on the bus. It also holds the limits for writing |
| `client.py` | Talks to the adapter: listens, and reads or writes settings when the controller offers the bus |
| `coordinator.py` | Keeps the connection open and passes the values on to Home Assistant |
| `config_flow.py` | The dialogs for setup and options |
| `sensor.py`, `number.py`, `select.py` | The entities |

## Credits

The protocol and the parameter numbers come from the documentation and the open-source library
[resol-vbus](https://github.com/danielwippermann/resol-vbus) by Daniel Wippermann (MIT licence).

## Licence

[MIT](LICENSE)
