"""Adaptive polling for BYD China.

Two independent mechanisms live here:

1. **State-aware intervals** — the poll interval follows what the car is
   actually doing (parked / driving / charging) instead of a single fixed
   value.  Every poll wakes the car's T-BOX/MCU and drains the 12V battery,
   so polling a parked car as often as a moving one is pure waste.

2. **Presence-driven early wake-up** — the car keeps reporting "parked" until
   the next poll actually happens.  A car that starts driving right after
   ignition therefore stays invisible for up to one parked interval.  Watching
   the owner's phone (``person`` / ``device_tracker`` entities) and reacting to
   significant movement closes that gap: the moment the phone leaves the parked
   position, we poll immediately and keep a short high-frequency window open.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_state_change_event,
)

from .const import (
    CONF_ADAPTIVE_POLLING,
    CONF_CHARGING_INTERVAL,
    CONF_DRIVING_INTERVAL,
    CONF_PARKED_INTERVAL,
    CONF_PRESENCE_BOOST_INTERVAL,
    CONF_PRESENCE_BOOST_MINUTES,
    CONF_PRESENCE_NEAR_RADIUS,
    CONF_PRESENCE_RADIUS,
    CONF_PRESENCE_TRACKERS,
    DEFAULT_ADAPTIVE_POLLING,
    DEFAULT_CHARGING_INTERVAL,
    DEFAULT_DRIVING_INTERVAL,
    DEFAULT_PARKED_INTERVAL,
    DEFAULT_PRESENCE_BOOST_INTERVAL,
    DEFAULT_PRESENCE_BOOST_MINUTES,
    DEFAULT_PRESENCE_NEAR_RADIUS,
    DEFAULT_PRESENCE_RADIUS,
    DRIVING_SPEED_THRESHOLD_KMH,
    MAX_CHARGING_INTERVAL,
    MAX_DRIVING_INTERVAL,
    MAX_PARKED_INTERVAL,
    MAX_PRESENCE_BOOST_INTERVAL,
    MAX_PRESENCE_BOOST_MINUTES,
    MAX_PRESENCE_NEAR_RADIUS,
    MAX_PRESENCE_RADIUS,
    MIN_CHARGING_INTERVAL,
    MIN_DRIVING_INTERVAL,
    MIN_PARKED_INTERVAL,
    MIN_PRESENCE_BOOST_INTERVAL,
    MIN_PRESENCE_BOOST_MINUTES,
    MIN_PRESENCE_NEAR_RADIUS,
    MIN_PRESENCE_RADIUS,
    POLL_MODE_CHARGING,
    POLL_MODE_DRIVING,
    POLL_MODE_PARKED,
)

_LOGGER = logging.getLogger(__name__)

_EARTH_RADIUS_M = 6371008.8


def _clamp(value: Any, default: int, low: int, high: int) -> int:
    """Parse *value* as int and clamp it into [low, high]."""
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, parsed))


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("1", "true", "on", "yes"):
            return True
        if lowered in ("0", "false", "off", "no"):
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _as_tracker_list(value: Any) -> tuple[str, ...]:
    """Normalise the stored presence tracker option into a tuple of ids."""
    if value is None:
        return ()
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, (list, tuple, set)):
        items = list(value)
    else:
        return ()
    cleaned = [str(item).strip() for item in items if str(item).strip()]
    # Preserve order but drop duplicates.
    seen: set[str] = set()
    unique: list[str] = []
    for item in cleaned:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return tuple(unique)


def haversine_m(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> float:
    """Great-circle distance between two WGS-84 points, in metres."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_M * math.asin(math.sqrt(a))


@dataclass(frozen=True)
class AdaptiveSettings:
    """Resolved adaptive-polling settings (already clamped)."""

    enabled: bool = DEFAULT_ADAPTIVE_POLLING
    parked: int = DEFAULT_PARKED_INTERVAL
    driving: int = DEFAULT_DRIVING_INTERVAL
    charging: int = DEFAULT_CHARGING_INTERVAL
    presence_trackers: tuple[str, ...] = ()
    presence_radius: int = DEFAULT_PRESENCE_RADIUS
    presence_near_radius: int = DEFAULT_PRESENCE_NEAR_RADIUS
    boost_interval: int = DEFAULT_PRESENCE_BOOST_INTERVAL
    boost_minutes: int = DEFAULT_PRESENCE_BOOST_MINUTES

    @classmethod
    def from_options(cls, options: dict[str, Any]) -> AdaptiveSettings:
        """Build settings from a config entry's options dict."""
        return cls(
            enabled=_as_bool(
                options.get(CONF_ADAPTIVE_POLLING, DEFAULT_ADAPTIVE_POLLING),
                DEFAULT_ADAPTIVE_POLLING,
            ),
            parked=_clamp(
                options.get(CONF_PARKED_INTERVAL, DEFAULT_PARKED_INTERVAL),
                DEFAULT_PARKED_INTERVAL,
                MIN_PARKED_INTERVAL,
                MAX_PARKED_INTERVAL,
            ),
            driving=_clamp(
                options.get(CONF_DRIVING_INTERVAL, DEFAULT_DRIVING_INTERVAL),
                DEFAULT_DRIVING_INTERVAL,
                MIN_DRIVING_INTERVAL,
                MAX_DRIVING_INTERVAL,
            ),
            charging=_clamp(
                options.get(CONF_CHARGING_INTERVAL, DEFAULT_CHARGING_INTERVAL),
                DEFAULT_CHARGING_INTERVAL,
                MIN_CHARGING_INTERVAL,
                MAX_CHARGING_INTERVAL,
            ),
            presence_trackers=_as_tracker_list(
                options.get(CONF_PRESENCE_TRACKERS, ())
            ),
            presence_radius=_clamp(
                options.get(CONF_PRESENCE_RADIUS, DEFAULT_PRESENCE_RADIUS),
                DEFAULT_PRESENCE_RADIUS,
                MIN_PRESENCE_RADIUS,
                MAX_PRESENCE_RADIUS,
            ),
            presence_near_radius=_clamp(
                options.get(
                    CONF_PRESENCE_NEAR_RADIUS, DEFAULT_PRESENCE_NEAR_RADIUS
                ),
                DEFAULT_PRESENCE_NEAR_RADIUS,
                MIN_PRESENCE_NEAR_RADIUS,
                MAX_PRESENCE_NEAR_RADIUS,
            ),
            boost_interval=_clamp(
                options.get(
                    CONF_PRESENCE_BOOST_INTERVAL, DEFAULT_PRESENCE_BOOST_INTERVAL
                ),
                DEFAULT_PRESENCE_BOOST_INTERVAL,
                MIN_PRESENCE_BOOST_INTERVAL,
                MAX_PRESENCE_BOOST_INTERVAL,
            ),
            boost_minutes=_clamp(
                options.get(
                    CONF_PRESENCE_BOOST_MINUTES, DEFAULT_PRESENCE_BOOST_MINUTES
                ),
                DEFAULT_PRESENCE_BOOST_MINUTES,
                MIN_PRESENCE_BOOST_MINUTES,
                MAX_PRESENCE_BOOST_MINUTES,
            ),
        )

    def interval_for_mode(self, mode: str) -> int:
        """Return the configured interval for *mode*, in seconds."""
        if mode == POLL_MODE_DRIVING:
            return self.driving
        if mode == POLL_MODE_CHARGING:
            return self.charging
        return self.parked


def detect_poll_mode(realtime: Any) -> str:
    """Derive the poll mode from a ``VehicleRealtimeData`` payload.

    Precedence: charging > ignition on / moving > parked.

    The ignition (``power_gear``) matters as much as the speed: a car stopped
    at a red light reports 0 km/h but is still clearly in use, so treating
    "speed == 0" as parked would drop it onto the multi-minute parked schedule
    while the driver is sitting in it.
    """
    if realtime is None:
        return POLL_MODE_PARKED

    try:
        # Only an actively charging battery changes the schedule.  The
        # "charger connected" flag (value 15) is unreliable in the CN payload
        # and never clears after unplugging, so it must not be used here.
        if getattr(realtime, "is_charging", False):
            return POLL_MODE_CHARGING
    except Exception:  # noqa: BLE001 - model properties are best-effort
        _LOGGER.debug("Charging state detection failed", exc_info=True)

    # Ignition on (power gear ON) means the car is in use even at 0 km/h.
    try:
        if getattr(realtime, "is_vehicle_on", False):
            return POLL_MODE_DRIVING
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Ignition state detection failed", exc_info=True)

    speed = getattr(realtime, "speed", None)
    if speed is not None:
        try:
            if float(speed) > DRIVING_SPEED_THRESHOLD_KMH:
                return POLL_MODE_DRIVING
        except (TypeError, ValueError):
            pass

    return POLL_MODE_PARKED


@dataclass
class _Target:
    """A coordinator that wants to be told about interval changes."""

    apply_interval: Callable[[int], None]
    base_interval: int


@dataclass
class AdaptivePollController:
    """Owns the poll mode for one vehicle and pushes intervals to coordinators.

    A single controller serves both the telemetry and the GPS coordinator so
    they always agree on how often the car gets woken up.
    """

    hass: HomeAssistant
    settings: AdaptiveSettings
    vin: str = ""
    _mode: str = POLL_MODE_PARKED
    _boost_until: datetime | None = None
    _boost_cancel: Callable[[], None] | None = None
    _targets: list[_Target] = field(default_factory=list)
    _last_trigger: str | None = None

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def register(self, apply_interval: Callable[[int], None], base_interval: int) -> Callable[[], None]:
        """Register a coordinator callback; returns an unregister function."""
        target = _Target(apply_interval=apply_interval, base_interval=base_interval)
        self._targets.append(target)
        apply_interval(self._interval_for(target))

        def _unregister() -> None:
            if target in self._targets:
                self._targets.remove(target)

        return _unregister

    def set_base_interval(
        self, apply_interval: Callable[[int], None], base_interval: int
    ) -> None:
        """Update the fallback interval used when adaptive polling is off."""
        for target in self._targets:
            # Bound methods are recreated on each attribute access, so compare
            # with ``==`` (same function, same instance) rather than ``is``.
            if target.apply_interval == apply_interval:
                target.base_interval = base_interval

    # ------------------------------------------------------------------
    # Settings / mode
    # ------------------------------------------------------------------

    def update_settings(self, settings: AdaptiveSettings) -> None:
        """Apply new settings and re-push intervals."""
        self.settings = settings
        self._push()

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def boosted(self) -> bool:
        return self._boost_until is not None and datetime.now(UTC) < self._boost_until

    @property
    def effective_interval(self) -> int:
        """Current interval in seconds (best effort, first target wins)."""
        if not self._targets:
            return self.settings.interval_for_mode(self._mode)
        return self._interval_for(self._targets[0])

    def set_mode(self, mode: str) -> None:
        """Record the current poll mode, re-pushing intervals on change."""
        if mode == self._mode:
            return
        previous = self._mode
        self._mode = mode
        _LOGGER.debug(
            "Adaptive poll mode for %s: %s -> %s (interval=%ss)",
            self.vin[-6:] or "?",
            previous,
            mode,
            self.effective_interval,
        )
        self._push()

    def _interval_for(self, target: _Target) -> int:
        if not self.settings.enabled:
            return target.base_interval
        interval = self.settings.interval_for_mode(self._mode)
        if self.boosted:
            interval = min(interval, self.settings.boost_interval)
        return interval

    def refresh(self) -> None:
        """Re-apply the current interval to every registered coordinator."""
        self._push()

    def _push(self) -> None:
        for target in list(self._targets):
            try:
                target.apply_interval(self._interval_for(target))
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Applying poll interval failed", exc_info=True)

    # ------------------------------------------------------------------
    # Presence boost
    # ------------------------------------------------------------------

    @callback
    def boost(self, reason: str = "") -> None:
        """Open a short high-frequency window (presence detected movement)."""
        if not self.settings.enabled:
            return
        minutes = self.settings.boost_minutes
        self._boost_until = datetime.now(UTC) + timedelta(minutes=minutes)
        self._last_trigger = reason or None
        _LOGGER.debug(
            "Presence boost for %s for %s min (reason=%s, interval=%ss)",
            self.vin[-6:] or "?",
            minutes,
            reason or "-",
            self.settings.boost_interval,
        )

        if self._boost_cancel is not None:
            self._boost_cancel()
            self._boost_cancel = None

        @callback
        def _expire(_now: datetime) -> None:
            self._boost_cancel = None
            self._boost_until = None
            _LOGGER.debug("Presence boost expired for %s", self.vin[-6:] or "?")
            self._push()

        self._boost_cancel = async_track_point_in_utc_time(
            self.hass, _expire, self._boost_until
        )
        self._push()

    def clear_boost(self) -> None:
        if self._boost_cancel is not None:
            self._boost_cancel()
            self._boost_cancel = None
        self._boost_until = None
        self._push()

    def shutdown(self) -> None:
        """Release timers and drop targets."""
        if self._boost_cancel is not None:
            self._boost_cancel()
            self._boost_cancel = None
        self._boost_until = None
        self._targets.clear()


class PresenceWatcher:
    """Watch phone trackers and report significant movement.

    Movement is measured against an anchor point that is only advanced once the
    tracker crosses the configured radius, so slow drift (GPS noise, walking
    around the house) does not fire, while actually driving off does.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        on_move: Callable[[str, float], None],
        entity_ids: tuple[str, ...] = (),
        radius_m: int = DEFAULT_PRESENCE_RADIUS,
        position_provider: Callable[[], tuple[float, float] | None] | None = None,
        near_radius_m: int = DEFAULT_PRESENCE_NEAR_RADIUS,
    ) -> None:
        self._hass = hass
        self._on_move = on_move
        self._entity_ids = entity_ids
        self._radius_m = radius_m
        self._position_provider = position_provider
        self._near_radius_m = near_radius_m
        self._anchors: dict[str, tuple[float, float]] = {}
        self._unsub: Callable[[], None] | None = None

    @property
    def entity_ids(self) -> tuple[str, ...]:
        return self._entity_ids

    @property
    def radius_m(self) -> int:
        return self._radius_m

    @property
    def near_radius_m(self) -> int:
        return self._near_radius_m

    def start(self) -> None:
        self._subscribe()

    def stop(self) -> None:
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        self._anchors.clear()

    def update(
        self,
        entity_ids: tuple[str, ...],
        radius_m: int,
        near_radius_m: int | None = None,
    ) -> None:
        """Re-subscribe when the watched entities or radius changed."""
        near = self._near_radius_m if near_radius_m is None else near_radius_m
        if (
            entity_ids == self._entity_ids
            and radius_m == self._radius_m
            and near == self._near_radius_m
        ):
            return
        self.stop()
        self._entity_ids = entity_ids
        self._radius_m = radius_m
        self._near_radius_m = near
        self._subscribe()

    # ------------------------------------------------------------------

    def _subscribe(self) -> None:
        if not self._entity_ids:
            return
        for entity_id in self._entity_ids:
            self._anchors[entity_id] = self._current_position(entity_id)
        self._unsub = async_track_state_change_event(
            self._hass, list(self._entity_ids), self._handle_event
        )

    def _current_position(self, entity_id: str) -> tuple[float, float] | None:
        state = self._hass.states.get(entity_id)
        if state is None:
            return None
        lat = state.attributes.get("latitude")
        lon = state.attributes.get("longitude")
        try:
            return float(lat), float(lon)
        except (TypeError, ValueError):
            return None

    @callback
    def _handle_event(self, event: Event) -> None:
        entity_id = event.data.get("entity_id")
        new_state = event.data.get("new_state")
        if not entity_id or new_state is None:
            return

        lat = new_state.attributes.get("latitude")
        lon = new_state.attributes.get("longitude")
        try:
            position = (float(lat), float(lon))
        except (TypeError, ValueError):
            return

        anchor = self._anchors.get(entity_id)
        if anchor is None:
            self._anchors[entity_id] = position
            return

        distance = haversine_m(anchor[0], anchor[1], position[0], position[1])
        if distance < self._radius_m:
            return

        # Advance the anchor so the next trigger needs another full radius.
        self._anchors[entity_id] = position

        if not self._is_the_driver(entity_id, anchor, position):
            return

        _LOGGER.debug(
            "Presence movement on %s: %.0f m (radius=%s m)",
            entity_id,
            distance,
            self._radius_m,
        )
        try:
            self._on_move(entity_id, distance)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Presence callback failed", exc_info=True)

    def _is_the_driver(
        self,
        entity_id: str,
        anchor: tuple[float, float],
        position: tuple[float, float],
    ) -> bool:
        """Whether *entity_id* is the phone most likely to be the driver's.

        A household tracks several phones but only one belongs to whoever is
        driving, so "some phone moved" is not enough: if two people are home
        and one of them walks to the shops, the parked car must stay parked.

        The movement is attributed to the driver only when this phone is the
        *closest tracked phone to the vehicle* at the end of the movement that
        touches the car - i.e. either

        * it was already at the car when it started moving (departure), or
        * it ends up at the car (arrival).

        And in both cases no other tracked phone is closer to the car at that
        reference point.  Arrival matters because walking to the car is the
        earliest hint that the car is about to be driven; departure matters
        because it is what happens when the car is actually taken away.

        Comparing against the reference point (not "wherever the phone is
        now") is essential: once the driver pulls away they are by definition
        the furthest phone from the car, so a naive "closest now" test would
        reject exactly the case this is meant to detect.

        Without a known vehicle position the check is skipped, which keeps the
        old "any large movement" behaviour.
        """
        if self._position_provider is None:
            return True
        vehicle = self._position_provider()
        if vehicle is None:
            return True

        near = self._near_radius_m
        start_dist = haversine_m(anchor[0], anchor[1], vehicle[0], vehicle[1])
        end_dist = haversine_m(position[0], position[1], vehicle[0], vehicle[1])

        if start_dist <= near:
            reference, role = start_dist, "departure"
        elif end_dist <= near:
            reference, role = end_dist, "arrival"
        else:
            _LOGGER.debug(
                "Presence movement on %s ignored: neither end of the movement "
                "was near the vehicle (%.0f m -> %.0f m, near_radius=%s m)",
                entity_id,
                start_dist,
                end_dist,
                near,
            )
            return False

        # The phone touching the car must also be the one closest to it;
        # otherwise this is a passenger/second phone, not the driver.
        closest_other = self._closest_other_distance(
            entity_id, vehicle, role, position
        )
        if closest_other is not None and closest_other < reference:
            _LOGGER.debug(
                "Presence movement on %s ignored: another phone is closer to "
                "the vehicle (%.0f m vs %.0f m, %s)",
                entity_id,
                closest_other,
                reference,
                role,
            )
            return False

        _LOGGER.debug(
            "Presence movement on %s accepted: closest phone to the vehicle "
            "(%s, %.0f m)",
            entity_id,
            role,
            reference,
        )
        return True

    def _closest_other_distance(
        self,
        entity_id: str,
        vehicle: tuple[float, float],
        role: str,
        position: tuple[float, float],
    ) -> float | None:
        """Distance of the nearest *other* tracker from the car.

        On departure the other phones are compared at their anchors (where they
        were when this movement began).  On arrival the comparison uses their
        anchors too, because the arriving phone is the only one whose new
        position is known - comparing its fresh position against stale anchors
        would let it win by default.
        """
        distances: list[float] = []
        for other_id, other_anchor in self._anchors.items():
            if other_id == entity_id or other_anchor is None:
                continue
            distances.append(
                haversine_m(other_anchor[0], other_anchor[1], vehicle[0], vehicle[1])
            )
        return min(distances) if distances else None
