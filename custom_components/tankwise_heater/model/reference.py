"""Reference thermostat: what the same water heater would cost left alone.

The saving TankWise reports is measured against a plain thermostat: the
same tank (volume, losses, element power, mains and room temperature) that
heats whenever its thermostat asks, at any hour and at any price, and
serves the same hot water. It is simulated next to the real heater, minute
by minute:

* The tank is a column of equal layers. A draw is plug flow: hot water
  leaves at the top and mains water comes in at the bottom. The element is
  at the bottom and its heat rises: a layer never stays warmer than the one
  above. Every layer loses heat to the room.
* The thermostat is in the lower third. It switches the element on when its
  layer falls below the setpoint minus the hysteresis, and off at the
  setpoint.
* The draws are the ones of the real heater, by the energy they delivered
  over the mains water: the reference tank gives the same energy with its
  own, hotter water. Water it could not give warm enough is not served: it
  is counted, never hidden.
* The energy is valued as the real one: at the purchase price from the
  grid, and at the surplus value for the part the surplus of the house
  would have covered (what the house exports now plus what the real heater
  takes from the sun now). Without an export sensor all of it is bought.

The tank starts full, and that first fill is not charged. While the home is
away both sides stand still: nothing is simulated and nothing is counted.
The minutes between two samples more than five minutes apart are counted
as minutes without data, and both sides are treated alike across them:

* With the integration running all along (the samples stalled) the real
  side counts what the meter says the heater took meanwhile, so the
  reference tank is simulated across the stretch too: its losses, its
  thermostat and the draws of the stretch, each at its time, valued with
  the same prices as the real energy of the stretch (the ones in force at
  its end).
* Across a restart nothing is invented: the real side counts nothing (the
  meter reading before it is not kept) and the reference tank is left as
  it was. Known limit: what the real heater took while Home Assistant was
  off is never counted, while the reference tank still reheats afterwards
  for the draws and the losses it is given, so a restart during a heating
  leaves the saving somewhat high.

The real energy and cost are accumulated here again, from the same moment,
so both sides of the comparison always cover the same time.

It is a simulation, with the limits of one: the saving is the whole system
(plan, surplus and prices together) against a thermostat that knows none
of it, not against a timer. This module is pure Python and must not import
Home Assistant.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from typing import Any

WATER_KWH_PER_L_K = 4186.0 / 3.6e6  # kWh to warm a litre one kelvin
DEFAULT_LAYERS = 20
# Longest interval simulated in one go; a longer one is a gap in the data.
MAX_STEP = timedelta(minutes=5)
# Inside an interval the tank is stepped this often at most.
SUBSTEP_SECONDS = 60.0
# Draws already taken from the reference tank are remembered by their start
# for this long (a slow draw is detected late, after others that started
# later); an older draw is never taken.
REMEMBERED_DRAWS = timedelta(days=3)


class ReferenceHeater:
    """A stratified tank with a plain thermostat."""

    def __init__(
        self, temperature: float, *, layers: int = DEFAULT_LAYERS, heating: bool = False
    ) -> None:
        """Start with the whole tank at ``temperature``."""
        # From the bottom (cold inlet, element) to the top (hot outlet).
        self.layers = [float(temperature)] * max(3, layers)
        self.heating = heating

    @property
    def sensor(self) -> float:
        """Return the temperature the thermostat reads (lower third)."""
        return self.layers[len(self.layers) // 3]

    @property
    def mean(self) -> float:
        """Return the mean temperature of the tank."""
        return sum(self.layers) / len(self.layers)

    def stored_kwh(self, volume_l: float, reference: float) -> float:
        """Return the heat of the tank above ``reference`` (kWh)."""
        return volume_l * WATER_KWH_PER_L_K * (self.mean - reference)

    def _settle(self) -> None:
        """Mix every layer warmer than the one above it (heat rises)."""
        layers = self.layers
        # Pool adjacent violators, from the bottom: (sum, count) blocks.
        blocks: list[list[float]] = []
        for value in layers:
            blocks.append([value, 1.0])
            while (
                len(blocks) > 1
                and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]
            ):
                total, count = blocks.pop()
                blocks[-1][0] += total
                blocks[-1][1] += count
        index = 0
        for total, count in blocks:
            for _ in range(int(count)):
                layers[index] = total / count
                index += 1

    def step(
        self,
        seconds: float,
        *,
        volume_l: float,
        power_w: float,
        ua_w_per_k: float,
        ambient: float,
        setpoint: float,
        hysteresis: float,
    ) -> float:
        """Advance the tank; return the energy the element took (kWh)."""
        if seconds <= 0 or volume_l <= 0:
            return 0.0
        layers = self.layers
        capacity = volume_l / len(layers) * WATER_KWH_PER_L_K  # kWh/K a layer
        hours = seconds / 3600
        if self.sensor < setpoint - hysteresis:
            self.heating = True
        elif self.sensor >= setpoint:
            self.heating = False
        energy = 0.0
        if self.heating and power_w > 0:
            energy = power_w / 1000 * hours
            layers[0] += energy / capacity
            self._settle()
            if self.sensor >= setpoint:
                self.heating = False
        loss = ua_w_per_k / len(layers) / 1000 * hours / capacity
        for index, value in enumerate(layers):
            layers[index] = value - loss * (value - ambient)
        return energy

    def draw(
        self, energy_kwh: float, *, volume_l: float, mains: float, minimum: float
    ) -> float:
        """Take hot water worth ``energy_kwh`` over the mains; return the rest.

        The rest is what could not be served: the water at the top was
        colder than ``minimum``.
        """
        layers = self.layers
        layer_l = volume_l / len(layers)
        left = energy_kwh
        while left > 1e-9:
            top = layers[-1]
            if top < minimum or top <= mains:
                break
            # At most one layer at a time: exact plug flow.
            liters = min(layer_l, left / (WATER_KWH_PER_L_K * (top - mains)))
            share = liters / layer_l
            for index in range(len(layers) - 1, 0, -1):
                layers[index] += share * (layers[index - 1] - layers[index])
            layers[0] += share * (mains - layers[0])
            left -= liters * WATER_KWH_PER_L_K * (top - mains)
        return max(0.0, left)

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "layers": [round(value, 3) for value in self.layers],
            "heating": self.heating,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ReferenceHeater:
        """Rebuild from :meth:`as_dict` output."""
        layers = [float(value) for value in data["layers"]]
        if len(layers) < 3:
            raise ValueError("reference heater without layers")
        heater = cls(layers[0], layers=len(layers), heating=bool(data.get("heating")))
        heater.layers = layers
        return heater


@dataclass(slots=True)
class Comparison:
    """Both sides over one period, from the same moment."""

    since: datetime | None = None
    reference_cost: float = 0.0
    reference_kwh: float = 0.0
    real_cost: float = 0.0
    real_kwh: float = 0.0
    unserved_kwh: float = 0.0
    gap_minutes: float = 0.0

    @property
    def savings(self) -> float:
        """Return what TankWise saved: positive if it spent less."""
        return self.reference_cost - self.real_cost

    @property
    def percentage(self) -> float | None:
        """Return the saving as a share of the reference cost (%)."""
        if self.reference_cost <= 0:
            return None
        return 100 * self.savings / self.reference_cost

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "since": None if self.since is None else self.since.isoformat(),
            "reference_cost": round(self.reference_cost, 5),
            "reference_kwh": round(self.reference_kwh, 5),
            "real_cost": round(self.real_cost, 5),
            "real_kwh": round(self.real_kwh, 5),
            "unserved_kwh": round(self.unserved_kwh, 5),
            "gap_minutes": round(self.gap_minutes, 2),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Comparison:
        """Rebuild from :meth:`as_dict` output."""
        since = data.get("since")
        return cls(
            since=datetime.fromisoformat(since) if since else None,
            **{
                key: float(data.get(key, 0.0))
                for key in cls.__dataclass_fields__
                if key != "since"
            },
        )


@dataclass(slots=True)
class Reference:
    """The reference heater and the comparison of today, the month and all."""

    tz: tzinfo
    layers: int = DEFAULT_LAYERS
    heater: ReferenceHeater | None = None
    day: date | None = None
    month: tuple[int, int] | None = None
    today: Comparison = field(default_factory=Comparison)
    this_month: Comparison = field(default_factory=Comparison)
    total: Comparison = field(default_factory=Comparison)
    last_update: datetime | None = None
    # Draws before this moment are before the comparison; and the starts of
    # the ones already taken from the reference tank (or let go while away).
    draws_from: datetime | None = None
    taken: list[datetime] = field(default_factory=list)
    # What it was last run with (shown next to the result).
    setpoint: float | None = None
    hysteresis: float | None = None
    # Rebuilt from the store and not updated since (not saved): a long
    # interval before the first sample is then a restart, not a stall.
    resumed: bool = False

    def _roll(self, moment: datetime) -> None:
        local = moment.astimezone(self.tz).date()
        if self.total.since is None:
            self.total.since = moment
        if self.day != local:
            self.day = local
            self.today = Comparison(since=moment)
        if self.month != (local.year, local.month):
            self.month = (local.year, local.month)
            self.this_month = Comparison(since=moment)

    def _add(self, **values: float) -> None:
        for comparison in (self.today, self.this_month, self.total):
            for key, value in values.items():
                setattr(comparison, key, getattr(comparison, key) + value)

    def update(
        self,
        now: datetime,
        *,
        volume_l: float,
        power_w: float,
        ua_w_per_k: float,
        mains: float,
        ambient: float,
        setpoint: float,
        hysteresis: float,
        minimum: float,
        real_kwh: float,
        real_cost: float,
        draws: list[tuple[datetime, float]],
        buy_price: float | None,
        surplus_value: float,
        surplus_w: float | None,
        away: bool,
    ) -> None:
        """Advance both sides to ``now``.

        ``real_kwh`` / ``real_cost``: what the real heater took since the
        last update, as the cost accounting values it. ``draws``: the known
        draws as (start, energy delivered over the mains). ``surplus_w``:
        the surplus the house has now that a heater could take (the export
        plus what the real heater takes from the sun); None: no export
        sensor, everything is bought. ``away``: the home is away.
        """
        self._roll(now)
        self.setpoint, self.hysteresis = setpoint, hysteresis
        if self.heater is None or len(self.heater.layers) != max(3, self.layers):
            # Full, and the first fill is not charged.
            self.heater = ReferenceHeater(setpoint, layers=self.layers)
        last, self.last_update = self.last_update, now
        resumed, self.resumed = self.resumed, False
        if last is None or self.draws_from is None:
            # The first sample: the draws so far are before the comparison.
            self.draws_from = now
            return
        elapsed = now - last
        oldest = max(self.draws_from, now - REMEMBERED_DRAWS)
        new = sorted(
            (start, energy)
            for start, energy in draws
            if start >= oldest and start not in self.taken
        )
        self.taken = [start for start in self.taken if start >= oldest]
        self.taken += [start for start, _ in new]
        if away or elapsed <= timedelta(0):
            # Both sides stand still; draws seen meanwhile are not taken.
            return
        self._add(real_kwh=max(0.0, real_kwh), real_cost=max(0.0, real_cost))
        # The draws are taken at once, before the interval is simulated;
        # across a stall, each at its time in it.
        pending = [(0.0, energy) for _, energy in new]
        if elapsed > MAX_STEP:
            self._add(gap_minutes=elapsed.total_seconds() / 60)
            if resumed:
                # A restart: nothing is invented for the time not seen.
                elapsed = timedelta(0)
            else:
                # A stall: the real side counted the stretch, so does this.
                pending = [
                    (max(0.0, (start - last).total_seconds()), energy)
                    for start, energy in new
                ]
        heater = self.heater

        def take(until: float | None) -> None:
            while pending and (until is None or pending[0][0] <= until):
                _, wanted = pending.pop(0)
                if wanted > 0:
                    unserved = heater.draw(
                        wanted, volume_l=volume_l, mains=mains, minimum=minimum
                    )
                    self._add(unserved_kwh=unserved)

        seconds = elapsed.total_seconds()
        done = 0.0
        energy = 0.0
        while seconds > 1e-6:
            take(done)
            step = min(SUBSTEP_SECONDS, seconds)
            seconds -= step
            done += step
            energy += heater.step(
                step,
                volume_l=volume_l,
                power_w=power_w,
                ua_w_per_k=ua_w_per_k,
                ambient=ambient,
                setpoint=setpoint,
                hysteresis=hysteresis,
            )
        take(None)
        if energy <= 0:
            return
        covered = 0.0
        if surplus_w is not None and surplus_w > 0:
            covered = min(energy, surplus_w / 1000 * elapsed.total_seconds() / 3600)
        cost = covered * max(0.0, surplus_value) + (energy - covered) * max(
            0.0, buy_price or 0.0
        )
        self._add(reference_kwh=energy, reference_cost=cost)

    def current(self, moment: datetime) -> tuple[Comparison, Comparison, Comparison]:
        """Return the comparison of today, this month and since the start."""
        self._roll(moment)
        return self.today, self.this_month, self.total

    def as_dict(self) -> dict[str, Any]:
        """Return the persistent state."""
        return {
            "heater": None if self.heater is None else self.heater.as_dict(),
            "day": None if self.day is None else self.day.isoformat(),
            "month": None if self.month is None else list(self.month),
            "today": self.today.as_dict(),
            "this_month": self.this_month.as_dict(),
            "total": self.total.as_dict(),
            "last_update": None
            if self.last_update is None
            else self.last_update.isoformat(),
            "draws_from": None
            if self.draws_from is None
            else self.draws_from.isoformat(),
            "taken": [start.isoformat() for start in self.taken],
            "setpoint": self.setpoint,
            "hysteresis": self.hysteresis,
        }

    @classmethod
    def from_dict(
        cls, data: dict[str, Any], tz: tzinfo, layers: int = DEFAULT_LAYERS
    ) -> Reference:
        """Rebuild from :meth:`as_dict` output."""
        try:
            heater = data.get("heater")
            day, month = data.get("day"), data.get("month")
            last_update, draws_from = data.get("last_update"), data.get("draws_from")
            setpoint, hysteresis = data.get("setpoint"), data.get("hysteresis")
            return cls(
                tz=tz,
                layers=layers,
                resumed=True,
                heater=ReferenceHeater.from_dict(heater) if heater else None,
                day=date.fromisoformat(day) if day else None,
                month=(int(month[0]), int(month[1])) if month else None,
                today=Comparison.from_dict(data.get("today") or {}),
                this_month=Comparison.from_dict(data.get("this_month") or {}),
                total=Comparison.from_dict(data.get("total") or {}),
                last_update=datetime.fromisoformat(last_update)
                if last_update
                else None,
                draws_from=datetime.fromisoformat(draws_from) if draws_from else None,
                taken=[
                    datetime.fromisoformat(start) for start in data.get("taken", [])
                ],
                setpoint=None if setpoint is None else float(setpoint),
                hysteresis=None if hysteresis is None else float(hysteresis),
            )
        except (KeyError, TypeError, IndexError) as err:
            raise ValueError(f"invalid reference state: {err}") from err
