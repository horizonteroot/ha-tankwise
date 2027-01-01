"""Check that the hot water meter counts what the probes show.

A meter that loses pulses (a loose wire of its pulse module) counts a
fraction of the litres: e.g. 6 L for a 40 L shower. Two signs give it away:

* **Probe in the thermostat's sheath**: after a heating to the cut-off the
  water above the probe is hot; the probe falls clearly only when the cold
  front reaches it, after about ``probe_volume_below · V`` litres. A clear
  drop with far fewer litres counted since that full charge is suspect.
  Only while that charge is the last heating: after a heating that did not
  reach the cut-off (a rescue, a night heating) the hot water does not fill
  the tank and the probe falls with far fewer litres. And the litres since
  the charge survive a restart: counted from zero again, the next shower
  looked like a meter losing pulses (14-15/12: two false "suspect" checks
  with 0 and 7 litres after updates, and the repair issue with them).
* **Outlet probe**: the outlet above 40 °C and steady (within 1.5 °C, never
  more than 0.5 °C below its highest reading, so a pipe cooling after a
  shower does not count) for minutes means water is flowing; even a slow
  tap gives 2 L/min. Far fewer litres counted in that time is suspect. The
  probe sits on the brass of the tank's outlet and warms by conduction while
  the tank heats, with no water flowing (30/11 04:56: 9.7 L expected, none
  counted, at the end of a night heating): an episode counts only if the
  outlet rose into it with the heater off, and not if the heater runs.

Two suspect checks within a day make the meter suspect: the model then
estimates the draws from the probe, and a repair issue is raised. A check
where the meter counts what it should clears it.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .tank import TankParams, TankSample

# Probe in the sheath: a drop this large within the window, without heating.
PROBE_DROP = 6.0  # °C
PROBE_WINDOW = timedelta(minutes=60)
# A heating this long after the cut-off is another heating, not its end.
REHEAT_AFTER = timedelta(minutes=10)
# Outlet probe: hot and steady this long means water is flowing at least at
# the minimum flow.
OUTLET_HOT = 40.0  # °C
OUTLET_STEADY = 1.5  # °C, spread of the readings while flowing
# A pipe cooling down without flow falls steadily (54 → 47 °C in ~10 min);
# while flowing the outlet does not fall below its highest reading by more
# than this (it may rise at the start).
OUTLET_MAX_FALL = 0.5  # °C
OUTLET_MIN_MINUTES = 4.0
OUTLET_MIN_FLOW = 2.0  # L/min, a slow tap
# Water flowing makes the outlet rise: at least this much within this long
# before the episode, with the heater off since the low reading.
OUTLET_RISE = 5.0  # °C
OUTLET_RISE_WINDOW = timedelta(minutes=5)
# Litres counted against the litres expected: below SUSPECT the check is
# suspect, from HEALTHY on the meter counts well.
SUSPECT_SHARE = 0.4
HEALTHY_SHARE = 0.7
# This many suspect checks within the window make the meter suspect.
SUSPECT_CHECKS = 2
SUSPECT_WINDOW = timedelta(hours=24)
# A meter jump beyond this is a reset or a glitch, not litres.
MAX_STEP_LITERS = 100.0


@dataclass(frozen=True, slots=True)
class Check:
    """One comparison of the meter with the probes."""

    time: datetime
    kind: str  # "sheath" or "outlet"
    expected_l: float  # litres at least
    counted_l: float  # litres the meter counted
    result: str  # "suspect", "healthy" or "unclear"

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "time": self.time.isoformat(),
            "kind": self.kind,
            "expected_l": round(self.expected_l, 1),
            "counted_l": round(self.counted_l, 1),
            "result": self.result,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Check:
        """Rebuild a check from :meth:`as_dict` output."""
        return cls(
            time=datetime.fromisoformat(data["time"]),
            kind=str(data["kind"]),
            expected_l=float(data["expected_l"]),
            counted_l=float(data["counted_l"]),
            result=str(data["result"]),
        )


def _result(counted: float, expected: float) -> str:
    if counted < SUSPECT_SHARE * expected:
        return "suspect"
    if counted >= HEALTHY_SHARE * expected:
        return "healthy"
    return "unclear"


class MeterCheck:
    """Compare the litres of the meter with what the probes show."""

    def __init__(self) -> None:
        """Start without checks."""
        self.suspect_since: datetime | None = None
        self.checks: list[Check] = []  # the last ones, oldest first
        # Runtime: meter readings, probe history, the outlet episode.
        self._volume: float | None = None
        self._liters_since_full = 0.0
        self._full: datetime | None = None
        self._full_checked = False
        # Restored from a store that did not keep the charge (before 0.23):
        # the litres since it are not known, so it is not checked.
        self._full_unknown = False
        self._probe: deque[tuple[datetime, float, bool]] = deque()
        self._episode: list[tuple[datetime, float]] = []
        self._episode_volume: float | None = None
        # Outlet readings of the last minutes, and when the heater last ran.
        self._recent: deque[tuple[datetime, float]] = deque()
        self._last_heating: datetime | None = None

    @property
    def suspect(self) -> bool:
        """Return True while the meter is taken as failing."""
        return self.suspect_since is not None

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def as_dict(self) -> dict[str, Any]:
        """Return the state that must survive a restart."""
        return {
            "suspect_since": self.suspect_since.isoformat()
            if self.suspect_since
            else None,
            "checks": [check.as_dict() for check in self.checks],
            "full": None if self._full is None else self._full.isoformat(),
            "full_checked": self._full_checked,
            "liters_since_full": round(self._liters_since_full, 2),
            "volume": self._volume,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MeterCheck:
        """Restore the state saved with :meth:`as_dict`."""
        check = cls()
        since = data.get("suspect_since")
        check.suspect_since = datetime.fromisoformat(since) if since else None
        check.checks = [Check.from_dict(item) for item in data.get("checks", [])]
        if "full_checked" in data:
            full = data.get("full")
            check._full = datetime.fromisoformat(full) if full else None
            check._full_checked = bool(data["full_checked"])
            check._liters_since_full = float(data.get("liters_since_full") or 0.0)
            volume = data.get("volume")
            check._volume = None if volume is None else float(volume)
        else:
            check._full_unknown = True
        return check

    def clear(self) -> None:
        """Forget the suspicion (the meter was repaired or its data invalidated)."""
        self.suspect_since = None
        self.checks = [check for check in self.checks if check.result != "suspect"]

    # ------------------------------------------------------------------
    # Observation
    # ------------------------------------------------------------------

    def observe(
        self,
        sample: TankSample,
        params: TankParams,
        last_calibration: datetime | None,
    ) -> None:
        """Take one sample with the meter configured."""
        now = sample.timestamp
        heating = sample.power is not None and sample.power > params.power_threshold_w
        added = 0.0
        volume = sample.hot_water_volume
        previous = self._volume
        if volume is not None:
            if (
                self._volume is not None
                and 0 <= volume - self._volume <= MAX_STEP_LITERS
            ):
                added = volume - self._volume
            self._volume = volume
        if self._full_unknown:
            self._full_unknown = False
            self._full = last_calibration
            self._full_checked = True
        if last_calibration != self._full:
            self._full = last_calibration  # a new full charge: count from it
            self._liters_since_full = 0.0
            self._full_checked = False
        else:
            self._liters_since_full += added
            if heating and self._full is not None and now - self._full > REHEAT_AFTER:
                # Heated again without reaching the cut-off: the tank is no
                # longer the full charge the litres are compared with.
                self._full_checked = True
        if not params.probe_at_top and sample.temperature is not None:
            self._check_sheath(now, sample.temperature, heating, params)
        if heating:
            self._last_heating = now
            self._episode = []  # conduction from the heating, not water
        if sample.outlet_configured:
            self._check_outlet(sample, previous, self._volume, heating)

    def _check_sheath(
        self, now: datetime, probe: float, heating: bool, params: TankParams
    ) -> None:
        self._probe.append((now, probe, heating))
        while self._probe and now - self._probe[0][0] > PROBE_WINDOW:
            self._probe.popleft()
        if self._full is None or self._full_checked:
            return
        if any(item[2] for item in self._probe):
            return  # heating in the window: the probe may be rising or mixing
        top = max(item[1] for item in self._probe)
        if top - probe < PROBE_DROP:
            return
        expected = params.probe_volume_below * params.volume_l
        self._full_checked = True
        self._record(
            Check(
                now,
                "sheath",
                expected,
                self._liters_since_full,
                _result(self._liters_since_full, expected),
            )
        )

    def _rose_without_heating(self, moment: datetime, value: float) -> bool:
        """The outlet rose into ``value`` lately, with the heater off since."""
        lows = [
            when
            for when, reading in self._recent
            if moment - when <= OUTLET_RISE_WINDOW and reading <= value - OUTLET_RISE
        ]
        if not lows:
            return False
        return self._last_heating is None or self._last_heating < min(lows)

    def _check_outlet(
        self,
        sample: TankSample,
        previous: float | None,
        volume: float | None,
        heating: bool = False,
    ) -> None:
        """Episodes of the outlet hot and steady; ``previous`` and ``volume``
        are the meter at the previous sample and now (used when the meter's
        own readings do not tell the litres at a moment)."""
        for moment, value in sorted(sample.outlet_readings):
            self._recent.append((moment, value))
            while self._recent and moment - self._recent[0][0] > OUTLET_RISE_WINDOW:
                self._recent.popleft()
            if heating:
                continue  # the brass warms with the tank: no episode
            episode = self._episode
            if episode:
                top = max(item[1] for item in episode)
                low = min(item[1] for item in episode)
                steady = (
                    max(top, value) - min(low, value) <= OUTLET_STEADY
                    and top - value <= OUTLET_MAX_FALL
                )
            else:
                steady = True
            if value >= OUTLET_HOT and steady and episode:
                episode.append((moment, value))
                continue
            if episode:
                self._close_episode(sample, volume)
            if value >= OUTLET_HOT and self._rose_without_heating(moment, value):
                self._episode = [(moment, value)]
                self._episode_volume = self._volume_at(sample, moment, previous)

    @staticmethod
    def _volume_at(
        sample: TankSample, moment: datetime, fallback: float | None
    ) -> float | None:
        """The meter reading at ``moment``: the meter's own readings if known."""
        before = [
            value for when, value in sorted(sample.meter_readings) if when <= moment
        ]
        return before[-1] if before else fallback

    def _close_episode(self, sample: TankSample, volume: float | None) -> None:
        episode, self._episode = self._episode, []
        if len(episode) < 2 or self._episode_volume is None:
            return
        minutes = (episode[-1][0] - episode[0][0]).total_seconds() / 60
        if minutes < OUTLET_MIN_MINUTES:
            return
        end = self._volume_at(sample, episode[-1][0], volume)
        if end is None:
            return
        counted = max(0.0, end - self._episode_volume)
        expected = OUTLET_MIN_FLOW * minutes
        self._record(
            Check(
                episode[-1][0], "outlet", expected, counted, _result(counted, expected)
            )
        )

    def _record(self, check: Check) -> None:
        self.checks.append(check)
        del self.checks[:-20]
        if check.result == "healthy":
            self.suspect_since = None
        elif check.result == "suspect" and self.suspect_since is None:
            recent = [
                item
                for item in self.checks
                if item.result == "suspect" and check.time - item.time <= SUSPECT_WINDOW
            ]
            if len(recent) >= SUSPECT_CHECKS:
                self.suspect_since = check.time
