"""Constants for the BYD Vehicle (China) integration."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "byd_china"

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.DEVICE_TRACKER,
    Platform.LOCK,
    Platform.NUMBER,
    Platform.SENSOR,
]

CONF_BASE_URL = "base_url"
CONF_COUNTRY_CODE = "country_code"
CONF_LANGUAGE = "language"
CONF_POLL_INTERVAL = "poll_interval"
CONF_GPS_POLL_INTERVAL = "gps_poll_interval"
CONF_DEVICE_PROFILE = "device_profile"
CONF_DEBUG_DUMPS = "debug_dumps"
CONF_TARGET_BRAND = "target_brand"
CONF_CONTROL_PIN = "control_pin"
CONF_AC_TEMPERATURE = "ac_temperature"
CONF_NEARBY_MAX_DISTANCE = "nearby_max_distance"
CONF_NEARBY_FAST_CHARGE_ONLY = "nearby_fast_charge_only"

DEFAULT_AC_TEMPERATURE = 25.0
AC_TEMP_MIN = 17.0
AC_TEMP_MAX = 33.0
AC_TEMP_STEP = 1.0

DEFAULT_POLL_INTERVAL = 21600  # seconds = 6 hours
DEFAULT_GPS_POLL_INTERVAL = 21600  # seconds = 6 hours
DEFAULT_NEARBY_MAX_DISTANCE = 10.0  # kilometres
DEFAULT_NEARBY_FAST_CHARGE_ONLY = False
FAST_CHARGE_MIN_VOLTAGE = 220  # volts
DEFAULT_DEBUG_DUMPS = False
DEFAULT_LANGUAGE = "zh-Hans"
DEFAULT_COUNTRY_CODE = "CN"
DEFAULT_BASE_URL = "https://dilinksuperappserver-cn.byd.auto"
DEFAULT_TARGET_BRAND = "1"

MIN_POLL_INTERVAL = 1800  # seconds = 0.5 hour
MAX_POLL_INTERVAL = 2592000  # seconds = 720 hours (30 days)
MIN_NEARBY_MAX_DISTANCE = 0.5  # kilometres
MAX_NEARBY_MAX_DISTANCE = 50.0  # kilometres
MIN_GPS_POLL_INTERVAL = 1800  # seconds = 0.5 hour
MAX_GPS_POLL_INTERVAL = 2592000  # seconds = 720 hours (30 days)

# ---------------------------------------------------------------------------
# Adaptive (state-aware) polling
# ---------------------------------------------------------------------------
# Every poll wakes the car's T-BOX/MCU and drains the 12V battery, so the
# interval follows the vehicle's own state instead of one fixed value:
# parked (rare), driving (frequent), charging (medium).

CONF_ADAPTIVE_POLLING = "adaptive_polling"
CONF_PARKED_INTERVAL = "parked_interval"
CONF_DRIVING_INTERVAL = "driving_interval"
CONF_CHARGING_INTERVAL = "charging_interval"

DEFAULT_ADAPTIVE_POLLING = True
DEFAULT_PARKED_INTERVAL = 1800  # 30 min
DEFAULT_DRIVING_INTERVAL = 120  # 2 min
DEFAULT_CHARGING_INTERVAL = 300  # 5 min

MIN_PARKED_INTERVAL = 300  # 5 min
MAX_PARKED_INTERVAL = 2592000  # 30 days
MIN_DRIVING_INTERVAL = 30
MAX_DRIVING_INTERVAL = 3600
MIN_CHARGING_INTERVAL = 30
MAX_CHARGING_INTERVAL = 3600

POLL_MODE_PARKED = "parked"
POLL_MODE_DRIVING = "driving"
POLL_MODE_CHARGING = "charging"

# Speed above which the vehicle counts as moving (km/h).
DRIVING_SPEED_THRESHOLD_KMH = 3

# ---------------------------------------------------------------------------
# Presence-driven early wake-up
# ---------------------------------------------------------------------------
# The car keeps reporting "parked" until the next poll actually happens, so a
# vehicle that starts driving right after ignition stays invisible for up to
# one parked interval.  Watching the owner's phone and reacting to significant
# movement closes that gap.

CONF_PRESENCE_TRACKERS = "presence_trackers"
CONF_PRESENCE_RADIUS = "presence_radius"
CONF_PRESENCE_NEAR_RADIUS = "presence_near_radius"
CONF_PRESENCE_BOOST_INTERVAL = "presence_boost_interval"
CONF_PRESENCE_BOOST_MINUTES = "presence_boost_minutes"

DEFAULT_PRESENCE_TRACKERS: list[str] = []
DEFAULT_PRESENCE_RADIUS = 500  # metres of movement that counts as "leaving"
DEFAULT_PRESENCE_NEAR_RADIUS = 800  # phone must be this close to the car
DEFAULT_PRESENCE_BOOST_INTERVAL = 60  # seconds while boosted
DEFAULT_PRESENCE_BOOST_MINUTES = 15  # how long one boost lasts

MIN_PRESENCE_RADIUS = 100
MAX_PRESENCE_RADIUS = 20000
MIN_PRESENCE_NEAR_RADIUS = 100
MAX_PRESENCE_NEAR_RADIUS = 50000
MIN_PRESENCE_BOOST_INTERVAL = 30
MAX_PRESENCE_BOOST_INTERVAL = 600
MIN_PRESENCE_BOOST_MINUTES = 1
MAX_PRESENCE_BOOST_MINUTES = 180

# Options that can be applied without reloading the config entry.
HOT_RELOAD_OPTION_KEYS = frozenset(
    {
        CONF_POLL_INTERVAL,
        CONF_GPS_POLL_INTERVAL,
        CONF_ADAPTIVE_POLLING,
        CONF_PARKED_INTERVAL,
        CONF_DRIVING_INTERVAL,
        CONF_CHARGING_INTERVAL,
        CONF_PRESENCE_TRACKERS,
        CONF_PRESENCE_RADIUS,
        CONF_PRESENCE_NEAR_RADIUS,
        CONF_PRESENCE_BOOST_INTERVAL,
        CONF_PRESENCE_BOOST_MINUTES,
    }
)

# Only China
COUNTRY_OPTIONS: dict[str, tuple[str, str]] = {
    "China": ("CN", "zh-Hans"),
}

# Brand options for config flow
BRAND_OPTIONS: dict[str, str] = {
    "1": "王朝 (Dynasty)",
    "2": "海洋 (Ocean)",
    "3": "腾势 (Denza)",
    "4": "仰望 (Yangwang)",
    "5": "方程豹 (Fangchengbao)",
}


def get_country_connection_settings(country_name: str) -> tuple[str, str, str]:
    """Return (country_code, language, api_base_url) - always China."""
    return DEFAULT_COUNTRY_CODE, DEFAULT_LANGUAGE, DEFAULT_BASE_URL
