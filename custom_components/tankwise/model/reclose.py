"""Reclose margin of the thermostat: how far below its cut-off it closes again.

After a cut-off the thermostat stays open until the water around it has cooled
by its differential. TankWise does not see the thermostat, only the element:
when it draws power again, the thermostat has closed. That moment only says
where the thermostat closes if heat was on offer before it (the regulator was
asking for power, the plan wanted the surplus or was heating from the grid)
while the element drew none: otherwise the element simply started when power
came, some time after the thermostat had closed. A draw between the cut-off and
the reclose brings cold water to the thermostat, so the drop is not its own
either.

The margin is the median of the last drops observed, measured from the learned
cut-off temperature to the temperature of the model at the reclose.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median
from typing import Any

# Until a reclose is observed (°C).
INITIAL_MARGIN = 3.0
MIN_MARGIN = 1.5
MAX_MARGIN = 8.0
# The margin is the median of this many drops, the last ones.
MAX_SAMPLES = 10
# The element is heating above this power (W): the thermostat is closed.
HEATING_W = 50.0
# Heat must have been on offer, with the element drawing none, for this long
# before the reclose: the thermostat was open until then.
OFFER_LEAD = timedelta(minutes=5)

# Why a reclose was not used.
REJECTED_DRAW = "draw"
REJECTED_NOT_OFFERED = "not_offered"
REJECTED_MAINTENANCE = "maintenance"
REJECTED_NO_TEMPERATURE = "no_temperature"
REJECTED_ABOVE_CUTOFF = "above_cutoff"


class RecloseLearner:
    """Learn the reclose margin from the cut-offs and the element's power."""

    def __init__(self) -> None:
        self._samples: list[tuple[datetime, float]] = []
        self.last_rejection: str | None = None
        # The cut-off being followed, until the element draws power again.
        # Not saved: a cut-off before a restart is not followed after it.
        self._seen: datetime | None = None
        self._watched = False
        self._open = False
        self._draw = False
        self._maintenance = False
        self._offered_since: datetime | None = None

    @property
    def samples(self) -> tuple[float, ...]:
        """Drops of the last recloses used (°C), oldest first."""
        return tuple(value for _, value in self._samples)

    @property
    def last_reclose(self) -> datetime | None:
        """When the last reclose used was observed."""
        return self._samples[-1][0] if self._samples else None

    @property
    def margin(self) -> float:
        """The reclose margin (°C): the median drop, within its bounds."""
        if not self._samples:
            return INITIAL_MARGIN
        return min(max(median(self.samples), MIN_MARGIN), MAX_MARGIN)

    def update(
        self,
        now: datetime,
        *,
        power: float | None,
        temperature: float | None,
        cutoff_temperature: float,
        last_cutoff: datetime | None,
        offered: bool,
        drawing: bool,
        maintenance: bool = False,
    ) -> float | None:
        """Follow one reading; return the drop learned from a reclose, if any.

        ``last_cutoff`` is when the model last saw the thermostat cut,
        ``offered`` whether heat is on offer now, ``drawing`` whether hot
        water is being drawn.
        """
        seen = self._seen
        new = last_cutoff is not None and (seen is None or last_cutoff > seen)
        self._seen = last_cutoff
        if not self._watched:
            # The first reading: a cut-off from before is not followed.
            self._watched = True
            return None
        if new:
            self._open = True
            self._draw = self._maintenance = False
            self._offered_since = None
        if not self._open:
            return None
        self._draw = self._draw or drawing
        self._maintenance = self._maintenance or maintenance
        if power is None:
            # Not known whether it heats: the offer starts counting again.
            self._offered_since = None
            return None
        if power <= HEATING_W or new:
            if not offered:
                self._offered_since = None
            elif self._offered_since is None:
                self._offered_since = now
            return None
        # The element draws power again: the thermostat has closed.
        self._open = False
        offered_since = self._offered_since
        if self._maintenance:
            self.last_rejection = REJECTED_MAINTENANCE
        elif self._draw:
            self.last_rejection = REJECTED_DRAW
        elif offered_since is None or now - offered_since < OFFER_LEAD:
            self.last_rejection = REJECTED_NOT_OFFERED
        elif temperature is None:
            self.last_rejection = REJECTED_NO_TEMPERATURE
        elif (drop := cutoff_temperature - temperature) <= 0:
            self.last_rejection = REJECTED_ABOVE_CUTOFF
        else:
            self._samples.append((now, drop))
            del self._samples[:-MAX_SAMPLES]
            return drop
        return None

    def reset(self) -> None:
        """Forget the drops learned (a new water heater)."""
        self._samples.clear()
        self.last_rejection = None
        self._open = False

    def as_dict(self) -> dict[str, Any]:
        """Serialise what was learned."""
        return {
            "samples": [[moment.isoformat(), value] for moment, value in self._samples],
            "last_rejection": self.last_rejection,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RecloseLearner:
        """Restore what was learned; raise ValueError if it is not readable."""
        learner = cls()
        try:
            learner._samples = [
                (datetime.fromisoformat(moment), float(value))
                for moment, value in data.get("samples", [])
            ][-MAX_SAMPLES:]
        except (AttributeError, TypeError, ValueError) as err:
            raise ValueError(f"reclose samples not readable: {err}") from err
        rejection = data.get("last_rejection")
        learner.last_rejection = rejection if isinstance(rejection, str) else None
        return learner
