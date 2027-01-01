"""Heating plan: dynamic programming over 15-minute slots.

The state is the stored energy above the mains water temperature,
``E = C · (T - T_mains)``, discretised in steps of 0.05 kWh between the
equivalent of 25 °C and the learned thermostat cut-off. In each slot the
plan chooses how much grid energy to put in (nothing, half or a whole slot
at the learned heater power) and whether to take the expected solar surplus
(diverter in automatic mode) or let it go to the grid, which pays more than
night heating costs when the injection price is high.

* Transition: ``E' = E + k_cap · (grid + solar) - k_cap · demand - losses(E)``,
  with the heat limited by the room left below the cut-off.
* Cost: ``grid · purchase price + solar · surplus value``; the energy left at
  the end is valued at the median night purchase price, so the plan does not
  empty the tank at the end of the horizon.
* Comfort (useful energy ``k_use · (E - E_comfort)``; in a stratified tank
  the useful litres of its layers above the comfort temperature, see
  :mod:`.profile`, with the hot layer's excess over the mean fading at rest
  along the horizon; the margin after recent shortages is added to every
  requirement):
  - outside appointment blocks, at the start of each slot with demand the
    useful energy must cover that demand plus the reserve, unless the demand
    expected until a cheaper slot (or one with surplus) is below the reserve:
    a stray small draw does not justify heating at an expensive hour, the
    tank may stay below comfort until the next cheap heating;
  - at the start of an appointment block it must cover the larger of the
    appointment minimum and the demand quantile of the whole block (never
    a sum of hourly quantiles); if that is above what a full tank gives
    (insufficient capacity), the target is a full tank;
  - inside a block the energy left after the draws of each slot must stay
    above the floor (plus the rescue margin when the block cannot be covered
    from its start: insufficient capacity, or a block in progress). With the
    tank followed in two layers (0.25.1) the litres are those of the layers,
    as the sensor of the water available counts them, and the floor is the
    energy the layers leave of no use.
    With the margin of the appointments bought only at a good price (an
    option, off by default) a block has a firm part, required as above, and
    a margin up to its whole requirement that is a preference: each kWh of
    it missing at the start of the block costs the share of past days that
    needed it times the mean purchase price of the block, so it is bought
    where it is worth it and never flags the plan at risk. Inside the block
    only the firm part is drawn from the plan.
    Heating inside a block is the rescue recharge, if enabled: in quarters
    of a slot, so it buys the energy missing plus the margin, not a full
    tank; heating earlier (cheaper, or with surplus) is chosen whenever it
    costs less, losses included.
  Comfort limits are soft (a large penalty per kWh missing), so a plan is
  always produced; any shortfall flags the plan at risk.
* Anti-legionella: optionally the tank must be at a target temperature at
  the start of one slot (a soft target that does not flag the plan at risk).
* Recalibration: optionally the tank must be full at the start of one slot
  (the same kind of soft target), so a heating can go on from there to the
  thermostat cut-off.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
import itertools
import math
from typing import Any

from .profile import (
    TOP_MIXING_TAU,
    cold_layer,
    uniform_mean_for,
    useful_liters as profile_useful_liters,
)
from .tank import WATER_HEAT_CAPACITY_KWH_PER_L_K

ENERGY_STEP_KWH = 0.05
MIN_PLAN_TEMPERATURE = 25.0
SHORTFALL_PENALTY = 50.0  # € per kWh of useful energy missing
TARGET_PENALTY = (
    5.0  # € per kWh below a block target (full tank) that is not a shortfall
)
RISK_TOLERANCE_KWH = 0.05
# Letting the expected surplus go to the grid must pay at least this much
# per kWh: the forecast is uncertain, and taking the surplus when it comes
# is safer than counting on it (or on the grid) later. Without it the plan
# would sell for the small loss difference of heating an hour later.
SELL_MARGIN = 0.03  # € per kWh of surplus let go
# The regulator stays in manual mode at most two hours in a row (safety of
# the controller): longer grid heating runs are split with a pause.
MAX_RUN_SLOTS = 8
MAX_SPLIT_ROUNDS = 16
GRID_FRACTIONS = (0.0, 0.5, 1.0)
# Inside a block (rescue recharge) the grid energy goes in quarters of a slot,
# so a rescue buys the energy missing, not a whole slot.
RESCUE_FRACTIONS = (0.0, 0.25, 0.5, 0.75, 1.0)
# A slot is "cheaper" than another when it is at least this much cheaper
# (€/kWh), or when it has an expected surplus of half a slot of heating.
CHEAPER_MARGIN = 0.005


@dataclass(frozen=True, slots=True)
class Block:
    """An appointment block inside the horizon (slot indices)."""

    id: str
    name: str
    first: int  # first slot of the block
    last: int  # slot after the block
    minimum_kwh: float  # appointment minimum, as draw energy
    demand_kwh: float  # demand quantile of the whole block, as draw energy
    # The margin only at a good price: the firm part of the requirement
    # (None: all of it is firm) and the share of past days that drew more.
    firm_kwh: float | None = None
    optional_weight: float = 0.0
    # Where the litres come from (for the entities; the plan ignores it).
    details: Any = field(default=None, compare=False)

    @property
    def required_kwh(self) -> float:
        """Draw energy the block asks for, to deliver without reheating."""
        return max(self.minimum_kwh, self.demand_kwh)

    @property
    def hard_kwh(self) -> float:
        """Draw energy the block must have: the firm part, or all of it."""
        if self.firm_kwh is None:
            return self.required_kwh
        return min(self.firm_kwh, self.required_kwh)


@dataclass(frozen=True, slots=True)
class PlanInput:
    """Everything the plan depends on."""

    start: datetime
    initial_temperature: float
    volume_l: float
    mains_temperature: float
    ambient_temperature: float
    comfort_temperature: float
    shower_temperature: float
    max_temperature: float  # learned thermostat cut-off
    heater_power_w: float
    capacity_factor: float
    usable_factor: float
    ua_w_per_k: float
    buy: Sequence[float]
    surplus_value: Sequence[float]
    demand_kwh: Sequence[float]  # per slot, draw energy (quantile of the mode)
    solar_kwh: Sequence[float] | None = None  # expected surplus per slot
    blocks: Sequence[Block] = ()
    reserve_kwh: float = 0.0  # useful energy always kept for unplanned taps
    terminal_price: float | None = None
    allow_grid: bool = True
    rescue: bool = True
    slot_minutes: int = 15
    # Slots where grid heating is not allowed (pauses between long runs).
    no_grid_slots: frozenset[int] = frozenset()
    # Anti-legionella: (slot, temperature) the tank must reach at that slot.
    legionella: tuple[int, float] | None = None
    # Recalibration: the slot at whose start the tank must be full.
    full_target: int | None = None
    # Slots already heated from the grid in a row before ``start``: the
    # two-hour limit counts them.
    initial_run_slots: int = 0
    # Stratified tank (0.16.4): the useful litres are those of the layers
    # above ``comfort_min_temperature``; the water at the top is now this
    # much above the mean (it fades at rest). ``comfort_temperature`` is then
    # the mains water (the energy floor).
    stratified: bool = False
    comfort_min_temperature: float | None = None
    top_excess: float = 0.0
    # Litres added to every requirement after recent shortages.
    margin_liters: float = 0.0
    # Time constant of the mixing of the hot layer at rest (h; None: the
    # initial value).
    mixing_tau_hours: float | None = None
    # Draw energy (kWh) a rescue adds over the draws of the next slot, when a
    # block cannot be covered from its start.
    rescue_margin_kwh: float = 0.0
    # Stratified tank (0.23): k_use by temperature of the top, as rising
    # (°C, k_use) points; a tepid tank gives a smaller share of what its
    # profile holds. Empty: ``usable_factor`` at every temperature.
    usable_curve: tuple[tuple[float, float], ...] = ()
    # Two layers (0.25.1; a probe in the sheath with a hot water meter):
    # litres of the cold layer now, under a hot one at the mean plus
    # ``top_excess``. None: the layers are not followed and the linear
    # profile is used. With them the plan counts the litres as the sensor of
    # the water available does: ``usable_factor_now`` is the k_use that
    # sensor uses now, ``usable_curve_measured`` the curve for a hot layer a
    # probe has measured, which it stays for ``hot_measured_hours``.
    cold_liters: float | None = None
    usable_factor_now: float | None = None
    usable_curve_measured: tuple[tuple[float, float], ...] = ()
    hot_measured_hours: float = 0.0

    @property
    def slots(self) -> int:
        """Return the number of slots of the horizon."""
        return len(self.buy)

    @property
    def capacity(self) -> float:
        """Return the heat capacity in kWh/K."""
        return self.volume_l * WATER_HEAT_CAPACITY_KWH_PER_L_K


@dataclass(frozen=True, slots=True)
class PlanSlot:
    """One slot of the plan."""

    start: datetime
    grid_kwh: float
    solar_kwh: float
    solar_allowed: bool  # False: let the surplus go to the grid
    demand_kwh: float
    temperature: float  # at the start of the slot
    useful_liters: float  # at the start of the slot
    cost: float
    rescue: bool
    block: str | None
    shortfall_kwh: float


@dataclass(frozen=True, slots=True)
class BlockResult:
    """How the plan arrives at an appointment block."""

    id: str
    name: str
    start: datetime
    required_temperature: float  # to cover the block without reheating
    predicted_temperature: float
    predicted_liters: float
    rescue_kwh: float
    rescue_cost: float
    shortfall_kwh: float
    # Shower litres of the block that do not fit in a full tank (0: it fits):
    # the plan arrives full and reheats between the draws.
    capacity_short_liters: float = 0.0
    required_liters: float = 0.0  # shower litres the block needs
    full_liters: float = 0.0  # shower litres a full tank gives at its start
    # The margin only at a good price (0 and None: the block has no margin
    # apart): the firm litres, the temperature that gives them, the litres of
    # margin the plan leaves out and why ("price": not worth their price;
    # "capacity": the tank is full).
    firm_liters: float = 0.0
    firm_temperature: float | None = None
    optional_left_liters: float = 0.0
    optional_reason: str | None = None
    details: Any = field(default=None, compare=False)

    @property
    def at_risk(self) -> bool:
        """Return True if the block cannot be covered, even with rescue."""
        return self.shortfall_kwh > RISK_TOLERANCE_KWH

    @property
    def insufficient_capacity(self) -> bool:
        """Return True if the block needs more than a full tank gives."""
        return self.capacity_short_liters > 0.5


@dataclass(frozen=True, slots=True)
class Risk:
    """A run of slots where the plan cannot keep the comfort limits."""

    start: datetime
    end: datetime
    kind: str  # "appointment" (inside a block) or "demand" (outside)
    block: str | None  # block name for an appointment
    shortfall_kwh: float  # useful energy missing


@dataclass(frozen=True, slots=True)
class Heating:
    """A run of consecutive slots heating from the grid."""

    start: datetime
    end: datetime
    energy_kwh: float
    cost: float
    rescue: bool


@dataclass(slots=True)
class Plan:
    """Result of the optimisation."""

    slots: list[PlanSlot]
    blocks: list[BlockResult] = field(default_factory=list)
    # Anti-legionella: when, the target and the temperature the plan reaches.
    legionella: tuple[datetime, float, float] | None = None

    @property
    def cost(self) -> float:
        """Return the cost of the energy the plan puts in."""
        return sum(slot.cost for slot in self.slots)

    @property
    def grid_kwh(self) -> float:
        """Return the grid energy of the plan."""
        return sum(slot.grid_kwh for slot in self.slots)

    @property
    def rescue_kwh(self) -> float:
        """Return the grid energy of rescue recharges."""
        return sum(slot.grid_kwh for slot in self.slots if slot.rescue)

    @property
    def rescue_cost(self) -> float:
        """Return the cost of rescue recharges."""
        return sum(slot.cost for slot in self.slots if slot.rescue)

    @property
    def shortfall_kwh(self) -> float:
        """Return the useful energy the plan cannot guarantee."""
        return sum(slot.shortfall_kwh for slot in self.slots)

    @property
    def at_risk(self) -> bool:
        """Return True if comfort cannot be guaranteed somewhere."""
        return self.shortfall_kwh > RISK_TOLERANCE_KWH

    def risks(self) -> list[Risk]:
        """Return why the plan is at risk: each run of slots with shortfall.

        A run outside appointment blocks is a "demand" risk (the forecast
        draws of the profile); one inside a block is an "appointment" risk.
        """
        names = {block.id: block.name for block in self.blocks}
        risks: list[Risk] = []
        current: list[PlanSlot] = []

        def close() -> None:
            total = sum(item.shortfall_kwh for item in current)
            if total > RISK_TOLERANCE_KWH:
                step = timedelta(minutes=15)
                if len(self.slots) > 1:
                    step = self.slots[1].start - self.slots[0].start
                block = current[0].block
                risks.append(
                    Risk(
                        start=current[0].start,
                        end=current[-1].start + step,
                        kind="appointment" if block else "demand",
                        block=names.get(block, block) if block else None,
                        shortfall_kwh=total,
                    )
                )
            current.clear()

        for slot in self.slots:
            if current and (slot.shortfall_kwh <= 0 or slot.block != current[0].block):
                close()
            if slot.shortfall_kwh > 0:
                current.append(slot)
        if current:
            close()
        return risks

    def heatings(self) -> list[Heating]:
        """Return the grid heating runs of the plan."""
        runs: list[Heating] = []
        current: list[PlanSlot] = []
        for slot in [*self.slots, None]:
            if slot is not None and slot.grid_kwh > 0:
                current.append(slot)
                continue
            if current:
                step = (
                    current[1].start - current[0].start
                    if len(current) > 1
                    else timedelta(minutes=15)
                )
                runs.append(
                    Heating(
                        start=current[0].start,
                        end=current[-1].start + step,
                        energy_kwh=sum(item.grid_kwh for item in current),
                        cost=sum(item.cost for item in current),
                        rescue=any(item.rescue for item in current),
                    )
                )
                current = []
        return runs

    def next_heating(self) -> Heating | None:
        """Return the first grid heating run of the plan."""
        runs = self.heatings()
        return runs[0] if runs else None


class _Model:
    """Precomputed quantities of the optimisation."""

    def __init__(self, data: PlanInput) -> None:
        self.data = data
        capacity = data.capacity
        self.capacity = capacity
        self.k_cap = data.capacity_factor
        self.k_use = data.usable_factor
        self.k_curve = tuple(sorted(data.usable_curve))
        self.k_curve_measured = tuple(sorted(data.usable_curve_measured))
        self.layered = (
            data.stratified
            and data.cold_liters is not None
            and data.shower_temperature > data.mains_temperature
        )
        plan_floor = capacity * (MIN_PLAN_TEMPERATURE - data.mains_temperature)
        # Two layers: a tank with a few hot litres left over cold water has
        # a mean below the floor of the plan's state; the state goes down to
        # a tank of mains water.
        self.e_floor = 0.0 if self.layered else plan_floor
        self.e_max = max(
            self.e_floor + ENERGY_STEP_KWH,
            capacity * (data.max_temperature - data.mains_temperature),
        )
        self.e_comfort = capacity * (data.comfort_temperature - data.mains_temperature)
        self.span = data.shower_temperature - data.mains_temperature
        self.liter_kwh = WATER_HEAT_CAPACITY_KWH_PER_L_K * max(self.span, 0.0)
        self.margin_kwh = data.margin_liters * self.liter_kwh
        self.stratified = data.stratified and self.span > 0
        self.comfort_min = (
            data.comfort_min_temperature
            if data.comfort_min_temperature is not None
            else data.comfort_temperature
        )
        tau_hours = data.mixing_tau_hours or TOP_MIXING_TAU.total_seconds() / 3600
        tau_slots = tau_hours * 60 / data.slot_minutes
        self.top_excess = [
            max(0.0, data.top_excess) * math.exp(-slot / tau_slots)
            for slot in range(max(data.slots, 1))
        ]
        self.states = math.ceil((self.e_max - self.e_floor) / ENERGY_STEP_KWH) + 1
        self.grid_slot_kwh = data.heater_power_w / 1000 * data.slot_minutes / 60
        self.hours = data.slot_minutes / 60
        slots = data.slots
        self.solar = list(data.solar_kwh or [0.0] * slots)
        self.demand = list(data.demand_kwh)
        # Block of each slot, block start slots, and the demand left in a
        # block from each slot (the block quantile spread like the profile).
        self.block_of: list[Block | None] = [None] * slots
        self.block_start: dict[int, Block] = {}
        self.remaining: list[float] = [0.0] * slots
        for block in data.blocks:
            first, last = max(0, block.first), min(slots, block.last)
            if first >= last:
                continue
            shape = self.demand[first:last]
            total = sum(shape)
            if total > 0:
                scaled = [value * block.hard_kwh / total for value in shape]
            else:
                scaled = [block.hard_kwh / (last - first)] * (last - first)
            self.demand[first:last] = scaled
            left = 0.0
            for index in range(last - 1, first - 1, -1):
                left += self.demand[index]
                self.remaining[index] = left
                self.block_of[index] = block
            if block.first >= 0:
                self.block_start[block.first] = block
        # Inside a block the draws come out of the stored energy down to this
        # floor: the comfort level, never below the floor of the plan's state
        # (25 °C; a stratified tank has the mains water as comfort level, and
        # a draw taken below the state floor would come back for free).
        self.block_floor = max(self.e_comfort, plan_floor)
        self.block_floors = [self.block_floor] * max(slots, 1)
        self.block_factors = [self.k_use] * max(slots, 1)
        self.cold_liters = 0.0
        self.rest_mean: list[float] = []
        self.measured_slots = 0
        # Draw energy a full tank gives inside a block.
        self.block_capacity = self.k_use * (self.e_max - self.block_floor)
        if self.layered:
            self.block_capacity = self.e_max - self._layer_floors()
        # Blocks that cannot be covered from their start (beyond a full tank,
        # or already in progress): their draws get the rescue margin.
        self.rescued: set[str] = {
            block.id
            for block in data.blocks
            if block.first < 0
            or self.block_target(block)[0] > self.e_max
            or block.hard_kwh + self.margin_kwh > self.block_capacity
        }
        # Mean purchase price of each block: what a kWh of its margin is
        # worth when it has to be bought inside it.
        self.block_price: dict[str, float] = {}
        for block in data.blocks:
            prices = data.buy[max(0, block.first) : min(slots, block.last)]
            self.block_price[block.id] = sum(prices) / len(prices) if prices else 0.0
        self.enforced = self._enforced_demand()
        self.terminal_price = (
            data.terminal_price
            if data.terminal_price is not None
            else (sorted(data.buy)[len(data.buy) // 2] if data.buy else 0.0)
        )

    def _layer_floors(self) -> float:
        """Set what the two layers say of every slot; return a full tank's floor.

        The tank as it is now, left alone: its mean falls with the losses
        and the hot layer keeps its excess over it, fading as the layers mix.
        Inside a block the draws take the hot water out (plug flow) and the
        energy falls by what they deliver. What is of no use is the energy
        of the cold layer (none when it is mains water) and the share of the
        rest that k_use leaves in the tank, instead of everything below a
        25 °C mean. For a block already running that is the tank of now with
        the k_use of the sensor of the water available, so the plan holds
        the litres the sensor publishes; for a later block, a full tank. A
        hot layer below the useful threshold keeps the floor of before.
        """
        data = self.data
        slots = max(data.slots, 1)
        self.cold_liters = min(max(data.cold_liters or 0.0, 0.0), data.volume_l)
        self.measured_slots = math.ceil(
            max(0.0, data.hot_measured_hours) * 60 / data.slot_minutes
        )
        energy = min(
            self.e_max,
            max(
                self.e_floor,
                self.capacity * (data.initial_temperature - data.mains_temperature),
            ),
        )
        now = self.k_use
        if data.usable_factor_now is not None and data.usable_factor_now > 0:
            now = min(self.k_use, data.usable_factor_now)
        running: list[float] = []  # the floor of a block under way, per slot
        for slot in range(slots):
            mean = self.temperature(energy)
            self.rest_mean.append(mean)
            hot = mean + self.top_excess[slot]
            liters, cold = cold_layer(
                data.volume_l, mean, hot, data.mains_temperature, self.cold_liters
            )
            if hot > self.comfort_min:
                useless = (
                    liters
                    * WATER_HEAT_CAPACITY_KWH_PER_L_K
                    * (cold - data.mains_temperature)
                    if cold <= self.comfort_min
                    else 0.0
                )
                running.append(max(0.0, useless) + (1 - now) * (energy - useless))
            else:
                running.append(self.block_floor)
            energy = max(
                self.e_floor,
                energy
                - data.ua_w_per_k
                * (mean - data.ambient_temperature)
                * self.hours
                / 1000,
            )
        full_floor = (1 - self.k_use) * self.e_max
        self.block_floors = [full_floor] * slots
        # The energy falls by what the draws deliver: no factor on it.
        self.block_factors = [1.0] * slots
        for block in data.blocks:
            if block.first < 0:
                last = max(0, min(slots, block.last))
                self.block_floors[:last] = running[:last]
        return full_floor

    def _enforced_demand(self) -> list[bool]:
        """Return, per slot, whether its demand must be covered (outside blocks).

        The demand of a slot (plus the reserve) is required only when the
        demand expected from it until a cheaper slot reaches the reserve:
        otherwise it is a stray small draw (e.g. a late tap at night) that
        does not justify heating at an expensive hour.
        """
        data = self.data
        slots = data.slots
        reserve = data.reserve_kwh
        if reserve <= 0:
            return [True] * slots
        half_slot = self.grid_slot_kwh / 2
        enforced = [True] * slots
        for slot in range(slots):
            if self.demand[slot] <= 0 or self.block_of[slot] is not None:
                continue
            price = data.buy[slot]
            total = 0.0
            for later in range(slot, slots):
                if later > slot and (
                    data.buy[later] <= price - CHEAPER_MARGIN
                    or self.solar[later] >= half_slot
                ):
                    break
                total += self.demand[later]
                if total >= reserve:
                    break
            enforced[slot] = total >= reserve
        return enforced

    def energy(self, index: int) -> float:
        return self.e_floor + index * ENERGY_STEP_KWH

    def temperature(self, energy: float) -> float:
        return self.data.mains_temperature + energy / self.capacity

    def useful_liters(self, energy: float, slot: int = 0) -> float:
        span = self.span
        if span <= 0:
            return 0.0
        if self.layered:
            return self._layered_liters(energy, slot)
        if self.stratified:
            mean = self.temperature(energy)
            excess = self.top_excess[min(max(slot, 0), len(self.top_excess) - 1)]
            data = self.data
            return self.k_at(mean + excess) * profile_useful_liters(
                data.volume_l,
                mean,
                mean + excess,
                data.mains_temperature,
                self.comfort_min,
                data.shower_temperature,
            )
        useful = max(0.0, self.k_use * (energy - self.e_comfort))
        return useful / (WATER_HEAT_CAPACITY_KWH_PER_L_K * span)

    def _layered_liters(self, energy: float, slot: int) -> float:
        """Useful litres of a tank in two layers with ``energy`` at ``slot``.

        Against the tank as it is now, left alone until that slot. With more
        energy it was heated: the element warms the cold layer until it
        meets the hot one, then all of it (at the first slot, with the energy
        of the tank, this is the count of the sensor of the water available).
        With less it was drawn: hot water left at the top at the temperature
        of its layer and mains water took its place at the bottom.
        """
        data = self.data
        index = min(max(slot, 0), len(self.rest_mean) - 1)
        mains = data.mains_temperature
        volume = data.volume_l
        mean = self.temperature(energy)
        rest = self.rest_mean[index]
        hot = rest + self.top_excess[index]
        if mean >= rest:
            top = max(mean, hot)
            cold_liters, cold = cold_layer(volume, mean, top, mains, self.cold_liters)
            hot_liters = volume - cold_liters
        else:
            top = hot
            cold_liters, cold = cold_layer(volume, rest, hot, mains, self.cold_liters)
            hot_liters = volume - cold_liters
            missing = (rest - mean) * volume  # litres times kelvin
            if hot > mains:
                taken = min(hot_liters, missing / (hot - mains))
                hot_liters -= taken
                missing -= taken * (hot - mains)
            if missing > 1e-9 and cold > mains:
                cold_liters = max(0.0, cold_liters - missing / (cold - mains))
        raw = 0.0
        if top > self.comfort_min:
            raw += hot_liters * (top - mains)
        if cold > self.comfort_min:
            raw += cold_liters * (cold - mains)
        # The hot layer a probe measured not long ago, or the tank heated
        # beyond it.
        measured = index < self.measured_slots and top >= hot
        return self.k_at(top, measured=measured) * max(0.0, raw) / self.span

    def k_at(self, top: float, *, measured: bool = False) -> float:
        """k_use with the top of the tank at ``top`` (the curve, interpolated)."""
        curve = self.k_curve
        if measured and self.layered:
            curve = self.k_curve_measured
        if not curve:
            return self.k_use
        if top <= curve[0][0]:
            return curve[0][1]
        for (low, k_low), (high, k_high) in itertools.pairwise(curve):
            if top <= high:
                return k_low + (k_high - k_low) * (top - low) / (high - low)
        return curve[-1][1]

    def energy_for(self, draw_kwh: float, slot: int) -> float:
        """Energy needed at a slot to deliver ``draw_kwh`` of useful water.

        Beyond a full tank: what a uniform tank would need (above ``e_max``).
        """
        if not self.stratified:
            return self.e_comfort + draw_kwh / self.k_use
        liters = draw_kwh / self.liter_kwh
        if liters <= 0:
            return self.e_floor
        if self.useful_liters(self.e_max, slot) < liters:
            data = self.data
            mean = uniform_mean_for(
                liters,
                volume_l=data.volume_l,
                mains=data.mains_temperature,
                threshold=self.comfort_min,
                shower=data.shower_temperature,
                usable_factor=self.k_use,
            )
            return max(
                self.e_max + ENERGY_STEP_KWH,
                self.capacity * (mean - data.mains_temperature),
            )
        low, high = self.e_floor, self.e_max
        if self.useful_liters(low, slot) >= liters:
            return low
        for _ in range(30):
            middle = (low + high) / 2
            if self.useful_liters(middle, slot) >= liters:
                high = middle
            else:
                low = middle
        return high

    def missing(self, draw_kwh: float, energy: float, slot: int) -> float:
        """Useful energy (draw kWh) missing at a slot to deliver ``draw_kwh``."""
        if not self.stratified:
            return max(0.0, self.e_comfort + draw_kwh / self.k_use - energy) * (
                self.k_use
            )
        have = self.useful_liters(energy, slot) * self.liter_kwh
        return max(0.0, draw_kwh - have)

    def block_target(self, block: Block) -> tuple[float, float]:
        """Return (energy needed, energy reachable target) at a block start."""
        needed = self.energy_for(block.hard_kwh + self.margin_kwh, max(block.first, 0))
        return needed, min(needed, self.e_max)

    def options(self, slot: int, energy: float) -> list[tuple[float, bool, bool]]:
        """Allowed (grid energy, take solar, is a rescue) choices of a slot."""
        data = self.data
        solar_choices = (True, False) if self.solar[slot] > 0 else (False,)
        grid_choices: list[tuple[float, bool]]
        if not data.allow_grid or slot in data.no_grid_slots:
            grid_choices = [(0.0, False)]
        elif self.block_of[slot] is None:
            grid_choices = [
                (fraction * self.grid_slot_kwh, False) for fraction in GRID_FRACTIONS
            ]
        elif not data.rescue:
            grid_choices = [(0.0, False)]
        else:
            # The rescue recharge: the cost decides how much, in quarters.
            grid_choices = [
                (fraction * self.grid_slot_kwh, fraction > 0)
                for fraction in RESCUE_FRACTIONS
            ]
        return [
            (grid, solar, rescue)
            for grid, rescue in grid_choices
            for solar in solar_choices
        ]

    def step(
        self, slot: int, energy: float, grid: float, take_solar: bool = True
    ) -> tuple[float, float, float, float, float]:
        """Return (next energy, effective grid, solar used, cost, shortfall)."""
        data = self.data
        room = max(0.0, (self.e_max - energy) / self.k_cap)
        grid = min(grid, room)
        solar = min(self.solar[slot], max(0.0, room - grid)) if take_solar else 0.0
        demand = self.demand[slot]
        temperature = self.temperature(energy)
        loss = (
            data.ua_w_per_k
            * (temperature - data.ambient_temperature)
            * self.hours
            / 1000
        )
        nxt = energy + self.k_cap * (grid + solar) - self.k_cap * demand - loss
        cost = grid * data.buy[slot] + solar * data.surplus_value[slot]
        if not take_solar:
            cost += SELL_MARGIN * min(self.solar[slot], max(0.0, room - grid))

        shortfall = 0.0
        block = self.block_of[slot]
        if slot in self.block_start:
            block_start = self.block_start[slot]
            needed, target = self.block_target(block_start)
            if needed <= self.e_max:
                # The block must be covered without reheating.
                shortfall += self.missing(
                    block_start.hard_kwh + self.margin_kwh, energy, slot
                )
            else:
                # More than a full tank: arrive full, the rescue does the rest.
                cost += TARGET_PENALTY * max(0.0, target - energy)
            if block_start.firm_kwh is not None and block_start.optional_weight > 0:
                # The margin is a preference: what is missing of it costs
                # what buying it inside the block would, as often as needed.
                cost += (
                    block_start.optional_weight
                    * self.block_price[block_start.id]
                    * self.missing(
                        block_start.required_kwh + self.margin_kwh, energy, slot
                    )
                )
        legionella = data.legionella
        if legionella is not None and slot == legionella[0]:
            target = min(
                self.e_max,
                self.capacity * (legionella[1] - data.mains_temperature),
            )
            cost += TARGET_PENALTY * max(0.0, target - energy)
        if data.full_target is not None and slot == data.full_target:
            cost += TARGET_PENALTY * max(0.0, self.e_max - energy)
        if block is not None:
            # Inside a block the draws come out of the stored energy (cold
            # water enters at the bottom): after the draws of this slot the
            # energy must stay above the floor, plus the rescue margin when
            # the block is not covered from its start. A rescue in this slot
            # or earlier counts.
            margin = data.rescue_margin_kwh if block.id in self.rescued else 0.0
            factor = self.block_factors[slot]
            floor = self.block_floors[slot] + margin / factor
            shortfall += max(0.0, floor - nxt) * factor
        elif demand > 0 and self.enforced[slot]:
            shortfall += self.missing(
                demand + data.reserve_kwh + self.margin_kwh, energy, slot
            )
        cost += SHORTFALL_PENALTY * shortfall
        nxt = min(self.e_max, max(self.e_floor, nxt))
        return nxt, grid, solar, cost, shortfall


def _interpolate(values: list[float], position: float) -> float:
    if position <= 0:
        return values[0]
    if position >= len(values) - 1:
        return values[-1]
    low = int(position)
    fraction = position - low
    return values[low] * (1 - fraction) + values[low + 1] * fraction


def optimise(data: PlanInput) -> Plan:
    """Return the cheapest plan that keeps the comfort limits.

    Grid heating runs longer than two hours are split with a pause of one
    slot, and the plan is computed again. The pause goes before the last two
    hours of the run, so the heating that does not fit moves ahead of it: a
    pause at the end would push the whole run one slot earlier and ask for
    another pause, round after round, until the last of the heating lands on
    whatever slots are left, however expensive (a peak hour before an evening
    appointment). Only a heating already under way, which cannot move, is
    paused two hours after it started.
    """
    plan = _optimise(data)
    for _ in range(MAX_SPLIT_ROUNDS):
        pauses = _run_pauses(plan, data.initial_run_slots)
        if not pauses - set(data.no_grid_slots):
            return plan
        data = replace(data, no_grid_slots=frozenset(data.no_grid_slots) | pauses)
        plan = _optimise(data)
    return plan


def _run_pauses(plan: Plan, initial_run_slots: int) -> set[int]:
    """Return the slots to forbid so that no grid heating run is too long."""
    pauses: set[int] = set()
    heating = [slot.grid_kwh > 0 for slot in plan.slots]
    index = 0
    while index < len(heating):
        if not heating[index]:
            index += 1
            continue
        end = index
        while end < len(heating) and heating[end]:
            end += 1
        under_way = initial_run_slots if index == 0 else 0
        if under_way:
            # It started before the plan: two hours from its start at most.
            if under_way + end > MAX_RUN_SLOTS:
                pauses.add(max(0, MAX_RUN_SLOTS - under_way))
        elif end - index > MAX_RUN_SLOTS:
            pauses.add(end - 1 - MAX_RUN_SLOTS)
        index = end
    return pauses


def _optimise(data: PlanInput) -> Plan:
    model = _Model(data)
    slots = data.slots
    states = model.states
    terminal = [
        -model.terminal_price * (model.energy(index) - model.e_floor) / model.k_cap
        for index in range(states)
    ]
    values: list[list[float]] = [[0.0] * states for _ in range(slots)] + [terminal]
    for slot in range(slots - 1, -1, -1):
        following = values[slot + 1]
        current = values[slot]
        for index in range(states):
            energy = model.energy(index)
            best = math.inf
            for grid, take_solar, _rescue in model.options(slot, energy):
                nxt, _, _, cost, _ = model.step(slot, energy, grid, take_solar)
                total = cost + _interpolate(
                    following, (nxt - model.e_floor) / ENERGY_STEP_KWH
                )
                if total < best:
                    best = total
            current[index] = best

    # Forward pass from the real state, choosing with the value function.
    energy = min(
        model.e_max,
        max(
            model.e_floor,
            model.capacity * (data.initial_temperature - data.mains_temperature),
        ),
    )
    plan_slots: list[PlanSlot] = []
    step = timedelta(minutes=data.slot_minutes)
    for slot in range(slots):
        following = values[slot + 1]
        best = None
        for grid, take_solar, rescue in model.options(slot, energy):
            result = model.step(slot, energy, grid, take_solar)
            total = result[3] + _interpolate(
                following, (result[0] - model.e_floor) / ENERGY_STEP_KWH
            )
            if best is None or total < best[0] - 1e-9:
                best = (total, take_solar, rescue, result)
        assert best is not None
        _, take_solar, rescue, (nxt, grid_used, solar_used, _cost, shortfall) = best
        block = model.block_of[slot]
        energy_cost = grid_used * data.buy[slot] + solar_used * data.surplus_value[slot]
        plan_slots.append(
            PlanSlot(
                start=data.start + step * slot,
                grid_kwh=grid_used,
                solar_kwh=solar_used,
                solar_allowed=take_solar or model.solar[slot] == 0,
                demand_kwh=model.demand[slot],
                temperature=model.temperature(energy),
                useful_liters=model.useful_liters(energy, slot),
                cost=energy_cost,
                rescue=rescue and grid_used > 0,
                block=block.id if block else None,
                shortfall_kwh=shortfall,
            )
        )
        energy = nxt

    results = []
    for block in data.blocks:
        first, last = max(0, block.first), min(slots, block.last)
        if first >= last:
            continue
        inside = plan_slots[first:last]
        needed, _target = model.block_target(block)
        required_liters = (
            (block.required_kwh + model.margin_kwh) / model.liter_kwh
            if (model.liter_kwh > 0)
            else 0.0
        )
        full_liters = (
            model.block_capacity / model.liter_kwh if model.liter_kwh > 0 else 0.0
        )
        hard_liters = (
            (block.hard_kwh + model.margin_kwh) / model.liter_kwh
            if (model.liter_kwh > 0)
            else 0.0
        )
        split = block.firm_kwh is not None
        predicted = plan_slots[first]
        left = (
            max(0.0, required_liters - max(predicted.useful_liters, hard_liters))
            if split
            else 0.0
        )
        reason = None
        if left > 0.5:
            full = model.temperature(model.e_max) - predicted.temperature < 0.5
            reason = "capacity" if full else "price"
        results.append(
            BlockResult(
                id=block.id,
                name=block.name,
                start=plan_slots[first].start,
                required_temperature=model.temperature(
                    model.energy_for(
                        block.required_kwh + model.margin_kwh, max(block.first, 0)
                    )
                )
                if split
                else model.temperature(needed),
                predicted_temperature=plan_slots[first].temperature,
                predicted_liters=plan_slots[first].useful_liters,
                rescue_kwh=sum(item.grid_kwh for item in inside if item.rescue),
                rescue_cost=sum(item.cost for item in inside if item.rescue),
                shortfall_kwh=sum(item.shortfall_kwh for item in inside),
                capacity_short_liters=max(0.0, hard_liters - full_liters)
                if block.first >= 0
                else 0.0,
                required_liters=required_liters,
                full_liters=full_liters,
                firm_liters=hard_liters if split else 0.0,
                firm_temperature=model.temperature(needed) if split else None,
                optional_left_liters=left,
                optional_reason=reason,
                details=block.details,
            )
        )
    legionella = None
    if data.legionella is not None and 0 <= data.legionella[0] < slots:
        index, target = data.legionella
        legionella = (plan_slots[index].start, target, plan_slots[index].temperature)
    return Plan(plan_slots, results, legionella)


def slot_index(start: datetime, moment: datetime, slot_minutes: int = 15) -> int:
    """Return the index of the slot containing ``moment``."""
    return math.floor((moment - start).total_seconds() / (slot_minutes * 60))
