# TankWise architecture

This document explains how TankWise decides when and how much to heat an
electric water heater. It is meant for contributors and for users who want
to understand a decision. The README covers installation, configuration and
entities.

## Overview

```
inputs (probe, power, energy, regulator, prices, forecast, occupancy)
   │
   ▼  every 60 s
coordinator ──► tank model ──► draws ──► demand profile ──► forecast
   │                                                            │
   │                          prices + solar surplus ───────────┤
   │                                                            ▼
   │                                              optimiser (36 h, 15 min)
   │                                                            │
   └──────────────► controller (orders + safeties) ◄────── plan ┘
```

| Module | Role |
|--------|------|
| `coordinator.py` | Reads and normalises the inputs every 60 s, runs the models, persists what is learned |
| `model/tank.py` | Thermal model: stored energy, losses, heater power, thermostat cut-off, draw detection |
| `model/demand.py` | Usage profile per day type and its quantile forecast |
| `model/appointments.py` | Hot water appointments: litres needed and required temperature |
| `model/prices.py` | Purchase price and value of the surplus per 15-minute slot |
| `model/solar.py` | Expected solar surplus from the production forecast |
| `model/forecast_correction.py` | Correction of the solar forecast with the real production, and when a deviation asks for a new plan |
| `model/optimizer.py` | Dynamic programming over the 36-hour horizon |
| `model/control.py` | Controller state machine: orders, safeties, degraded rule, boost |
| `model/legionella.py` | Anti-legionella tracking and scheduling, the policy while away and the time of the return cycle |
| `model/away.py` | Absences (occupancy off or holiday mode) and the pending return cycle |
| `bootstrap.py` | Rebuilds the models from the recorder history |
| `planner.py`, `controller.py` | Home Assistant glue: prices, forecast, logbook, service calls, repairs |

Everything under `model/` is pure Python (no Home Assistant import), so it can
be tested in isolation and replayed over exported history (`tests/simulation`).

## Tank model

The tank is modelled as an equivalent fully mixed volume tracked by an energy
balance, one sample per minute:

- **Energy**: `E = C · (T − T_mains)`, with `C = V · 0.001163` kWh/K.
- **Heat in**: increments of the energy meter (or the integral of the power).
  Only a fraction `k_cap` (effective capacity factor, learned) shows up at the
  probe.
- **Probe position** (`TankParams.probe_at_top`, option *Probe position*).
  At the top the probe sees the water leaving. In the thermostat's sheath
  (low, next to the element, where the cold water arrives) it stays hot for
  the first litres of a draw and falls quickly when the cold front reaches it
  (24/11: 68.5 → 66 °C for the first 30 L, then down to 32 °C by 65 L, with
  some 55 L at 40 °C still available at the top). With the sheath:
  - a shortage is not the probe below comfort but the model with no useful
    energy left (`_is_shortage`), and `k_use` is not learned from the probe
    crossing the comfort temperature;
  - the estimated outlet temperature is the hot layer (`_hot`): set at a full
    charge, lowered by the losses, raised by heating (never below the model),
    not lowered by draws;
  - with a hot water meter, a draw leaves at the hot layer's temperature, and
    the probe does not correct the metered balance between full charges;
  - a partial heating (the sun, without reaching the cut-off) puts its
    metered energy into the whole tank (the mean rises `k_cap · E / C`): the
    element heats the cold water at the bottom, which cannot rise through
    water hotter than itself, so the hot layer only follows once the mean
    passes it, and the useful litres follow the energy meanwhile;
  - the probe bounds the model from below, at every sample: with a stably
    stratified tank the water above the probe is at least at its
    temperature and the water below it at least at the mains temperature,
    so the mean is at least `p · T_mains + (1 − p) · T_probe` (`p`: the
    *Volume below the probe* parameter, 30 %), and the hot layer at least
    the probe. Not the probe itself: the cold water fills the bottom below
    the sheath first (24/11: the probe stayed at 68 °C for the first 30 L
    while the mean fell to 60 °C). A model below the bound lost energy the
    tank did not (draws counted at the temperature of a hot layer that was
    running out) and is raised to it;
  - `k_use` cannot be learned from the probe: until it is (an outlet
    temperature sensor would), the *Default useful litres factor* parameter
    (0.85) is used. With the probe at the top the default stays 1.0.
    `tankwise_heater.reset_usable_factor` forgets the learned one.
  - An outlet probe is calibrated before it is used: after each cut-off the
    tank is full at a known temperature (cooled by the modelled losses), and
    the plateau of the outlet in the first long draw (10 L or more, no
    heating between the cut-off and the draw, at most 10 L drawn before)
    gives `gain = (reading − T_room) / (T_tank − T_room)`. From two samples
    the readings are corrected, `T = T_room + (reading − T_room) / gain`;
    before that the model works as without an outlet probe.
    `tankwise_heater.reset_outlet_calibration` (the probe moved or replaced) forgets
    the samples and stores the reset time: readings and draws before it are
    never used again, not even by a history import (seeded with the running
    calibration; the merge drops imported samples older than the reset). With
    `immersion: true` the gain is 1.0 at once; samples are still learned, and
    `immersion_mismatch` is raised when their median strays from 1.0 by more
    than 5 % (two samples or more). The meter check
    counts an outlet episode only if the outlet rose into it with the heater
    off (the brass warms by conduction while the tank heats).
  - With an outlet probe (0.16.4), each draw counts the shower litres it
    served above the useful threshold (the comfort temperature for a mixed
    tank; settled readings only: the pipe's
    standing water is skipped) and compares them with the useful litres of
    the profile when it started (`k_use` = 1). If the outlet fell below
    comfort (2 L in a row after reaching it) or never reached it, that is an
    exact sample; otherwise a lower bound (the second highest of the last 10
    raises `k_use`). Draws under 3 L, while heating, estimated or in a
    maintenance window teach nothing, nor a profile holding under 5 L.
    Exact samples are used from the third on (the default until then).
    Samples of the former basis (`outlet_usable_basis` missing) are dropped.
  - Margin after shortages (0.16.4, `TankModel.margin_state`): a shortage
    session (shortages within 3 h) adds 10 L to every requirement of the
    plan and 2 °C to the temperature its useful layers must reach (the
    appointments and the boost too), up to 30 L and 6 °C; three draws of 10 L or more in a row without a shortage
    take 10 L back.
  The stratification ratio stays an empirical indicator (probe drop against
  the metered energy): with the probe in the sheath it is far from linear
  (small draws barely move it, larger ones more than a mixed tank), so it is
  only used to tell a stratified tank.
- **Losses**: `P = UA · (T − T_ambient)`. `UA` is learned by recursive least
  squares from the slope (Theil–Sen) of the probe over rest windows of two to
  four hours: no heating, no draw, no meter activity. A window ended by a draw
  drops its last hour (slow draws are detected an hour late), and once `UA` is
  learned a window implying less than half or more than 1.8 times the current
  value is rejected: a slow draw cannot be told apart from losses inside one
  window. With the probe in the thermostat sheath (low in the tank) the night
  after a shower is not a rest window: the cold water around the sheath warms
  from the hot layer for hours and the probe rises (`rising`); usable windows
  come after a heating, with no draw since. The windows not used are counted
  by reason (`rising`, `low_excess`, `scatter`, `implausible`, `short`) in
  the model status sensor and the diagnostics.
- **Losses by energy balance**: between two consecutive thermostat cut-offs
  (a full tank at both ends), with a hot water meter and an outlet probe,
  `losses = heater energy − metered draws − change of the stored energy`,
  the draws being litres × (outlet − mains), and
  `UA = losses / ∫(T_mean − T_ambient) dt`. An interval is used only if it
  lasts 12 hours or more and the meter and the outlet probe were valid all
  along: no gap of the probe or the power, no maintenance window, no meter
  invalidated by hand nor found losing litres, no estimated draw, the outlet
  probe calibrated (its corrected readings). Litres without an outlet
  reading are counted at the model's outlet temperature: ±10 °C random per
  draw (root of the sum of squares) and ±3 °C systematic on their total,
  added in quadrature, must add at most 0.15 W/K to UA, and they must be at
  most 20 % of the litres. Each sample keeps both parts of its uncertainty. The history import starts from the running
  calibration of the outlet probe. With the probe at the top
  each sample is one more observation for the least squares; with the probe
  in the sheath the median of the samples is UA from the first one on (the
  rest windows are then only counted). The intervals not used are counted
  by reason in the diagnostics.
- **Status**: `uncertain` until a heating reaches the thermostat cut-off
  (never calibrated, or readings missing for more than 30 minutes), then
  `learning` until three rest windows, or one energy balance between
  cut-offs, have measured the losses, then
  `calibrated`. The status sensor says why (`reason`) and what is missing.
- **Thermostat cut-off**: the regulator asks for power and the element draws
  none for three minutes. The regulator state is captured at the instant the
  power falls, from state change events, because an external order may switch
  it off seconds later. The cut-off temperature is the median of the last 20
  from 3 samples; with 2 within 1 °C, their mean; before, the configured
  one. It never exceeds `temperature_ceiling` (the highest cut-off observed,
  or the configured one, or the highest probe reading while the element
  still drew power, + 1 °C), which also bounds the model; the plan's maximum
  is the cut-off. The sample is the highest probe reading (of two
  consecutive readings, the lower) from the drop to the confirmation; a
  history import recomputes the samples it finds again (same time within
  2 minutes) and they replace the stored ones. A maintenance window only due
  to a non valid hot water meter does not stop the cut-off learning.
- **Cut-off calibration** (`controller.py`): when the plan ends a grid
  heating with the model within 0.5 °C of the cut-off and no cut-off was
  seen for `cutoff_calibration_days` (7; 0 = never), the heating goes on
  until the thermostat cuts (the controller's cut-off safety ends it), for
  2 hours at most.
  A drop is discarded when the regulator, or its own power supply, stopped
  the element. Before the drop (from one minute before to the drop itself)
  its mode, output and manual mode must show it was asking for power: a mode
  that does not heat, an output at 0 %, the manual mode or the output
  stopping just before (`REGULATOR_FALLING_WINDOW`: down to 10 % or by
  `REGULATOR_FALL_STEP` points; a regulator modulating in Auto moves a few
  points and cannot stop the element) discard it, and so do unavailability
  and restarts (uptime lower, new restart reason). After the drop only
  unavailability or a restart discard it, up to
  `REGULATOR_UNAVAILABLE_AFTER` (3 min): its entities are reported
  unavailable up to about two minutes after a power cut, and the cut-off is
  only confirmed after three. A mode or output change after the drop is a
  consequence of the cut-off (an automation, SolarSplit taking the surplus
  elsewhere). The exception is the output reported at rest (or the manual
  mode off) within `REGULATOR_STOP_AFTER` (60 s) of the drop: the regulator's
  state reaches Home Assistant a few seconds after the power, so that is its
  own stop arriving late (a cloud), unless it asked for more power first
  (`PowerDrop.insisted`: output at 95 %, `REGULATOR_INSIST_RISE` points above
  its value at the drop, or the manual mode switched on; or, at full output
  or in manual mode at the drop and unable to rise, held there for
  `REGULATOR_HOLD`, 5 s: its own stop is reported within a couple of
  seconds). With the element
  drawing nothing, a regulator raises its output: that is the thermostat.
  The sample is the filtered probe, never the mixed equivalent, and a
  confirmed cut-off sets the model full at it (stratification offset reset). A sample must be within 4 °C of the known
  cut-off (within 12 °C below the configured one until the first sample).
  Single samples can be discarded with a service.
- **Draws**: the residual between the observed and the predicted change of the
  filtered probe. A fast detector (10-minute window) catches showers, a slow
  one (60-minute window) taps left running. After each settled heating the
  energy balance between two heatings reconciles the energy of the draws.
  When the probe or the power comes back after a gap (up to 12 hours), a drop
  beyond what the losses and the metered heat explain is recorded as an
  `estimated` draw spread over the gap, so it reaches the demand profile.
  Only a gap of the probe or the power makes the state uncertain: the
  regulator is not needed to follow the tank.
- **Hot water meter** (optional, at the outlet of the tank): the draws are
  measured instead. A draw starts with the first new litre and ends after
  3 minutes without one (and without flow, when the flow rate is known); its
  energy is `litres · c · (T_out − T_mains)`, with `T_out` the probe when it
  started (or the model when the probe is older than an hour). The litres are
  counted before the validity check, so a gap of the probe loses none; a gap
  of the meter gives one `estimated` draw. The model drops by
  `k_cap · E / C` (the convention of the heat input and of the optimiser),
  and the probe is expected above it by `(1 − r) · k_cap · E / C`, where `r`
  is the **stratification ratio**: the probe drop (losses removed, settled
  10 minutes after the last litre, no heating) over the drop the metered
  energy gives a mixed tank, learned from draws of at least 4 °C, by start
  temperature (±5 °C, median of the last 20, used from 3 samples). That
  offset shrinks with the heat added and is reset by a heating to the
  cut-off. The probe corrects the model only beyond 1 °C. Metered draws are
  never scaled by the reconciliation (the balance only scales the estimated
  ones), so the shortages give `k_use` from exact energies. Without a meter
  every path is the one of 0.11.1 (a golden test checks it).

**Useful litres.** The cold water entering mixes with the hot water, so only
the heat above the comfort temperature can be used:

```
L_useful = k_use · V · (T − T_comfort) / (T_shower − T_mains)
```

`k_use` is learned from real shortages (litres drawn since the last settled
heating until the probe crossed the comfort temperature, over the litres
predicted then). The inverse gives the temperature an appointment needs.

In a **stratified** tank (`TankModel.stratification_basis`) the cold water
stays at the bottom and the water leaves hot until the hot layer is used up.
`model/profile.py` (0.16.4) estimates its profile from the mean `T` (the
energy), the top (`TankModel.top_temperature`: the probe at the top, or the
hot layer, which mixes towards the mean at rest) and the mains water: linear
from the top down to the mains water over the depth the energy allows, or
down to a warmer bottom. Only the layers above `TankParams.useful_threshold`
(the shower temperature plus `useful_margin`, 2 °C by default: a layer below
it cannot give a shower at it, and the pipe loses some) count, each litre as
`(T_layer − T_mains) / (T_shower − T_mains)` shower litres, times `k_use`.
Shortages are still the outlet below the comfort temperature.

The mixing time constant (`TankModel.mixing_tau_hours`) starts at 6 h and is
learned from the outlet: at the end of a measured draw the last settled
reading is the new top; if the next draw comes after 3 h or more without
draws or heating, its hottest reading is the top then, and
`tau = hours / ln((top_before − mean_before) / (top_after − mean_after))`
(excess before at least 3 °C, after at least 0.5 °C and lower). Clamped to
2-24 h, the average of the last five, a sample outside half to twice the
average dropped once there are three. Stored under `mixing` in the tank.

With the whole tank above the threshold the useful litres are
`k_use · V · (T − T_mains) / (T_shower − T_mains)` (0.16.3's count); on 2/12 at
04:00 (mean 32.6 °C, top about 40 °C) they are none where 0.16.3 counted 62.
The plan does the same per slot (`PlanInput.stratified`, `top_excess` fading
at rest along the horizon with the learned time constant, `margin_liters`,
the threshold raised by the margin's degrees); an appointment or a boost in
litres needs a uniform tank above the threshold at least
(`required_temperature(minimum_temperature=...)`).
The modelled temperature stays the mixed equivalent of the stored energy;
the estimated outlet temperature (modelled plus the stratification offset)
is the hot layer the probe sees. The published useful floor
(`TankState.useful_floor_temperature`) is the comfort temperature: no water
below it is useful. The appointments, the boost by litres and the optimiser
use the mains water as their energy floor and the layered count above the
comfort temperature, so the plan compares useful litres needed with useful
litres available on the same basis as the sensor.

How the stratification is known, in order:

1. **Outlet probe** (`outlet`): at the end of each draw of at least
   `OUTLET_STRATIFICATION_MIN_SHARE` (10 %) of the volume, not while heating,
   across a gap of the meter or in a maintenance window, the last settled
   outlet reading minus the modelled mean (the equivalent temperature). From
   `MIN_OUTLET_STRATIFICATION_SAMPLES` (3) draws the median decides: at least
   `OUTLET_STRATIFIED_MARGIN` (2 °C) is stratified. A mixed tank delivers its
   mean (less after the pipe); the energy of the litres is measured at the
   outlet, so the mean does not depend on the decision.
2. **Outlet probe, probe in the sheath**, before those draws
   (`sheath_ratio`): the sheath probe sits low by the cold water inlet, so in
   a stratified tank it falls *more* than a mixed tank's; a ratio from
   `SHEATH_STRATIFIED_MIN_RATIO` (1.25) is a hint of stratification.
3. **Otherwise** (`probe_ratio`): at least `MIN_STRATIFICATION_SAMPLES`
   ratios and a median at most `STRATIFIED_MAX_RATIO` (0.8), as before.

The outlet margins are saved with their time, merged by an import (the
longer list), taken back by `invalidate_meter` and forgotten by `reset_tank`.

## Demand

Draws are spread over 15-minute slots of each observed day (at least 20 hours
of data with the house occupied). Days measured by a hot water meter for at
least 20 hours also keep the litres of each slot: the energy drives the
plan, the litres are compared with the appointments (`hot_liters_p50/p90`)
and summarised per day type. With metered days the suggested litres of an
appointment come only from them: the metered energy of the block over
`c · (T_shower − T_mains)`, i.e. each draw's
`litres · (T_tank − T_mains) / (T_shower − T_mains)`. For each day type (weekday, workday and
weekend, or all alike; holidays from the Workday integration count as
non-working days) the last N days are kept with a three-week half-life.

Quantiles are never taken slot by slot: a per-slot P90 would put a shower in
every slot where there ever was one. Each slot is the weighted mean shape of
the days (recent days weigh more) scaled so the day adds up to the quantile
of the daily total: `slot = shape · Q(total) / mean(total)`. P50 and P90 share
the shape, so the P90 is never below the P50 in any slot or window and peaks
at the same time. The demand of a window (an appointment block, the rest of
today) is the quantile of the energy drawn in that window across the past
days, which keeps the correlation between the slots of a day. Shortages raise the forecast around their time by up to 20 %, fading
out over two weeks; several shortages at the same time do not compound.
A shortage measured at the outlet (0.16.5) also records the litres that came
out below comfort (`ConsumptionEvent.short_liters`) and the energy they
lacked to reach the shower temperature (`missing_kwh`); the profile spreads
`demand_kwh = energy_kwh + missing_kwh`, the demand the household really had,
so the block it fell in is forecast with what was missing.

**Appointments** are hard constraints: at the start of the block, the useful
litres must cover the larger of the appointment minimum and the P90 of the
litres used in the whole block, without reheating inside it.

### One calculation for the litres of an appointment (0.33)

Until 0.32 the plan took the block from the forecast (the days of the type
of the day it falls on) while the suggestion, the required temperature and
the guardian took the P90 of every day of four weeks together. For an
appointment that applies every day the two disagreed whenever workdays and
weekends differ. Now `DemandModel.window_stats` gives one sample for a
block, the energy drawn in it on each of the days of its type (the same
days and weights as the forecast), and `appointments.breakdown` turns it
into the litres: minimum, guests, P50, P90, the usage at the quantile of the
mode, the margin after shortages, what sets the result and the day that sets
the P90. `planning.appointment_blocks` builds the blocks of the plan from
it, and the suggestion (`appointments.suggestion`, always the P90 of the
next block, per day type), the required temperature and *Insufficient
capacity* publish the same object.

The guardian, the backup without the probe and the degraded rule are left
on the old figure on purpose (`appointment_usage`, published as
`guardian_liters`): they are last-resort checks tuned on it, and moving
them would change when they fire.

### Margin only at a good price (0.33)

`Block` carries `firm_kwh` and `optional_weight`. The firm part
(`min(base, max(guardian_liters + reserve, P50))` plus the margin after
shortages) is the hard requirement: the start shortfall, the block floor
and the rescue use `Block.hard_kwh`. The rest up to the base is a
preference: missing it at the start of the block costs
`optional_weight · mean purchase price of the block` per kWh, with
`optional_weight` the weighted share of the past days of that type that
drew more than the firm part (`WindowStats.share_above`). So the dynamic
programme buys the margin where a kWh costs less than the expected price of
rescuing it. It is not a shortfall: `Plan.at_risk` does not see it, and
`BlockResult` reports `optional_left_liters` with the reason (`price` or
`capacity`). The firm part is never below what the guardian checks, so the
guardian does not undo the saving at the last moment. With the option off
`firm_kwh` is None and the optimiser is the one of 0.32.

### Atypical days and guests (0.26)

A day with guests is real demand but not a usual day. Two separate things
follow from that, and they are kept apart on purpose:

- **Learning.** `DemandModel` keeps a set of atypical days (`manual` or
  `guests`) next to the observed days. The day is observed and stored as any
  other; `observations` (what the profile, the appointment usage and the
  suggested litres read) simply leaves the marked ones out, and
  `all_observations` is what is saved. So marking is retroactive and
  reversible with no recomputation step and no data lost, a day can be
  marked before it is finalised (the next morning), and the shortage marks
  of an atypical day do not raise the forecast. Marks expire with the
  observed days (`HISTORY_DAYS`). Only the demand is excluded: the tank
  model reads the same draws and learns from them as always.
- **Planning.** While the guests mode is on, `forecast` takes an extra
  demand per day (people times litres per person, as energy at the shower
  temperature) and spreads it with the shape of the usual day of that type,
  in the slots that start before the end of the mode. It is added to both
  quantiles and to every window, after the quantile of the usual day: the
  profile (`day_totals`, `day_liters`) is not touched. The appointments rise
  by `1 + extra / P50 of the usual day` (at most 3), capped at the litres of
  a full tank and never lowered; the raised litres go to the planner and to
  the requirement the guardian checks, not to the options. The raise is per
  start, not per appointment (`guests.Raise`): `appointment_blocks` applies
  it to the blocks that start before the end of the mode, and the
  requirement of an appointment (guardian, plan at risk, sensors) to its
  next start. In 0.26.0 the litres of the appointment itself were raised, so
  every block of the horizon was, also those after the guests had left.

The guests mode (`model/guests.py`) is a flag and an end, in its own section
of the store; switched on without a later end it ends at 23:59 of the next
local day. The coordinator marks the day as atypical on every update while
the mode is on, so a day with guests at any moment is out of the profile.

The unusual demand notice compares what was drawn today with 1.2 times the
P90 of the whole usual day, before 20:00, once a day (the day is stored). It
is deliberately late and coarse: a comparison with the profile up to the
current time of day would fire on a shower taken earlier than usual.

## Prices and solar surplus

- Purchase price per slot from the hourly attributes of the price sensor;
  missing prices for tomorrow repeat today's until they arrive.
- The surplus is valued at the injection price (zero with the compensation
  cap switch on, or a fixed value without a price sensor).
- **Automatic compensation cap** (`model/compensation.py`): hourly export ×
  injection price and import × purchase price of the billing period, from
  the grid meters (and the recorder statistics for the hours before a
  start), projected to the end of the period with the hourly rate of the
  last 14 days. A projected compensation over the projected energy term is
  surplus exported for nothing: the first slots with expected surplus are
  valued at 0 until they cover that excess (`free_surplus_values`); the
  plan is computed again when the cap starts or stops applying.
- **Reserved surplus** (0.16.5, optional input): SolarSplit's sensor gives the
  W per hour that loads ahead of the water heater take (attribute
  `hours_if_not_urgent`, the reserve as if the heater were not urgent;
  `hours` before). `model/solar.py` subtracts it from the expected surplus
  of each hour. If the plan with the reserve is at risk, the planner plans
  again with the whole surplus (SolarSplit gives the heater priority while
  the plan is at risk); if that covers more, or the same for less, it is the
  plan in force (`Planner.solar_priority`) and the risk reason
  `solar_priority` keeps the binary sensor on, so the priority holds.
  Reading the reserve as if the heater were not urgent keeps this stable:
  the urgency it causes does not remove its own reason.
- **Expected surplus** = production forecast − house consumption of each hour.
  The latter is learned per hour of the day as
  `forecast − (exported + heater energy from the surplus)`, which also absorbs
  the bias of the forecast. Several forecasts are summed. Forecasts usually
  cover today and tomorrow: later days of the horizon repeat the last
  forecast day until the real forecast arrives.

- **Forecast correction** (0.29, `model/forecast_correction.py`, optional
  *Solar production power* input). A rolling hour of samples (real W,
  forecast W of the hour) gives the ratio of real to forecast energy; it
  needs 15 minutes of samples without gaps over 5 minutes and 0.05 kWh of
  forecast, is smoothed with a time constant of 10 minutes and clamped to
  0.5–2. `apply` multiplies today's hours still to come (the hour in
  progress included); other days are left alone and the factor is 1 again
  on a new local day, without the sensor or once the window is empty. The
  factor is runtime state: after a restart it is rebuilt in a quarter of an
  hour. Every plan records the factor it counted on
  (`Planner.solar_factor`) and the surplus per slot it gave the optimiser
  (`Planner.expected_solar`), which is what the attributes and the grid
  allowance read. The base load of `model/solar.py` is still learned
  against the forecast as it comes.
- **Deviation replan.** The deviation is
  `(production − forecast × planned factor) / max(expected, 100 W)`. Beyond
  the threshold (30 %) for the whole duration (15 min, both advanced
  options), with a factor that differs from the planned one by 0.02 or
  more, the planner is asked for a plan with the reason `solar_deviation`;
  one sample inside the threshold starts the count again, and two plans
  for this reason are at least 30 minutes apart. The plan of every slot
  takes the factor of its moment anyway, so this only matters between two
  slots.

## Optimiser

Dynamic programming over 144 slots of 15 minutes:

- **State**: stored energy in steps of 0.05 kWh between 25 °C and the learned
  cut-off (from the mains water when the tank is followed in two layers: a
  few hot litres over cold water are a mean below 25 °C).
- **Decision per slot**: grid energy (none, half or a whole slot at the learned
  power) and whether to take the expected surplus or let it go to the grid.
- **Transition**: `E' = E + k_cap · (grid + solar − demand) − losses(E)`.
- **Cost**: `grid · purchase price + solar · surplus value`, plus the energy
  left at the end valued at the median night price (never above the cheapest
  price of the last 24 hours), so the plan neither empties the tank at the
  end of the horizon nor buys energy only to leave it there. Letting the surplus go costs a
  small risk margin per kWh: selling must clearly pay.
- **Comfort** (soft, large penalty per kWh missing): outside blocks each slot
  with demand must be covered plus a reserve, unless the demand until a
  cheaper slot (or one with surplus) is below the reserve: a stray small draw
  does not justify an expensive heating; at the start of a block, its
  requirement (beyond a full tank: arrive full, a soft target); inside a
  block, after the draws of each slot the energy must stay above the block
  floor: the comfort level, never below the floor of the state (25 °C).
  Before 0.16.5 a stratified tank's comfort level (the mains water) was below
  that floor, and a draw taken below it came back for free when the state
  was clamped: a block that emptied the tank was no shortfall. With the two
  layers (0.25.1) the block floor is what the layers leave of no use, see
  *Two layers* below. Any shortfall
  flags the plan at risk; each run of slots with shortfall is reported with
  its kind (`appointment` or `demand`).
- **Rescue recharge** (0.16.5): inside a block the grid choices are quarters
  of a slot (`RESCUE_FRACTIONS`), so a rescue buys the energy missing, not a
  whole slot, and the dynamic programme picks the cheapest moment that still
  arrives (an earlier cheap hour or surplus wins over an expensive rescue
  when it costs less, losses included). Blocks that cannot be covered from
  their start (beyond what a full tank gives down to the block floor, or in
  progress) keep the *rescue margin* (5 L) after each slot's draws. The slot
  right after a block can now be prepared inside the block: before, only the
  block's own demand could be rescued, and the reserve right after it was at
  risk whatever the plan did.
- **Insufficient capacity** (0.16.5): `BlockResult.required_liters` (the
  block's requirement plus the margin after shortages) against
  `full_liters` (what a full tank gives inside a block, down to its floor);
  `capacity_short_liters` is the difference, published per block and as
  the *Insufficient capacity* sensor.
- **Recalibration** (0.33): optionally the tank must be full at the start of
  one slot (`PlanInput.full_target`), a soft target like the anti-legionella
  one that does not flag the plan at risk. See *Recalibration* in the
  controller.
- **Anti-legionella**: optionally a target temperature at one slot, at the
  end of the sunny hour (expected surplus covering 70 % of the heater in
  each slot) whose surplus is worth least before the weekly deadline; the
  cheapest grid hour only when no sun is expected before it, and not while
  the deadline is beyond the horizon. The tracker (`model/legionella.py`)
  counts any period of the probe at 60 °C or more for an hour, whatever
  heated it, follows it to its end, saves it across restarts and tolerates
  a gap of readings up to 15 minutes.
- **Home away (0.28)**: `planning.is_away` is the one definition (the
  occupancy entity is off, or the mode is holiday; an unknown occupancy is
  an occupied home). The plan, the controller (guardian, appointments of
  the degraded rule) and the coordinator all ask it there. Away, the plan
  has `allow_grid` off: a weekly cycle bought to keep at 60 °C a water that
  nobody uses is money and wear for nothing, and what protects is a cycle
  right before the water is used again.
  - *Weekly cycle while away* (`legionella.AwayPolicy`, the option
    *Anti-legionella with the home empty*): `off` plans nothing (the
    tracker still counts a cycle the sun does), `solar_only` uses
    `choose_time` without its grid fallback (and, past the deadline, any
    sunny hour of the horizon), `normal` plans as always and lets the
    optimiser reach the target with the sun alone. The target is a penalty
    of the optimiser, not a shortfall: a cycle the sun cannot do never puts
    the plan at risk.
  - *Return cycle* (`away.AwayTracker`, saved in the store): the tracker
    follows the known states only, so an occupancy entity that is
    unavailable for a while is neither a departure nor a return, and a
    restart while away keeps the absence. On a return with the last cycle
    older than `CYCLE_PERIOD` the cycle is pending until the probe has done
    an hour at 60 °C or more since. While pending, the target of the plan
    comes from `legionella.choose_return_time`: every slot at which the
    tank can be hot (the heating time from now, at least) and that leaves
    the hour of the cycle before the first appointment block is valued by
    the slots of heating before it (the surplus value where the expected
    surplus covers 70 % of the heater, the purchase price elsewhere), and
    the cheapest wins, the earliest on a tie. Without such a slot, as soon
    as possible; without appointments, within `RETURN_WINDOW` (6 h). The
    plan is made again every slot, so "as soon as possible" follows the
    tank. Leaving again drops the pending cycle.
  - *Solar heating while away* off: the controller keeps the regulator
    output off (`ControlInput.block_surplus`, the same ownership as selling
    the surplus, but only an output that was on is taken) and the plan
    counts on no surplus. In a cooperative session SolarSplit keeps the
    sun out instead (`solar_opt_out`, 0.30): `coordinator.no_sun_wanted` is
    the wish, `output_blocked` whether TankWise itself keeps the output
    off (alone, or when SolarSplit knows the message and refuses or does
    not answer) and `solar_blocked` whether the plan counts on no sun. The
    controller withdraws the refusal before any heating from the grid
    (`update_solar_opt_out`, called before the step). With a SolarSplit
    that does not know the message nothing is done, as in 0.28.
- **Runs**: grid heating runs of more than two hours (counting the heating
  already done) are split with a pause and the plan is computed again. From
  0.23 the pause goes before the last two hours of the run
  (`optimizer._run_pauses`), so the heating that does not fit moves ahead of
  it. A pause after the first two hours made the next plan shift the whole
  run one slot earlier and ask for another pause, round after round (the
  forbidden slots add up), until the last of the heating landed on whatever
  slots were left: on a heavy evening, 0.4 kWh in the peak hour before the
  block. Only a heating already under way is paused two hours after its
  start.
- **k_use by temperature** (0.23): `PlanInput.usable_curve`
  (`TankModel.usable_curve`, points of top temperature and k_use) replaces
  the single `usable_factor` in the stratified count, so the plan does not
  promise from a tepid tank the share a hot one gives.

The plan is recomputed at every slot and when something relevant changes
(prices, a draw, mode, occupancy, an appointment, a setting, a deviation of
more than 3 °C from the plan, the solar forecast).

## Controller

Every minute the controller decides whether the regulator must be in manual
mode (full power from the grid) or automatic (surplus only):

1. **Boost** (any mode except off): heat now until the target, the cut-off,
   the maximum duration, a safety or a cancellation.
2. **Plan**: heat during the planned minutes of the current slot; switch the
   regulator output off when the plan sells the surplus.
3. **Degraded rule** without a plan: before each appointment heat to its
   required temperature, starting as early as the learned power requires;
   fixed windows only without appointments.

**Grid allowance** (0.29). A heating of the plan (`Reason.PLAN`, never a
boost, the guardian or the degraded rule) with `ControlInput.grid_allowance`
set runs with the regulator in automatic: `Controller.allowing` holds the
watts, the manual mode is not wanted (`Reason.ALLOWANCE` when it has to be
left) and `Action.GRID_TARGET` sets the grid target of the regulator. The
value the regulator had is kept in `grid_target_original`, saved in the
store at once, and `Action.GRID_TARGET_RESTORE` is ordered every step from
the moment the allowance ends until the regulator shows it again, also
after a restart (`controller.async_restore_grid_target` runs at the first
update and on unload). A target the regulator does not show 30 seconds
after the order, or an order that fails, ends the allowance for that
heating: manual mode at full power. The Home Assistant controller gives the
allowance (`heater power − Planner.expected_surplus_at(now)`) only with the
entity and the option, a planned grid slot that is not a rescue, 100 W or
more of expected surplus and a value inside the limits of the number
(`controller._plan_allowance`). In a cooperative session (0.30) the
allowance is agreed with SolarSplit first, which would read the import as a
lack of surplus: `coordination_requests.Requests` sends `grid_allowance`
with the id of the heating run (its start), the watts and the end of the
run, again every minute, and hands the controller what SolarSplit accepted
(less than asked when it was trimmed), 0 while the answer is awaited (the
regulator stays in automatic with its own target) or None, which is manual
mode at full power: rejected, ended by SolarSplit, no answer in 30 seconds
(`ANSWER_TIMEOUT`; a timer asks for an update when it is due) or a
SolarSplit that did not announce `grid_allowance` and `request_result`.
The allowance is released when the heating ends or goes on in manual mode,
and asked again after every new hello (`Coordination.epoch`), since
SolarSplit drops it then. The safeties are unchanged: every one of them gives the
regulator back in automatic, which is where an allowance already has it,
and the original target goes back with them.

From 0.23 the **guardian** (`model/guardian.py`, pure) sits between the boost
and the plan: `ControlInput.guardian` asks for heating with the order of a
planned grid heating (`Reason.GUARDIAN`), so the safeties, the full latch
and the pause of the two hours apply unchanged. The controller feeds it the
next start of each active appointment, the litres of its requirement, the
reserve plus the margin after shortages, the useful litres of the tank state
and whether the tank is full; it starts within the lead time when the litres
fall short by more than 2 L and ends when they are covered, the tank is
full, the appointment starts, or it cannot act (mode, switch, option, safety
cut, appointment gone, litres unknown). It only watches over a plan: in
degraded mode the degraded rule decides. The intervention in progress and
the last one are saved with the controller at once (`guardian`,
`guardian_enabled`), so a restart goes on with it. The coordination
protocol is not changed: while it heats, `urgency` is `critical` (reason
`appointments`) until the appointment and the heating is one more slot of
`grid_heating_plan`, the same two messages a rescue recharge moves.

`notifications.py` sends the optional notices (plan at risk after a
debounce and once per episode, guardian started, shortage confirmed) to the
notify entities or actions of the options, or as a persistent notification.

Safeties apply whoever switched the manual mode on: safety maximum
temperature, thermostat cut-off, two hours in manual mode, probe unavailable.
If the regulator becomes unavailable while heating, the heater switch is
opened as a last resort and restored when the regulator returns.

The heater switch is closed again only after a cut that is TankWise's own.
`Controller.heater_cut` is that mark, kept with the context of the order
that opened the switch (`cut_context`) and saved at once when it changes:

- It is set when the switch was on, TankWise ordered it off
  (`cut_ordered`) and the switch then went off with the context of that
  order (`on_heater_switch`). A switch already off is not cut nor marked.
- It is dropped for good by any later state change of the switch with
  another context, by an order for the switch from something else
  (`on_heater_switch_order`: `controller.py` listens to the service calls,
  because switching off a switch that is already off changes no state) and
  by the safety cut entity going on (`on_safety_cut`). `cut_released` keeps
  the reason until the switch is seen on again.
- When the regulator returns the switch is closed, in any mode, only if the
  mark is there, the context of the switch's current state is the cut's, the
  switch is off, the probe is available and below the safety maximum and the
  safety cut entity is off. A missing probe or an unknown safety cut entity
  waits; anything else gives the cut up (`CutHold`).

A switch that is off without the mark was opened by something else (for
example the user's safety automation) and is never closed. While the safety
cut entity is on, unknown or unavailable the manual mode is never switched
on either. The rule is one-sided on purpose: when in doubt the switch stays
open and a repair issue gives the reason.

Orders are sent on changes of the desired state and retried if they do not
take effect; an external order is respected until the next change. Every
order is written to the logbook with its reason.

### Recalibration (0.33)

`model/recalibration.py` is the state of a heating to the cut-off planned
by TankWise itself: why it is needed (`need`: uncertain by `data_gap` for 12
hours, or the calibration days of the options), whether it may be tried
(one attempt a day, three failures and no more until a cut-off or a new
reason), what the planner chose and the attempt in progress with its real
extra energy and cost. It is off unless the option sets a cost limit, and
then the controller is the one of 0.32.

- The controller updates it every minute (`_update_recalibration`) with what
  blocks it: a mode that does not act, away, maintenance, no probe, degraded
  mode, the backup without the probe, a boost, the guardian heating, the
  safety cut. The probe must be stable for 30 minutes, the criterion of the
  backup (`ProbeFallback.reliable_for`).
- The planner chooses the time when it is due, at most once an hour and when
  the prices change (`_async_plan_recalibration`): an anti-legionella cycle
  or a full charge already in the plan carry it for nothing; otherwise
  `legionella.choose_time` (sunny hours first, else the cheapest grid hour)
  over the slots outside the appointment blocks, and one more run of the
  optimiser with `full_target`. That plan is kept only if its whole extra
  cost fits in the limit and it puts nothing at risk. Between evaluations
  the target stays in the plan input.
- **The limit is the sum (0.33.1).** The fill is `cost(plan with the
  target) - cost(plan without)`, both from the same `PlanInput`; the final
  stretch is estimated with `Recalibration.stretch_kwh` (what the last
  attempts took) or `stretch_energy` (the whole tank `START_MARGIN` degrees),
  at the dearest purchase price of the hour after the target. The fill is
  frozen when the heating that fills the tank starts (`fill_begins`: the
  first slot where the plan with the target heats more than the plan
  without, `first_difference`); in the hour before it the cost is worked out
  with every plan. `Attempt.fill_cost` carries it into the attempt, and
  `over_budget` is `fill_cost + cost >= max_cost`, or at once with the limit
  at zero. A target the plan does not reach within `FILL_MARGIN` of full is
  not taken (`heating_slots` rules out the hours too soon beforehand).
- **The time holds (0.33.1).** `choose_time` only offers whole hours from
  now, so working it out again inside the chosen hour could never find it:
  a time of its own is kept (`_async_plan_recalibration` evaluates it
  first) unless it is blocked by an appointment, over the limit, or beaten
  by a better one with new prices before `fill_begins`. `Recalibration.held`
  stops any evaluation from `fill_begins` (and, for every source, from the
  time itself: the planner runs before the controller) until
  `START_GRACE` after it. A fill that ends in no attempt is closed by
  `update` as `Result.MISSED`: the attempt of the day, a failure, logged. A
  block during the fill does not drop the time, and neither does a change
  of reason.
- **The wait for a full charge (0.33.1).** `full_charge_slot` looks at the
  whole horizon, and a plan may promise a full charge for tomorrow every
  day. `possible_since` (saved) is when the recalibration was first needed
  and allowed; after `FULL_CHARGE_WAIT` only a full charge ending within
  `FULL_CHARGE_SOON` is taken. `legionella.choose_time` now decides whether
  the deadline is inside the horizon by comparing instants: before, a plan
  starting at minute 30 or 45 found no grid hour for a deadline two slots
  before the end.
- At that time, with the plan done heating and the model within 5 °C of
  full, the existing cut-off calibration (`_calibration`, two hours at most)
  goes on until the thermostat cuts. The energy taken meanwhile is the extra
  (the plan would have stopped there), valued as the cost accounting does,
  and the heating stops when it reaches the limit.
- The attempt is saved at once when it starts and ends, so a restart
  neither loses it nor repeats it.
- `tests/integration/test_recalibration_loop.py` closes the loop: the real
  planner and controller against a simulated tank and thermostat for 62
  hours, minute by minute, with and without sun, a low and a normal demand
  and a start in each quarter of the hour.

### Actuator

What the orders go to is an option (`actuator_type`, 0.21). The state machine
is the same for all of them: it decides "heat from the grid now" and orders
the *manual mode* on or off; only the entity behind that order changes
(`TankWiseCoordinator.control_switch`).

- `regulator` (default, and every installation before 0.21): the manual mode
  switch of the regulator; the heater power switch is the last resort.
- `switch`: an on/off plug or relay is the "manual mode". It has no power
  switch of its own to open (`heater_switch` is None unless a separate one is
  given, and never the plug itself), so the last-resort cut and the *heater
  switch off* repair do not apply. Nothing diverts the surplus, so the plan is
  given no expected surplus (`diverts_surplus`).
- `none`: no entity. The controller is never active, a boost is refused and
  nothing is ordered; the models keep learning.

The safeties are those of the manual mode in every case. The *Actuator*
sensor (`model/actuator.py`) publishes the kind, the mode and the output or
state for the card.

**The actuator between two samples (0.24).** An order is sent inside the
sample of the minute, after the inputs were read, and the device obeys a
moment later (some 110 ms for an ESPHome diverter): the published readings
would show the state before the order until the next sample. So the
coordinator follows the entities of the actuator (the control switch, the
regulator mode entity, the output switch, the regulator sensor and the
power sensor) and, when one changes, replaces the mode, the output and the
power of the published readings and writes only the entities that follow
the actuator (`LiveEntity`: *Actuator*, *Target temperature*, *Requested
power*). Power changes below 50 W that do not cross the heating threshold
are left for the next sample. The tank model is not touched: it keeps its
own samples. The state published is always one that was read from the
entity; an order that is not confirmed yet is published apart, as
`pending_mode`, until the entity reports it or 10 seconds pass
(`TankWiseController.pending_mode`).

**Requested power.** `TankWiseCoordinator.requested_power` is what TankWise
asks for now: the power of the element while the controller holds the
actuator on (`grid_request`: boost, guardian or a grid heating), else the
surplus the plan wants. The coordination messages and the
`tankwise_heater_power_request` event still carry the surplus alone
(`TankWiseData.power_request`): a boost is not a request for surplus.

### Target temperature

`model/target.py` gives one value for a dial: the target of the boost in
progress; else the temperature the plan reaches with its heating in progress
or its next grid heating (`plan`, or `anti_legionella` when that heating is
the one that brings the tank to the cycle target); else, with nothing
scheduled from the grid (`idle`), the temperature the expected surplus
reaches, or the thermostat cut-off. Without a plan the target of the degraded
rule is used. It only reads the plan: it decides nothing.

Changing the boost target number while a boost runs retargets that boost
(`TankWiseController.async_retarget_boost`): same start, deadline and energy.

A boost is not started with the tank within `SKIP_MARGIN` (0.5 °C) of its
target (`model/boost.already_hot`), taking the hotter of the probe and the
mean of the tank that the entities show: the boost ends on the probe, and
the user asks with the mean in front of them. The last boost that ended, or
that was not started, is kept as a `BoostRecord` (in the store, optional
key `last_boost`) for the attributes of the boost switch and sensor.

## Layer profile

The stratified model counts the useful litres on a linear profile
(`model/profile.py`). `tank_profile` publishes that same profile in layers
(`TankState.profile`): one layer per 10 L of the configured volume (4 to 30),
each with the mean of the profile over its height, so the energy of the
layers is the stored energy. A mixed tank, or one whose top is not known, is
uniform at the mean and flagged as such; with no mean there is no profile.
The comfort boundary (litres above the comfort temperature and its height)
comes from the continuous profile, not from the layers. It is published as
attributes of the *Modelled temperature* sensor, left out of the recorder.

## Lovelace card

The card is part of the integration. `frontend.py` serves the committed
bundle at `/tankwise_heater/tankwise-card.js` (static path; the file and the
card type `custom:tankwise-card` keep their names) and adds it to the
Lovelace resources in storage mode, or as an extra module URL when the
resources are kept in YAML; the last entry removed takes the resource with
it. The URL carries the version and a hash of the bundle
(`?v=0.21.0-<hash>`), so an update is a new URL for the browser.
`websocket_api.py` gives the card the loaded entries and, for one entry, its
entities by key (from the unique IDs), the volume and the kind of actuator:
the card is configured with the entry alone. The card computes nothing about
the tank: layers, target and actuator come from the sensors above. A boost
from the dial or from the Boost button uses the boost target number and the
boost switch (the two buttons without it); while one runs, the target and
the time left come from the attributes of the switch.

The sources are in `frontend/` (TypeScript, Lit, Rollup; one ES2019 module
with no external resources).

## Maintenance windows

`model/maintenance.py` (pure) follows the maintenance entity (on, plus a
margin after), the availability of the devices of the inputs (an outage up to
15 minutes, plus the margin after it ends) and their uptime sensors (found in
the device registry; a restart opens a window for the margin). The
coordinator passes the window to every part:

- `TankSample.maintenance_probe_only` (0.31): the window is the tank
  probe's alone. `MaintenanceTracker.causes` names everything that keeps a
  window open (each device, and the entity with its margin; `status` names
  only the main one). The coordinator sets the flag when the only cause is
  the device of the tank probe, no other configured entity lives on that
  device, and the hot water meter and the outlet probe have a value. The
  model then opens no maintenance span (after its own overrides: the outlet
  probe must be calibrated and the meter neither suspect nor invalidated),
  so the draws are not flagged: demand and measured shortages count, because
  the devices that measure them did not restart. `_maintenance` stays true
  for the sample, so everything that reads the tank probe is still not
  learned (cut-off, losses, heater power, k_cap, stratification, k_use,
  model accuracy). The whole window is kept in every other case; with a
  shared board the other input restarted too, and without an outlet probe a
  shortage is read from the tank probe itself.

- `TankSample.maintenance`: the tank model keeps its energy balance but does
  not learn the heater power, losses, capacity or usable factor,
  stratification or cut-offs, drops the learning episodes that include the
  window, and flags the draws that overlap it (`ConsumptionEvent.maintenance`,
  never a shortage; the demand profile ignores them).
- The demand model does not count the window as covered time.
- The planner keeps the plan in force (no replan for deviations or draws, so
  no rescue); manual mode changes in the window are neither external orders
  nor deviations.
- The controller does not enter degraded mode or report the plan at risk for
  a missing probe or regulator unless the plan is really at risk (appointment
  or demand not covered, or an appointment within the hour); safeties still
  act, but a safety cut is not counted for the repeated cuts issue.

### Tank probe health (0.31)

`model/probe_health.py` (pure, saved in the store as `probe_health`) follows
the tank probe alone, because a short cut of its device was invisible: a
restart only opened a window, and `probe_unavailable` is a risk only near an
appointment and outside the excused window.

- **Outages**: the coordinator samples every minute whether the probe has
  data (unavailable, unknown or not a number: since that state; available
  but silent: once past the controller's `PROBE_TIMEOUT`, since its last
  report). An outage that reaches the minutes of the options is a problem
  and gives one notice; its end gives another only if the first was due.
- **Restarts**: `MaintenanceTracker.uptime` returns whether the device
  restarted, and the coordinator counts the ones of the probe's device.
  Which sensors are uptime sensors (`is_uptime_sensor`: the object ID ends
  in `uptime`, also with Home Assistant's `_2`, or a name is or ends with a
  known one; never another device class) and their seconds
  (`uptime_seconds`) are pure functions of `model/maintenance.py`. A unit
  that is not known is never read as seconds (0.31.1: an uptime in days
  falling from 1.77 to 0 was under the 5 s tolerance, so no restart was
  ever seen): the sensor is left aside, the log says it once, and without a
  usable sensor `probe_report` gives `uptime_sensor` and the restart
  counters as None, not 0. The regulator's own uptime
  (`PowerDropDetector.update_uptime`) compares raw values, any fall being a
  restart, so its unit does not matter. The
  uptime going back is the signal: after a quick restart Home Assistant
  shows `unavailable` for tenths of a second, which a sample a minute never
  sees. As many in 24 hours as the options say is a problem, told at most
  once every 24 hours.
- **Excused**: the maintenance entity or its margin among the causes (a
  firmware update), and the first 5 minutes of a run (a start of Home
  Assistant or a reload: the uptime baseline is not saved, so a restart is
  never deduced across runs either). No outage starts, no restart counts
  and nothing is told; an outage that outlives the excuse starts when it
  ends. A window of the probe's own device is not an excuse: the notice
  must go out during it.
- **Cost**: the spans without data and the spans of a window the probe's
  device kept open are the minutes not learned; the draws flagged
  `maintenance` that fall in them are the draws not learned, and those that
  were shortages (`ConsumptionEvent.shortage_ignored`) the shortages
  ignored.

The binary sensor *Tank probe problem* and the diagnostics read
`coordinator.probe_report`; the sensor depends only on the coordinator, so
it stays available with the probe down. Nothing here touches the controller:
the safeties, the degraded mode and `MAX_OUTAGE` are as they were.

The margin after shortages (`_track_margin`) is counted when a draw closes,
before `_mark_maintenance_draws` flags it at the end of the sample: a draw
that overlaps a maintenance span is left out there too (0.31.1), so a
shortage the window takes back never raises the margin, and a clean draw in
it never lowers it. A window of the tank probe alone opens no span, so its
measured shortages still do.

### Without the probe: estimate and backup (0.32)

Until 0.31 a lost probe froze the model and stopped every grid heating,
whatever else still worked. `model/probe_fallback.py` (pure) and
`probe_backup.py` (its glue in Home Assistant, saved in the store as
`probe_backup`) add two things that leave the model, the planner and the
safeties as they were.

- **The estimate is a copy, not the model.** `TankModel.blind_copy` is a
  deep copy advanced every minute by `blind_step` (learned losses, the
  element energy of the energy meter or the power, the litres of the meter
  with the outlet probe, or `draw_kwh` taken from the P90 of the usage
  profile when no meter reading is there). The model itself keeps doing
  what it did without the probe: it tracks the meter and returns the frozen
  state. So with the option off nothing changes, the estimate is never a
  `TankState` that an entity publishes, and nothing the copy does can be
  learned. The copy is clamped like the model: it never goes above the
  learned cut-off.
- **Prudent litres.** `uncertainty_liters` grows with the time and with the
  litres drawn (more when they come from the profile) and is subtracted
  from the litres of the copy. Every decision of the backup uses the
  prudent litres. Energy is not linear in litres for a tank in two layers,
  so `TankModel.heat_curve` gives (kWh, litres) points up to the cut-off and
  `Estimate.heat_for` reads the energy for a number of litres from them.
- **One decision function.** `ProbeFallback.decide` returns whether the
  controller is authorised to heat without the probe (`armed`) and whether
  it should heat now. `Hold` names the first condition that fails, `Stop`
  the limit that ends a heating; `OVERRUN`, `BUDGET`, `OUTLET_HOT` and
  `PROBE_HOT` are latched for the outage. The schedule heats only what the prudent litres
  still miss: in the slots where the frozen plan heated from the grid
  before the appointment (none of them if the plan was heading for an
  anti-legionella target first, and never a rescue), then in the cheapest
  slots that end before it (the latest among equals, to lose less heat),
  and in the lead of the guardian until the prudent litres cover the
  appointment. No heating starts with the estimate closer than 0.3 kWh to
  the cut-off.
- **A model left uncertain by an earlier outage (0.32.1).** The model
  leaves "uncertain" only at a heating to the cut-off, which can take days,
  and the backup asked for "calibrated": after one long outage it was not
  there for the next. When the model changes status is not touched.
  Instead `gap_only` tells the one case that is accepted (uncertain,
  `data_gap`, calibrated before, losses learned) and
  `ProbeFallback.reliable_since` counts how long the probe has been
  reliable without a break: 30 minutes (`RETURN_STABLE`) are asked, which
  is also `FLAP_WINDOW`, so an outage is either the earlier one going on
  (its counters and its stops) or a new one that waited the stable time.
  The count is stored; readings more than 10 minutes apart, or a store
  without it, start it again. The estimate then carries
  `UNCERTAINTY_UNANCHORED_L` (10 L) more uncertainty. `ready` runs the same
  conditions as `decide` on the outage that would start now, without
  changing anything: it is `backup_ready` in **Tank probe problem**.
- **The returning probe can only stop.** While it is confirmed its readings
  are hidden from the model and the control. `Blind.returned` keeps the
  highest one and `decide` latches `Stop.PROBE_HOT` at the safety maximum.
- **The controller changes in one place.** `ControlInput.blind` and
  `blind_heat` come from the decision. `_desired` then takes only the
  backup (no boost, plan or degraded rule), and `_safety` skips
  `PROBE_LOST` only for a manual mode that TankWise itself switched on
  while `blind` holds. The cut-off (3 minutes without power) and the 2
  hours in manual mode are untouched; a cut-off without a reading latches
  at the learned cut-off (`blind_cutoff`) and is released by the estimate
  (`blind_temperature`). On that order the copy is set to a full tank
  (`assume_full`): the thermostat is the only real measurement there is.
- **Stable readings and one outage.** With the option on, the coordinator
  gives the model and the controller no temperature until
  `ProbeFallback.confirm` has seen three readings 50 s apart within 3 °C,
  and passes the outage as `maintenance` so nothing is learned from it. If
  the backup put energy in, the model adopts the copy
  (`adopt_estimate`) and takes the first reading through the recovery after
  a gap, so the probe corrects the estimate instead of a state hours old.
  A probe lost again within `FLAP_WINDOW` continues the same `Blind`
  record (energy, budget, stops and notices), is armed at once and needs
  `FLAP_STABLE` up before it is trusted: a device that restarts every few
  minutes does not switch the heater on and off.
- **SolarSplit.** No message changes. The backup heats through the same
  manual mode order as the guardian, and is published in the same places:
  `urgency` critical until the appointment and a slot in
  `grid_heating_plan`; it counts as heating for the refusal of the sun.
  The other payloads are what 0.31 already sent without a probe.

## Hot water meter data that are not valid

- `TankModel.invalidate_meter(start, end)` stores the interval (the last 20,
  merged), flags the draws that overlap it (`ConsumptionEvent.meter_invalid`,
  never a shortage; the demand profile ignores them) and removes the
  stratification, useful litres (probe and outlet) and heat loss samples
  taken in it. Each sample keeps its time from 0.14.1; samples saved before
  have none and are removed unless the tank was replaced after the interval.
  `DemandModel.discard` forgets the days touched (a day in progress is
  marked excluded and never learned).
- In `TankModel.update`, a sample inside an interval, or while
  `model/meter_check.py` takes the meter as failing, is processed as without
  meter or outlet probe and as a maintenance window. The meter baseline is
  kept, so the litres of the interval are not counted at once afterwards.
- `MeterCheck` compares the litres since the last full charge with the drop
  of a sheath probe, and the litres of a hot, steady outlet episode (never
  more than 0.5 °C below its highest reading: a cooling pipe is no flow)
  with 2 L/min. Two suspect checks in 24 h raise the `flow_meter_suspect` repair
  issue; a healthy check or an invalidation clears it. The sheath check
  holds only for a full charge that is still intact (0.23): a heating more
  than 10 minutes after the cut-off (a rescue recharge, the surplus) marks
  the charge as checked, and the litres since the charge are saved, so a
  restart does not compare a real drop of the probe with zero litres. Both
  gave false suspects (14/12 21:40 with 0 L, 15/12 05:31 with 7 L).
- `replay` and the history import take the intervals, so a reimport
  respects them.

## Measured draws, the sheath as an anchor and realistic litres (0.23)

**Immersion outlet probe.** A probe in the water of the outlet reads the
tank only while water flows and once the pipe is purged. `TankModel` follows
each metered draw (`_MeterDraw`) on its own path when
`outlet_calibration.immersion` is set:

- *Purge* (`_check_purge`): it ends when two readings in a row move less
  than `PURGE_STABLE_RATE` with at least `PURGE_MIN_LITERS` out and the
  reading is at least the comfort temperature less 0.5 °C (a steady cold
  reading is an empty tank or a pipe not purged, not the end of the purge);
  or after `TankParams.outlet_purge_liters` when configured; or at
  `purge_limit` (8 L, then 1.25 times the longest purge measured, within
  3-12 L). The median of the last 10 purges is published.
- *Energy* (`_close_immersion_draw`): the litres after the purge at the
  outlet reading, against `TankSample.inlet_draw` (the inlet of this same
  draw, from `MainsSensor`) or the learned mains temperature; the litres of
  the purge count at the steady temperature. The event keeps
  `energy_measured_kwh`, `outlet_stable_temperature`, `purge_liters` and
  `inlet_temperature`.
- *Reconciliation*: the hottest water of the draw was the top of the tank,
  so the mean before it was at most that, and the mean now at most that less
  `k_cap · E / C` (`last_draw_reconciliation` keeps what was corrected).
- *Accuracy* (`_track_accuracy`): the litres available when the draw started
  against the litres served (exact when the outlet fell below comfort) or
  served plus those left. The mean of the last 10 is the *Model accuracy*
  sensor. A sample that is not exact leans on the model's own litres after
  the draw, so it is taken only while a probe can vouch for them: not with
  the thermocline above a probe in the sheath (0.25; `ACCURACY_BASIS` 2
  drops the stored samples of the older basis when the store is read).
- *Temperature error* (`model/temperature_error.py`, 0.25.2): the litres
  above need a draw at rest, and with solar surplus most large draws come
  while the element heats. The temperature of the hot layer does not: the
  event keeps what the model gave the water leaving the tank when the draw
  started (`start_temperature`, taken when the draw opens, before its first
  reading anchors the hot layer to the outlet) and the steady outlet
  temperature. Their difference is a sample for every draw that purged the
  pipe, heating or not; not for a shortage, litres counted across a gap of
  the meter, a maintenance window or a draw within 10 minutes of a start.
  The pipe's standing water is out already (the steady temperature is the
  one after the purge) and no other loss of the pipe is modelled, so the
  two are compared as they are. The tracker lives outside the tank model
  (the coordinator feeds it each closed draw), keeps 60 samples in the
  store and publishes the mean absolute error of the last 20 of at least
  `model_error_min_liters` (*Model temperature error* sensor). The first
  start reads the samples back from the recorded *Last draw* sensor
  (`temperature_error_history.py`): the last 7 days at most, and only from
  the start of the integration that followed the installation of 0.25.1
  (the update entity of HACS or of the Marketplace says when, and it is
  waited for up to 5 minutes after the start if either is loaded; without
  it, the first start after 0.25.1 was published). A start shows in that
  history as the same draw written again with a new time of change.
- *Why the litres sensor still leaves out the draws while heating*: its
  sample is the litres served plus those the model holds after the draw.
  While the element heats the mean is moved by the energy counted, by the
  draw and by the probe in the sheath holding the model, and the draw does
  not reconcile it with the outlet; taking the energy that came in back out
  would compare the model with itself.

**Two layers** (0.25; probe in the sheath and a hot water meter). A draw
does not leave a slope but a step: the cold water lies at the bottom and the
water above it is as hot as before. On 17/12 a 32 L shower whose outlet gave
51.1 °C left the model at a mean of 39.9 °C, which is exactly 68 L at 51.1 °C
over 32 L at 16 °C; the linear profile turned that into 52 L above the
useful threshold, the tepid share of `k_use` halved them, and 25 L were
published and planned with.

- State: `_cold_liters` (None: not followed), `_hot`, and what last set the
  hot layer (`_hot_source`, `_hot_anchored`). `TankModel.layers` gives (hot
  temperature, cold litres, cold temperature) through `profile.cold_layer`:
  the cold temperature is what the energy leaves for the litres counted; if
  it would be below the mains water there are more litres than counted and
  the energy gives them.
- `_take_litres` adds every metered litre to the cold layer.
  `_settle_layers` (each sample, not during a draw) keeps it in step: heating
  warms the cold layer from below and the mixing at rest brings the hot one
  down, and when they are within `LAYER_MERGE_MARGIN` the tank is one layer
  again. A thermostat cut-off also makes it one layer.
- The outlet sets the hot layer in every purged draw (`SOURCE_OUTLET`).
- `_sheath_layers`: the probe in the sheath is used with no draw for
  `SHEATH_REST` and steady (`SHEATH_STEADY_SPAN` over
  `SHEATH_STEADY_WINDOW`); since 0.25.1 no longer only 30 minutes after a
  heating, and also while the element heats and the probe rises with it
  (`_sheath_rising`), then with `SHEATH_HEATING_TAU` and without touching
  `_hot_source`: the thermostat shares the sheath and is closed, so the hot
  layer is not above the probe less its offset. Without this the energy
  counted took the model to its ceiling ahead of the thermostat, the plan
  stopped the heating at that "full" tank and no cut-off came to correct the
  model (16-17/12: 6 to 9 °C above the water for a day and a half). With the
  thermocline below it
  (`_cold_liters <= probe_volume_below · V − THERMOCLINE_MARGIN_L`) a hot
  layer above the probe (less its offset, beyond the deadband) is brought
  down with `SLOW_CORRECTION_TAU`, and the mean by the share of the hot
  layer (`SOURCE_SHEATH`). With the probe in the cold water (below half the
  way from the mains to the hot layer) the cold layer is at least the volume
  below the probe; the hot layer is not touched.
- **0.27: heating by layers and a narrower probe.** Two draws of 20/12
  found the top 7 °C hotter than the model. (1) A 2 L draw read 51.6 °C
  "steady" at the outlet with the fitting still warming up and the hot layer
  was set there; nine minutes later 19 L came out at 57.2 °C. An outlet
  reading now lowers the hot layer only once the draw has run
  `OUTLET_LOWER_MIN_L` (`_anchor_hot`, and the same at the end of the draw);
  a reading above the model always counts. **0.33.3:** the litres are not
  enough (at rest, 3 L read 53.5 °C and 2 L more, 8 minutes later, 54.9 °C),
  and the mean had no such guard at all: `_close_immersion_draw` bounded it
  by the hottest reading of any purged draw, and the purge ends with two
  readings 5 s apart within 0.5 °C. A 2 L draw in 80 s read 58.7 °C, rising
  1.7 °C every 30 s, from a tank just cut off at 62 °C: the mean went from
  61.1 to 57.8 °C while the hot layer stayed at 62 °C, and `cold_layer`
  turned the missing energy into 9 L of cold water. A reading now lowers
  the model only once the outlet has settled (`_track_outlet_settling`): a
  reading of flowing water at least `OUTLET_SETTLED_WINDOW` (30 s) old, no
  older than `OUTLET_SETTLED_MAX_AGE` (60 s), and at most
  `OUTLET_SETTLED_RISE` (0.5 °C) of rise since the newest such reading. A
  falling outlet is settled. The hot layer needs the litres and a settled
  reading, or the litres and a reading within `METERED_PROBE_DEADBAND` of
  it (`_outlet_lowers_hot`); the mean needs a settled reading at any moment
  of the draw since its purge. The litres and their energy are taken out
  always. `last_draw_reconciliation` carries `outlet_settled` and, when the
  bound was not applied for this, `skipped_reason: outlet_not_settled`.
  (2) A heating left the tank
  uniform at 54 °C; 9 L drawn afterwards took the probe in the sheath from
  57.8 to 49.4 °C (mains water comes in next to it) and at rest
  `_sheath_layers` brought the hot layer and the mean down to it, 4 °C in an
  hour, with the outlet still at 52.6 °C three hours later. The offset of
  the probe was learned on a uniform tank, so the probe now tells the hot
  layer only while `_uniform` holds: set by a cut-off (`_calibrate`) and by
  `_settle_layers` when the tank is one layer with the element heating,
  cleared by a draw of `SHEATH_UNIFORM_MAX_DRAW_L` (`_take_litres`), kept in
  the store (`uniform`; a store of 0.26 starts uniform with fewer cold
  litres than that). With two layers and the probe in the lower one
  (`_cold_liters` beyond the volume below it, less the margin) only the
  lower layer is corrected: the mean by `liters / V` of the excess, at rest
  and while heating. `_update_hot` no longer mixes the hot layer into the
  mean while the element heats: the energy goes into the lower layer, the
  hot one only loses its losses, and they merge within `LAYER_MERGE_MARGIN`.
  `TankState.lower_layer_temperature` publishes the lower layer. Replayed
  over the 18 real draws of 8 L or more of 18-20/12
  (`tests/fixtures/sheath_2026-12-18_20.json`): 1.24 °C of mean error with
  0.26.2 (the sensor read 1.34), 0.75 °C with 0.27.0, the worst from 6.8 to
  1.6 °C.
- `raw_useful_liters` and `profile` use the two layers
  (`layered_useful_liters`, `layered_profile`) when they are followed and the
  linear profile otherwise. `usable_factor_now` skips the tepid share while
  the top was measured less than `HOT_ANCHOR_FRESH` ago and is at least
  `USABLE_TEPID_EXCESS` above the shower temperature.
- The optimiser counts the same litres (0.25.1). Its state is still the
  energy alone, so the layers are read against a reference: the tank of now
  left alone until each slot (`_Model.rest_mean`, the hot layer at that mean
  plus the fading `top_excess`, the cold litres of `PlanInput.cold_liters`).
  `_Model._layered_liters(energy, slot)`: with more energy than the
  reference the tank was heated (`cold_layer` with the same cold litres: the
  cold layer warms until it meets the hot one, then one layer at the mean);
  with less it was drawn (plug flow: the hot layer loses litres at its
  temperature, then the cold one). At the first slot with the energy of the
  tank this is `TankModel.liters_now`. `k_use` comes from
  `usable_curve_measured` while the hot layer counts as measured
  (`hot_measured_hours`) and from `usable_curve` afterwards.
- Inside a block the rule is unchanged (the energy left after the draws of a
  slot must stay above a floor) but the floor is what is of no use in the
  layers, not a 25 °C mean: for a block under way, the energy of the cold
  layer plus the share `1 − k_use_now` of the rest of the tank of now, so
  the block holds the litres the sensor publishes and loses them one for
  one; for a later block, `(1 − k_use) · E_max`, so a full tank gives
  `k_use · E_max`. A hot layer below the useful threshold keeps the old
  floor. Without layers (`cold_liters` None: probe at the top, no meter)
  nothing changes.
- Stored keys (additive): `cold_liters`, `hot_source`, `hot_anchored`,
  `accuracy_basis`.

**Why the outlet calibration has few samples.** A sample is the first long
draw after a thermostat cut-off: the cut-off less than 12 h before, at most
10 L drawn since, at least 10 L in the draw and no reheating. Declaring the
probe as immersion forgets the samples it had (they were taken as a
clamp-on probe), so the count restarts at 0 and grows by one every few days.
With an immersion probe the gain is 1.0 by definition, and the samples
measure something else: how much the tank probe reads above the water
delivered after a full charge (`TankModel.probe_offset`, the median of
`expected − reading`, within −3 and 8 °C; 4.8 °C on the first one, a
thermocouple in the sheath). The probe input is not shifted: the cut-off
stays what the probe reads, and the mean of a full tank is
`full_temperature = cutoff − offset` (`TankState.full`), which the plan, the
coordination and the controller use as "full".

**Mean ceiling.** Once the cut-off is learned the mean never exceeds
`full_temperature + 0.5 °C` (`mean_ceiling`); the accumulated power, a
thermocouple reading high or a sample of 66.8 °C no longer leave a mean of
66.7 °C in a tank that delivers 60 °C.

**The sheath as an anchor** (`_anchor_sheath`). A probe in the sheath is a
point of the profile at `probe_volume_below`. It holds the mean and the top
from below all the time (less the offset). At rest (`SHEATH_REST`, 30 min
without draws or heating) its deficit under the mean fades as the layers
mix: the deficit at the start of a quiet stretch against the deficit at its
end gives a sample of `mixing_tau_hours` (start at least 3 °C, end at least
0.75 °C, and the probe itself risen at least 1 °C: a flat probe under a
cooling mean is no mixing). It is not an upper bound of the top: on 24/11
it read 32 °C under a 35 °C mean with the top still at 60 °C.

**k_use.** Clamped to 0.3-0.95 (it was up to 1.5). Lower bounds only raise
a value learned from exact samples: alone they do not lift the default.
Exact samples keep the temperature of the top (`outlet_usable_tops`), and
`usable_factor_at(top)` is the median of the samples within 6 °C of it; until
there are two, with the probe in the sheath a tepid tank gets a share of
k_use (0.5 up to 8 °C over the shower temperature, 1 from 18 °C), from the
one case measured (10/12: 74 L promised with the top at 48 °C, about 30 L
served).

**Shortage filter** (`_draw_shortage`). Below-comfort readings count only
past the purge, and a shortage needs `shortage_min_liters` below comfort or
`shortage_min_wh` missing. What is not counted goes to
`discarded_shortages` with its reason and does not raise the margin.

**Cut-off reset** (`reset_cutoff_calibration`): the cut-off samples, the
heating peak and the offset samples go; the rest of the model stays.

All of it is additive in the stored tank (`outlet_usable_tops`,
`purge_samples`, `discarded_shortages`, `accuracy`,
`last_draw_reconciliation`, and four keys inside `meter_check`): no store
version, no migration. `tests/fixtures/compat_0_22_0*` are the entry and the
store written by 0.22.0.

## Learning across upgrades

The history import (`bootstrap.py`) replays the recorder history through new
models when TankWise is installed or its models change (bootstrap version).
It waits until the entry is complete and the inputs report values, runs
again when a hot water meter is added (the draws are measured with its
history), is not adopted if it learned nothing, and is **merged** with what was learned:
lists of measurements keep the source with more of them, and an estimate
that is not coherent with the history (heat losses, heater power) gives way
to the history. Every replay role needs a conversion in
`bootstrap.states_to_changes` (a missing one, the outlet probe in 0.14.2,
made every import fail); `sensor.tankwise_history_import` publishes the
`BootstrapInfo` and whether an import is waiting for its inputs or running.

## Domain change and transfer copy

Up to 0.33.5 the domain was `tankwise`; from 0.34.0 it is `tankwise_heater`
(another integration of the Marketplace already uses `tankwise`). Home
Assistant does not update an integration to another domain: the user deletes
the entry, uninstalls and installs again ([the guide](domain-change.md)).

What follows the domain (`DOMAIN`): the folder, the config entries, the
store key (`tankwise_heater.<entry ID>`), the actions, the seven events, the
WebSocket commands, the address of the card bundle, the platform of the
entities in the registry, the identifier of the device, the sender of the
coordination messages, the logbook entries, the repair issues and the
persistent notifications. What does **not** follow it: the entity IDs, which
`entity.py` builds from `ENTITY_ID_PREFIX` (`tankwise`) so that the history,
the statistics and everything that names an entity stay valid; the card type
`custom:tankwise-card` and its file `tankwise-card.js`; the folder of the
blueprint; and the key of the transfer copy (`FORMER_DOMAIN`).

### The copy (written by 0.33.5)

Deleting the entry deletes its store, and Home Assistant then clears the
entities and the device of the entry from their registries. So the
`async_remove_entry` of 0.33.5 first wrote a **transfer copy**. 0.34.0 only
reads it (`transfer.py`); deleting an entry of 0.34.0 writes no copy.

- *When*: inside `async_remove_entry`, which Home Assistant calls after the
  unload (the store has just been saved) and **before** it clears the
  registries: the entities and the device are still there. An entry that is
  not loaded (a setup error) is copied too, with the store of its last good
  start; one that never started has no store, no device and no entities.
- *Where*: `.storage/tankwise.transfer`, a `Store` with key
  `tankwise.transfer` and version 1. The key does not collide with the
  stores of the entries (`tankwise.<entry ID>`).
- *One record per water heater*: deleting an entry with the same `unique_id`
  as a record replaces that record (with no unique ID, the same
  `source_entry_id`); the records of other entries are kept. Nothing ever
  deletes the file: the new domain decides what to do with a record it has
  recovered.
- *The store is deleted only after the copy is on disk.* The `Store` of
  Home Assistant logs a failed write without raising, so the file is read
  back and the record looked for. If it is not there, or anything raises,
  an error is logged and `.storage/tankwise.<entry ID>` stays where it is.

The data of the store (`hass_storage["tankwise.transfer"]["data"]`):

```json
{
  "records": [
    {
      "format": 1,
      "created": "2027-01-02T10:15:00+00:00",
      "tankwise_version": "0.33.5",
      "source_domain": "tankwise",
      "source_entry_id": "01J...TW",
      "entry": {
        "title": "Water heater",
        "unique_id": "sensor.tank_temperature",
        "version": 2,
        "minor_version": 5,
        "data": {},
        "options": {}
      },
      "store": {"version": 1, "data": {}},
      "device": {"name_by_user": null, "area_id": null, "labels": []},
      "entities": [
        {
          "key": "stored_energy",
          "platform": "sensor",
          "entity_id": "sensor.tankwise_stored_energy",
          "name": null,
          "icon": null,
          "area_id": null,
          "labels": [],
          "aliases": [],
          "disabled_by": null,
          "hidden_by": null,
          "categories": {},
          "device_class": null,
          "options": {}
        }
      ]
    }
  ]
}
```

| Field | Content |
|-------|---------|
| `format` | Version of the record format: 1. |
| `created` | When the copy was written, UTC, ISO 8601. |
| `tankwise_version` | Version of the integration that wrote it (the manifest's). |
| `source_domain`, `source_entry_id` | Domain and ID of the entry that was deleted. |
| `entry` | `title`, `unique_id`, `version`, `minor_version`, `data` and `options` of the config entry, as they were: the new domain creates its entry from them and runs its own migrations from `version`.`minor_version`. |
| `store` | `null` if the entry never saved one. Otherwise `version` (`STORAGE_VERSION`) and `data`: the whole content of `.storage/tankwise.<entry ID>` (`tank`, `demand`, `settings`, `control`, `controller`, `bootstrap`… as `coordinator._stored_data` writes them). `controller.owns_manual` says whether TankWise had the regulator in manual mode when it was deleted. |
| `device` | `null` if the entry had no device. Otherwise what the user set: `name_by_user`, `area_id` and `labels` (label IDs, sorted). |
| `entities` | One item per entity of the entry in the entity registry, also the disabled ones, sorted by `platform` and `key`. |
| `entities[].key` | The unique ID without the `<entry ID>_` prefix: `stored_energy`, `appointment_<appointment ID>_time`… The unique ID in the new entry is `<new entry ID>_<key>`. |
| `entities[].platform` | Entity domain: `sensor`, `binary_sensor`, `number`, `select`, `switch`, `time`, `button`, `datetime`. |
| `entities[].entity_id` | The entity ID it had, renamed by the user or not. Registering the new entity with it keeps the history and the statistics, which the recorder stores by entity ID. |
| `entities[].name`, `icon`, `area_id`, `device_class` | What the user set; `null` when the user set nothing. |
| `entities[].labels`, `aliases`, `categories` | Label IDs (sorted); aliases, where `null` stands for the entity's own name as the registry stores it; category ID per scope. |
| `entities[].disabled_by`, `hidden_by` | `null`, or `user`, `integration`, `config_entry`, `device`… as the registry stores them. |
| `entities[].options` | The entity options per domain (for a sensor: the display precision and the unit chosen by the user). |

Areas, labels and categories are stored by ID: their registries are not
touched by the removal. What is **not** in the copy, because it cannot be
carried over: the IDs of the device and of the entities in the registries
(automations that use the device instead of its entities must select it
again), and whether the user ignored a repair issue. The history, the
statistics and the logbook are not copied either and do not need to be:
they stay in the recorder under the entity IDs.

### Recovery (0.34.0)

- *In the config flow* (`async_step_user`): an entry of the former domain
  that is TankWise's (it has `temperature_sensor` in its data; the other
  integration with that domain does not) aborts the flow with
  `former_entry`. Otherwise `async_load_records` reads the copy: a file that
  cannot be read, a record of another format or of another config entry
  version is ignored, never an error. The records whose unique ID is not
  configured are offered in the menu `recover` (`recover_copy` or `scratch`;
  `scratch` shows the normal form and leaves the copy alone). The entry is
  created with the title, unique ID, data and options of the record, migrated
  if its minor version is older (`migrated_options`); when a required input
  no longer exists the step `recover_inputs` asks for the main entities with
  the values of the copy. The last step (`recover_confirm`, or
  `recover_confirm_passive` in Shadow and Off) names the mode it starts in.
  The data of the entry gets two keys: `transfer_source`, the mark that the
  first load has to restore the copy, and `former_entry_id`, kept for good,
  so that a card (`entry_id`) or an action (`config_entry_id`) that carries
  the ID of the deleted entry still reaches this one (`transfer.answers_to`).
- *On the first load* (`async_restore_transfer`, before the coordinator and
  the platforms): the store of the record is written to the store of the new
  entry (`tankwise_heater.<entry ID>`). While the mark is there the copy is
  the source: a load that failed half way is repeated from it. The device is created with its name,
  area and labels. Each entity is created in the registry with its new unique
  ID (`<new entry ID>_<key>`), the entity ID it had and what the user had
  changed; an entity that already exists with that unique ID is only updated,
  so repeating the recovery creates no duplicate and no `_2`. An entity ID
  that something else has taken is left to its owner: a warning names both
  and the entity gets a generated ID. An area or a label that no longer
  exists is dropped. A failure in one entity is logged and does not stop the
  others.
- *The controller* finds `controller.owns_manual` in the recovered store as
  after any restart: in a mode that acts it keeps the regulator in manual
  mode only if the plan asks for heat now, and otherwise (also in Shadow and
  Off) gives it back in automatic. A manual mode that was not TankWise's is
  left alone.
- *After the load* (`async_finish_transfer`, at the end of
  `async_setup_entry`): the mark is removed from the entry first, then the
  record from the file (the file goes with its last record). If the setup
  fails before that, or Home Assistant restarts, mark and record stay and the
  next load repeats the recovery.

## Coordination with SolarSplit

`coordination.py` implements phases 2 and 3 of the
[coordination protocol](coordination-protocol.md): detection of a loaded
SolarSplit entry, the hello with the protocol version and the regulator's
entities, the heartbeat every 60 s, the bye on unload, and the mode states
(`independent`, `proposed`, `cooperative`, `degraded`). It only listens to and
fires `energy_coordination` events on the bus; it imports nothing from
SolarSplit, and the same module is kept in both repositories with each
integration's domain as a parameter.

The coordinator creates it with the *Cooperative mode* option, the regulator's
entities (manual mode switch, mode entity, output switch and regulator
sensor) and whether a maintenance window is open (sent in the heartbeat). It
is started at the end of the entry's setup and stopped (bye) before the unload.
The **Coordination** diagnostic
sensor follows its state through a listener, not the coordinator's updates,
and the repair issues (`cooperative_available`, `coordination_incompatible`)
are raised and removed by it.

**Data messages (phase 3).** The module also sends and receives the data
messages. `publish()` sends one only in a cooperative session and only if the
peer announced it, when it changed enough (at most once a minute) or when its
interval has elapsed; `received()` hands out the peer's last payload only
while the state is `cooperative`, and the received data is dropped on every
hello and whenever the state leaves `cooperative`. Every update the
coordinator builds TankWise's payloads with the pure functions of
`coordination_data.py` from the plan and the tank: `heater_need` (energy to
the next block's required temperature, or to the useful floor without a block;
every 15 min or on change), `capacity_now` (the learned heater power, 0 within
1 °C of the cut-off or in mode Off, and the power request; every 60 s; also
`accepts_heat` and `heater_w`, see below),
`urgency` (`critical` for the plan's reasons `appointments`, `demand` and
`solar_priority`, until the end of the last risk; `soon` for a high priority
power request), `solar_value` (per hour, the mean price of the grid heating of
the next 24 h; 0 where the plan sells the surplus or the tank is full) and
`grid_heating_plan` (the plan's grid heating runs). A failure there is logged
and never stops the update. The planner takes the reserve from SolarSplit's
`surplus_forecast` (`reserved_if_not_urgent`) while it is received, and from
the *Reserved surplus* input otherwise (`reserve_source` in the diagnostics).

**Requests (0.30).** `coordination_requests.py` holds what TankWise asks of
SolarSplit, `grid_allowance` and `solar_opt_out`, and its answers
(`request_result`, handed over by `Coordination` through `on_result` and
never kept with the data messages). They are sent at once with
`Coordination.send()`, only in a cooperative session and only when the peer
announced the message and `request_result`. An answer that changes what
TankWise may do asks for an update of the coordinator at once.

`accepts_heat` tells SolarSplit whether the tank takes heat if it is offered
power now, so that SolarSplit reserves the surplus for the heater or gives it to
the loads behind. TankWise does not see the thermostat, only what it does, so
the answer is built from what was observed
(`ThermostatWatch` and `accepts_heat()` in `coordination_data.py`): true while
the element draws more than 50 W; false within 1 °C of the learned cut-off;
false after an observed cut-off until the element draws power again or the tank
is the reclose margin below the cut-off; true otherwise; null without a
temperature. The watch is not saved: after a restart the thermostat is taken as
closed until a cut-off is observed. A wrong true costs little: SolarSplit sees
the surplus the heater leaves and counts it as saturated for 10 min at a time.
It does not depend on TankWise's mode, unlike `max_w`. `heater_w` is the learned
power of the element, also when `max_w` is 0.

The **reclose margin** is how far below its cut-off the thermostat closes again
(`RecloseLearner` in `model/reclose.py`): 3 °C until it is learned. A fixed
5 °C (0.20.1) was too much: on the real heater the thermostat closed again
2.5 to 3.5 °C below the learned cut-off, and at rest the tank cools about
0.37 °C/h, so after a cut-off the heater did not get the surplus back for the
rest of the afternoon when an EV charger was taking it. A reclose is the
element drawing more than 50 W again after an observed cut-off. Its drop is the
learned cut-off temperature less the model's temperature at that moment, and it
is only a sample when the thermostat decided it:

- heat was on offer for at least 5 min before it with the element drawing none
  (the regulator asked for power, the power request was above 0, or the plan
  was heating from the grid): otherwise the element started when the power
  came, some time after the thermostat had closed;
- no hot water was drawn since the cut-off (cold water reaches the thermostat
  and the drop is not its own);
- no maintenance window since the cut-off, the temperature is known and it is
  below the learned cut-off.

The margin is the median of the last 10 samples, within 1.5 and 8 °C. The
samples are saved in the store (section `reclose`, absent in older stores) and
forgotten with the tank (`reset_learning` with `tank` or `all`). A cut-off from
before a restart is not followed. The history import does not learn it: what
was on offer is not in the history. The power request and the grid plan say
what TankWise wanted, not that the power was there, so a sample can only be too
large, never too small; the median and the upper limit bound the error. The
cut-off temperature sensor shows `reclose_margin`, `reclose_samples` and
`last_reclose_rejection`.
The optimiser and the controller do not read the coordination.

## Mains water region

The region of the mains water table has no default: the config flow asks for
it in its own step after the required inputs. The entry migration to 2.4
stores the former default (the Balearic Islands table) in entries that never
stored a region, so no installation changes its mains water temperature. At
runtime an entry without a region would use the generic mainland table.

## Measured mains water temperature

`model/water.py` (`MainsSensor`). The order is: the number entity when set by
hand, the cold water sensor when it has a value, the regional table.

- **Cistern**: the sensor is in the water; a slow mean (1 h) of the reading
  of each sample.
- **Inlet pipe**: the sensor is on the pipe, which holds mains water only
  while it flows; at rest it reads the room and the heat rising from the
  tank, several degrees above the mains. The readings at rest are therefore
  never used, not even as a slow mean (0.21 and earlier did, and also took
  the coldest reading of any draw, however short).
  - The draws are seen with the flow rate of the hot water meter (above
    `PIPE_FLOW_THRESHOLD`, 1 L/min): what leaves hot enters cold. The
    coordinator passes every flow rate and every reading to the model as it
    arrives, on state changes and on states reported again unchanged, not
    on the 60 s sample: a draw lasts seconds.
  - A draw is valid once it has purged the pipe: the minimum volume (option,
    5 L; the meter's litres when there is a volume sensor, else the flow
    rate integrated) and a steady reading, less than `PIPE_STABLE_BAND`
    (0.2 °C) over `PIPE_STABLE_WINDOW` (30 s). A sensor that reports only
    its changes holds its last reading meanwhile; a reading unavailable or
    outside 2–30 °C opens a gap and the window starts again. Both
    conditions are needed: 5 L at 9.3 L/min leave the sensor still falling.
  - The draw gives its lowest steady reading when it ends. A flow rate that
    becomes unavailable ends the draw; one that is silent for 5 minutes is
    no longer trusted.
  - The value is the mean of the last 5 valid draws not older than the
    maximum age (option, 7 days); with none, there is no value and the
    table is used. The draws are stored; a pipe value stored by 0.21 is not
    restored.
  - Nothing is learned during a maintenance window.

## Savings against a plain thermostat (0.33)

"Real cost minus planned cost" is a deviation from the plan, not a saving,
and its sensor is now named for what it is. The saving needs a baseline: the
same heater without TankWise. `model/reference.py` simulates it next to the
real one.

- **The tank**: 20 equal layers, plug flow (a draw shifts the column up and
  mains water comes in at the bottom, at most one layer per step so the
  front does not smear more than the layers do), the element at the bottom
  with its heat rising (adjacent layers are pooled so none is warmer than
  the one above), losses per layer with the learned UA, and a thermostat in
  the lower third with a setpoint and a hysteresis. 20 against 50 layers
  changes the energy and the cost of a week by under 3 %, and a minute of
  it costs next to nothing (a test checks both).
- **The draws** are the detected ones, by `demand_kwh` (delivered energy
  plus what was missing). They are taken from the reference tank when they
  are first seen, remembered by their start for three days so a slow draw
  detected late is neither lost nor taken twice. What the top of the
  reference tank could not give above the comfort minimum is unserved.
- **The cost** follows the ledger: purchase price, and the surplus value
  for the part of the energy the house surplus covers in that interval
  (export plus the power the real heater takes from surplus). No export
  sensor: all bought.
- **Both sides from the same moment.** The real energy and cost are
  accumulated again inside `Reference`, per day, month and in total, so a
  period never compares a whole month of real cost with part of a month of
  reference. Away: nothing runs and nothing is counted on either side.
  An interval over five minutes is reported as minutes without data and
  both sides are treated alike. A stall (the same `Reference` object was
  updated before it): the real energy of the stretch is counted (the ledger
  counts it too), so the reference is stepped across it as well, with the
  draws at their time, at the prices of the sample that ends it. A restart
  (the first sample after `from_dict`): the planner does not keep the meter
  reading, the real side counts nothing and the reference is not stepped.
  Known limit: the energy the real heater took while off is lost on the
  real side only.
- It lives in the store next to the ledger (`control.reference`); a store
  without it starts the comparison at that moment. No backfill from the
  recorder: the draws and prices of the past are not all there.

## Testing

- `tests/model`: unit tests of the pure models, with a tank simulator (noise,
  thermostat hysteresis, regulator).
- `tests/integration`: Home Assistant tests (config flow, entities, services,
  controller, boost, blueprint, upgrades).
- `frontend/scripts/smoke.mjs`: the card in a headless Chrome over the demo
  page (the four example states, 50 and 150 L tanks, the dial with drag,
  keyboard, countdown and cancellation, the editor, both languages).
- `tests/simulation/margin_bench.py`: the appointment margin against a list
  of draws served minute by minute by a simulated tank, with the plan made
  again every 15 minutes, the guardian and the rescue, with the margin firm
  and only at a good price; `test_margin_bench.py` runs it on a made-up
  household.
- `tests/simulation`: replay of an exported history (anonymised exports in
  `tests/fixtures/history_*`): the learned profile and a walk-forward bench comparing the
  plan with what really happened, with and without a surplus forecast.
