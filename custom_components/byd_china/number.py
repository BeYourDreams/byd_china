"""Number entities for BYD Vehicle."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from .pybyd_china.models.vehicle import Vehicle

from .const import (
    AC_TEMP_MAX,
    AC_TEMP_MIN,
    AC_TEMP_STEP,
    CONF_AC_TEMPERATURE,
    CONF_CHARGING_INTERVAL,
    CONF_DRIVING_INTERVAL,
    CONF_GPS_POLL_INTERVAL,
    CONF_PARKED_INTERVAL,
    CONF_POLL_INTERVAL,
    DEFAULT_AC_TEMPERATURE,
    DEFAULT_CHARGING_INTERVAL,
    DEFAULT_DRIVING_INTERVAL,
    DEFAULT_PARKED_INTERVAL,
    DOMAIN,
    MAX_CHARGING_INTERVAL,
    MAX_DRIVING_INTERVAL,
    MAX_GPS_POLL_INTERVAL,
    MAX_PARKED_INTERVAL,
    MAX_POLL_INTERVAL,
    MIN_CHARGING_INTERVAL,
    MIN_DRIVING_INTERVAL,
    MIN_GPS_POLL_INTERVAL,
    MIN_PARKED_INTERVAL,
    MIN_POLL_INTERVAL,
)
from .coordinator import BydDataUpdateCoordinator, BydGpsUpdateCoordinator
from .entity import BydVehicleEntity

_LOGGER = logging.getLogger(__name__)


def _hours_to_sec(h: float) -> int:
    return max(1, int(h * 3600))


def _sec_to_hours(s: int) -> float:
    return round(s / 3600, 1)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up BYD number entities from a config entry."""
    data = hass.data[DOMAIN][entry.entry_id]
    coordinators: dict[str, BydDataUpdateCoordinator] = data["coordinators"]
    gps_coordinators: dict[str, BydGpsUpdateCoordinator] = data.get(
        "gps_coordinators", {}
    )

    entities: list[NumberEntity] = []
    for vin, coordinator in coordinators.items():
        vehicle = coordinator.vehicle
        entities.append(
            BydRealtimePollIntervalNumber(hass, entry, coordinator, vin, vehicle)
        )
        entities.append(
            BydAcTemperatureNumber(hass, entry, coordinator, vin, vehicle)
        )

        gps_coordinator = gps_coordinators.get(vin)
        if gps_coordinator is not None:
            entities.append(
                BydGpsPollIntervalNumber(
                    hass,
                    entry,
                    coordinator,
                    gps_coordinator,
                    vin,
                    vehicle,
                )
            )

        for description in _ADAPTIVE_INTERVAL_DESCRIPTIONS:
            entities.append(
                BydAdaptiveIntervalNumber(
                    hass, entry, coordinator, vin, vehicle, description
                )
            )

    async_add_entities(entities)


class BydPollIntervalNumberMixin:
    """Mixin for hour-based poll interval number entities."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_unit_of_measurement = UnitOfTime.HOURS
    _attr_mode = NumberMode.BOX


class BydRealtimePollIntervalNumber(BydVehicleEntity, BydPollIntervalNumberMixin, NumberEntity):
    """Runtime-configurable realtime polling interval (hours).

    The interval is an entry-level setting: changing it on any vehicle's
    entity applies to every vehicle in the account (persisted in entry options).
    """

    _attr_translation_key = "realtime_poll_interval"
    _attr_native_min_value = MIN_POLL_INTERVAL / 3600
    _attr_native_max_value = MAX_POLL_INTERVAL / 3600
    _attr_native_step = 0.5

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        coordinator: BydDataUpdateCoordinator,
        vin: str,
        vehicle: Vehicle,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._vin = vin
        self._vehicle = vehicle
        self._attr_unique_id = f"{vin}_number_realtime_poll_interval"
        super().__init__(coordinator)

    @property
    def native_value(self) -> float:
        """Return poll interval in hours."""
        return _sec_to_hours(self.coordinator.base_interval_seconds)

    async def async_set_native_value(self, value: float) -> None:
        """Set and persist poll interval."""
        interval = _hours_to_sec(value)
        interval = max(MIN_POLL_INTERVAL, min(MAX_POLL_INTERVAL, interval))

        # Entry-level setting: apply to every vehicle in this account.
        entry_data = self.hass.data[DOMAIN][self._entry.entry_id]
        for coordinator in entry_data["coordinators"].values():
            if hasattr(coordinator, "set_base_poll_interval"):
                coordinator.set_base_poll_interval(interval)
            else:
                coordinator.set_poll_interval(interval)

        options = {**self._entry.options, CONF_POLL_INTERVAL: interval}
        if options != self._entry.options:
            self.hass.config_entries.async_update_entry(self._entry, options=options)
        self.async_write_ha_state()


class BydGpsPollIntervalNumber(BydVehicleEntity, BydPollIntervalNumberMixin, NumberEntity):
    """Runtime-configurable GPS polling interval (hours).

    The interval is an entry-level setting: changing it on any vehicle's
    entity applies to every vehicle in the account (persisted in entry options).
    """

    _attr_translation_key = "gps_poll_interval"
    _attr_native_min_value = MIN_GPS_POLL_INTERVAL / 3600
    _attr_native_max_value = MAX_GPS_POLL_INTERVAL / 3600
    _attr_native_step = 0.5

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        coordinator: BydDataUpdateCoordinator,
        gps_coordinator: BydGpsUpdateCoordinator,
        vin: str,
        vehicle: Vehicle,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._gps_coordinator = gps_coordinator
        self._vin = vin
        self._vehicle = vehicle
        self._attr_unique_id = f"{vin}_number_gps_poll_interval"
        super().__init__(coordinator)

    @property
    def native_value(self) -> float:
        """Return GPS poll interval in hours."""
        return _sec_to_hours(self._gps_coordinator.base_interval_seconds)

    async def async_set_native_value(self, value: float) -> None:
        """Set and persist GPS poll interval."""
        interval = _hours_to_sec(value)
        interval = max(MIN_GPS_POLL_INTERVAL, min(MAX_GPS_POLL_INTERVAL, interval))

        # Entry-level setting: apply to every vehicle in this account.
        entry_data = self.hass.data[DOMAIN][self._entry.entry_id]
        for gps_coordinator in entry_data["gps_coordinators"].values():
            if hasattr(gps_coordinator, "set_base_poll_interval"):
                gps_coordinator.set_base_poll_interval(interval)
            else:
                gps_coordinator.set_poll_interval(interval)

        options = {**self._entry.options, CONF_GPS_POLL_INTERVAL: interval}
        if options != self._entry.options:
            self.hass.config_entries.async_update_entry(self._entry, options=options)
        self.async_write_ha_state()


class BydAcTemperatureNumber(BydVehicleEntity, NumberEntity):
    """Runtime-configurable default A/C temperature.

    This is the temperature applied whenever the A/C is turned on *without* an
    explicitly specified temperature (e.g. via ``climate.turn_on`` or the
    ``OPENAIR`` button).  The value is persisted per-vehicle in the entry
    options so it survives restarts.
    """

    _attr_translation_key = "ac_temperature"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_native_min_value = AC_TEMP_MIN
    _attr_native_max_value = AC_TEMP_MAX
    _attr_native_step = AC_TEMP_STEP
    _attr_mode = NumberMode.BOX

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        coordinator: BydDataUpdateCoordinator,
        vin: str,
        vehicle: Vehicle,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._vin = vin
        self._vehicle = vehicle
        self._attr_unique_id = f"{vin}_number_ac_temperature"
        super().__init__(coordinator)

    @property
    def native_value(self) -> float:
        """Return the persisted default A/C temperature for this vehicle."""
        temps = self._entry.options.get(CONF_AC_TEMPERATURE, {})
        if isinstance(temps, dict):
            value = temps.get(self._vin)
        else:
            value = temps
        try:
            return float(value)
        except (TypeError, ValueError):
            return DEFAULT_AC_TEMPERATURE

    async def async_set_native_value(self, value: float) -> None:
        """Set and persist the default A/C temperature for this vehicle."""
        value = max(AC_TEMP_MIN, min(AC_TEMP_MAX, float(value)))

        temps = dict(self._entry.options.get(CONF_AC_TEMPERATURE, {}))
        if not isinstance(temps, dict):
            temps = {}
        temps[self._vin] = value

        options = {**self._entry.options, CONF_AC_TEMPERATURE: temps}
        if options != self._entry.options:
            self.hass.config_entries.async_update_entry(self._entry, options=options)
        self.async_write_ha_state()


# ---------------------------------------------------------------------------
# Adaptive polling intervals
# ---------------------------------------------------------------------------

_MODE_ICONS = {
    "parked": "mdi:car-brake-parking",
    "driving": "mdi:car",
    "charging": "mdi:battery-charging",
}


@dataclass(frozen=True, kw_only=True)
class _AdaptiveIntervalDescription:
    """Description of one adaptive interval number entity."""

    key: str
    option_key: str
    default: int
    min_value: int
    max_value: int


_ADAPTIVE_INTERVAL_DESCRIPTIONS: tuple[_AdaptiveIntervalDescription, ...] = (
    _AdaptiveIntervalDescription(
        key="parked_poll_interval",
        option_key=CONF_PARKED_INTERVAL,
        default=DEFAULT_PARKED_INTERVAL,
        min_value=MIN_PARKED_INTERVAL,
        max_value=MAX_PARKED_INTERVAL,
    ),
    _AdaptiveIntervalDescription(
        key="driving_poll_interval",
        option_key=CONF_DRIVING_INTERVAL,
        default=DEFAULT_DRIVING_INTERVAL,
        min_value=MIN_DRIVING_INTERVAL,
        max_value=MAX_DRIVING_INTERVAL,
    ),
    _AdaptiveIntervalDescription(
        key="charging_poll_interval",
        option_key=CONF_CHARGING_INTERVAL,
        default=DEFAULT_CHARGING_INTERVAL,
        min_value=MIN_CHARGING_INTERVAL,
        max_value=MAX_CHARGING_INTERVAL,
    ),
)


class BydAdaptiveIntervalNumber(BydVehicleEntity, NumberEntity):
    """Per-state polling interval used while adaptive polling is enabled.

    Like the base intervals this is an entry-level setting: the value applies
    to every vehicle in the account and is persisted in the entry options.
    """

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_mode = NumberMode.BOX

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        coordinator: BydDataUpdateCoordinator,
        vin: str,
        vehicle: Vehicle,
        description: _AdaptiveIntervalDescription,
    ) -> None:
        self.hass = hass
        self._entry = entry
        self._vin = vin
        self._vehicle = vehicle
        self._description = description
        self._attr_translation_key = description.key
        self._attr_unique_id = f"{vin}_number_{description.key}"
        self._attr_native_min_value = description.min_value
        self._attr_native_max_value = description.max_value
        self._attr_native_step = 30
        self._attr_icon = _MODE_ICONS.get(description.key.split("_")[0])
        super().__init__(coordinator)

    @property
    def native_value(self) -> int:
        """Return the configured interval for this poll mode, in seconds."""
        value = self._entry.options.get(
            self._description.option_key, self._description.default
        )
        try:
            parsed = int(float(value))
        except (TypeError, ValueError):
            return self._description.default
        return max(
            self._description.min_value, min(self._description.max_value, parsed)
        )

    async def async_set_native_value(self, value: float) -> None:
        """Set and persist the interval for this poll mode."""
        interval = int(float(value))
        interval = max(
            self._description.min_value, min(self._description.max_value, interval)
        )

        # Entry-level setting: the options update listener re-applies it to
        # every vehicle's adaptive controller without reloading the entry.
        options = {**self._entry.options, self._description.option_key: interval}
        if options != self._entry.options:
            self.hass.config_entries.async_update_entry(self._entry, options=options)
        self.async_write_ha_state()
