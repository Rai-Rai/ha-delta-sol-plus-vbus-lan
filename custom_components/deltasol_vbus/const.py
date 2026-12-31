"""Constants for the DeltaSol VBus integration."""

DOMAIN = "deltasol_vbus"

CONF_STORE_1 = "store_1_name"
CONF_STORE_2 = "store_2_name"

DEFAULT_PORT = 7053
DEFAULT_PASSWORD = "vbus"
DEFAULT_STORE_1 = "Store 1"
DEFAULT_STORE_2 = "Store 2"

CONF_ALLOW_WRITE = "allow_write"  # off unless the user turned it on
CONF_SETTINGS_INTERVAL = "settings_interval"  # minutes
DEFAULT_SETTINGS_INTERVAL = 5
MIN_SETTINGS_INTERVAL = 1
MAX_SETTINGS_INTERVAL = 60

TESTED_SYSTEM = 5  # two stores with a valve; writing is refused for any other
RECONNECT_DELAYS = (5, 15, 30, 60)

# Parameter numbers, compared with the display of a DeltaSol BS Plus V2. The
# temperatures and differences are in tenths of a degree.
PARAM_PRIORITY = 21
PARAM_MIN_SPEED_1 = 48
PARAM_SWITCH_ON_1 = 385
PARAM_SWITCH_ON_2 = 388
PARAM_SWITCH_OFF_1 = 401
PARAM_SWITCH_OFF_2 = 404
PARAM_TARGET_1 = 411
PARAM_TARGET_2 = 414  # from the list of a sister model, not yet compared
PARAM_MAX_STORE_2 = 438
PARAM_MAX_STORE_1 = 444

# Values of PARAM_PRIORITY. The first three were compared with the
# display, the last two follow from the order of its menu: Su1, Su2, 0, 1, 2.
PRIORITIES = {
    "su1": 2,  # store 1 first, store 2 only once store 1 is full
    "su2": 3,  # the same the other way round
    "parallel": 4,  # "0": both stores alike
    "alternating_1": 5,  # "1": store 1 first, store 2 while store 1 cannot be loaded
    "alternating_2": 6,  # "2": the same the other way round
}
# The others are only shown, not written.
SELECTABLE_PRIORITIES = ("su1", "su2", "parallel")
PRIORITY_NAMES = {value: name for name, value in PRIORITIES.items()}
