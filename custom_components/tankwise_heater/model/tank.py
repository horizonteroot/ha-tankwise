"""Thermal model of an electric storage water heater.

The tank is modelled as an equivalent fully mixed volume whose temperature
(``equivalent_temperature``, on the scale of the upper probe) is tracked by an
energy balance, one sample per minute:

* heat in: increments of the heating element energy meter, or the integral of
  the power when there is no meter. Only a fraction ``k_cap`` (the effective
  capacity factor, learned) shows up at the probe;
* losses: ``P = UA · (T - T_amb)``, with ``UA`` (W/K) learned by recursive
  least squares from the slope of the probe over rest windows of at least
  two hours;
* draws: the residual between the observed and the predicted change of the
  filtered probe. A draw starts when the residual accumulated over ten
  minutes falls below a threshold and ends when it stays close to zero for
  five minutes.

The state is recalibrated to "full" when the thermostat cuts off: the
regulator asks for power (FreeDS manual mode on, or PWM output above 10 %)
and the element draws none for three minutes. Without regulator information,
heating that stops close to the learned cut-off temperature is used instead.
Because the regulator may be switched off a few seconds after the cut-off
(e.g. by an automation), its state is captured at the very instant the power
falls (:class:`PowerDropDetector`, fed with state change events), not only at
the 60-second samples.

Units: °C, W, kWh. ``C = V · 0.001163`` kWh/K.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
import copy
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
import math
from statistics import median
from typing import Any

from .meter_check import MeterCheck
from .outlet_calibration import OutletCalibration
from .profile import (
    TOP_MIXING_TAU,
    TankProfile,
    cold_layer,
    layered_profile,
    layered_useful_liters,
    tank_profile,
    useful_liters as profile_useful_liters,
)
from .signal import ProbeFilter, theil_sen

STORAGE_FORMAT = 2

# Physics
WATER_HEAT_CAPACITY_KWH_PER_L_K = 0.001163  # kWh per litre per kelvin
DEFAULT_AMBIENT_TEMPERATURE = 20.0  # °C, when there is no ambient sensor
DEFAULT_UA = 1.0  # W/K
MIN_UA = 0.3
MAX_UA = 3.0
DEFAULT_CAPACITY_FACTOR = 0.9  # k_cap
MIN_CAPACITY_FACTOR = 0.6
MAX_CAPACITY_FACTOR = 1.0  # the probe cannot see more heat than was added

# Heater energy sanity margin over the rated power
HEATER_ENERGY_MARGIN = 1.25

# Learned heater power
HEATER_POWER_MIN_W = 1000.0  # samples above this are "full power"
HEATER_POWER_MIN_ALPHA = 0.02
REGULATOR_FULL_PERCENT = 95.0

# Thermostat cut-off ("full") detection
FULL_CONFIRM = timedelta(minutes=3)
FULL_CHECK_WINDOW = timedelta(minutes=30)
REGULATOR_DEMAND_PERCENT = 10.0
# The regulator stopping (its output down to REGULATOR_DEMAND_PERCENT or by
# REGULATOR_FALL_STEP points at once, or the manual mode switched off) this
# shortly before the power fell means the regulator stopped the heating, not
# the thermostat. A regulator modulating in automatic mode (77 % → 72 %)
# cannot stop the element: not a stop.
REGULATOR_FALLING_WINDOW = timedelta(seconds=30)
REGULATOR_FALL_STEP = 30.0
# The manual mode reported off (or the PWM output at rest) this shortly
# after the power fell also means an external order stopped the heating: the
# regulator state often reaches Home Assistant a few seconds after the power.
# Unless the regulator asked for more power first: with no consumption it
# raises its output (a thermostat cut-off), and whatever it does after that
# (an automation or SolarSplit taking the surplus elsewhere) is a consequence.
REGULATOR_STOP_AFTER = timedelta(seconds=60)
# Asking for more: the output rose this much above its value at the drop, or
# reached REGULATOR_FULL_PERCENT, or the manual mode was switched on. Or, at
# full output already (it cannot rise), it stayed there this long after the
# drop: its own stop would have been reported within a couple of seconds.
REGULATOR_INSIST_RISE = 10.0
REGULATOR_HOLD = timedelta(seconds=5)
# A cut-off this far below the configured cut-off temperature is not a
# thermostat cut-off (e.g. an automation stopping the heating at 45 °C).
# Used while no cut-off has been learned yet.
CUTOFF_PLAUSIBLE_BELOW = 12.0
# Once a cut-off is known, a new one must be this close to it.
CUTOFF_PLAUSIBLE_NEAR = 4.0
# A power drop is not a thermostat cut-off when the regulator (or its own
# power supply) stopped the heating:
# - from this long before the drop to the drop itself, the regulator was
#   unavailable, restarted, was in a mode that does not heat or asked for no
#   power;
# - after the drop, only if it became unavailable or restarted, up to
#   REGULATOR_UNAVAILABLE_AFTER: its entities take up to about two minutes to
#   be reported unavailable after a power cut (still within the confirmation
#   time). A mode or setpoint change after the drop is a consequence of the
#   cut-off (an automation, or SolarSplit taking the surplus elsewhere), not
#   its cause.
REGULATOR_DISTURBED_BEFORE = timedelta(minutes=1)
REGULATOR_UNAVAILABLE_AFTER = timedelta(minutes=3)
# Regulator modes that heat (``Auto``: surplus, ``Manual``: full power).
DEFAULT_REGULATOR_ACTIVE_MODES = ("Auto", "Manual")
# A sample to discard given by value matches within this margin.
CUTOFF_MATCH_MARGIN = 0.5
# Two cut-off samples are the same one within these margins (a history import
# finds again the samples learned live, at the same poll).
CUTOFF_SAME_MARGIN = 0.05  # °C
CUTOFF_SAME_SECONDS = 120.0
MIN_EPISODE_ENERGY_KWH = 0.02
BACKUP_FULL_MARGIN = 2.5  # °C below the cut-off temperature
CUTOFF_LEARN_MARGIN = 1.0  # °C, backup cut-offs closer than this are learned
MAX_CUTOFF_SAMPLES = 20
MIN_CUTOFF_SAMPLES = 3
# Two cut-offs this close are enough: their mean is the cut-off.
CUTOFF_PAIR_SPREAD = 1.0  # °C
# The model never goes beyond the highest cut-off observed (the configured
# cut-off until one is observed), or the highest probe reading while still
# heating, by more than this; nor does the plan.
CUTOFF_CLAMP_MARGIN = 1.0  # °C

# Draw detection (residual of the filtered probe)
POST_HEATING = timedelta(minutes=15)
RESIDUAL_WINDOW = timedelta(minutes=10)
IDLE_DRAW_THRESHOLD = -1.0  # °C accumulated over RESIDUAL_WINDOW
HEATING_DRAW_THRESHOLD = -1.5  # while heating the probe response is uneven
END_WINDOW = timedelta(minutes=5)
END_TOLERANCE = 0.2  # °C accumulated over END_WINDOW counts as "about zero"
MIN_TRACK_DROP = 0.1  # °C, a new minimum must be this much lower
# Slow draws: a tap left running, or a shower with a hot, full tank where the
# cold water never reaches the upper probe quickly.
SLOW_WINDOW = timedelta(minutes=60)
SLOW_DRAW_THRESHOLD = -1.0  # °C accumulated over SLOW_WINDOW at rest
SLOW_END_WINDOW = timedelta(minutes=15)
SLOW_END_TOLERANCE = 0.15  # °C over SLOW_END_WINDOW counts as "about zero"
SLOW_SETTLE = timedelta(minutes=45)  # after heating or another draw
HISTORY_SPAN = SLOW_WINDOW

# Energy reconciliation: after each heating the probe sees the mixed tank, so
# the balance between two settled heatings tells how much energy was really
# drawn; the draws detected in between are scaled to match.
MIN_RECONCILE_HEAT_KWH = 0.3
MIN_RECONCILE_DRAWS_KWH = 0.1
MIN_RECONCILE_FACTOR = 0.5
MAX_RECONCILE_FACTOR = 5.0
MAX_RECONCILIATIONS = 20

# Useful litres: water at the shower temperature that can be drawn before the
# outlet falls below the comfort temperature. The incoming cold water mixes
# with the hot water, so only the heat above the comfort temperature is
# usable: L = k_use * V * (T - T_comfort) / (T_shower - T_mains). k_use is
# learned from real shortages (litres drawn since the last settled heating
# until the probe crossed the comfort temperature, over the litres predicted
# then); it was 1.00 (median) on the reference installation.
DEFAULT_USABLE_FACTOR = 1.0
# A tepid tank gave 0.4 of what its profile held (10/12: 74 L predicted with
# the top at 48 °C, about 30 L served): samples go down to this.
MIN_USABLE_FACTOR = 0.3
# Useful layers: at least this much above the shower temperature (°C): the
# pipe loses some on the way (0.16.4). On 2/12 at 04:00 (top 39.9 °C) 0 and 2
# both gave 0 L (about 1 L was served above 38 °C); 2 keeps the plan from
# aiming at a tank at exactly the shower temperature.
DEFAULT_USEFUL_MARGIN = 2.0
# What is learned never says that the tank gives more than its profile holds:
# some of the hot water always mixes with the cold water entering (0.23; it
# was 1.5, and two lower bounds of 1.005 and 1.216 made a full tank "hold"
# 212 L on 16/12).
MAX_USABLE_FACTOR = 0.95
MAX_USABLE_SAMPLES = 10
# k_use at the outlet probe. The water standing in the pipe leaves first,
# tepid or cold, for a few litres: in a small draw the outlet may never reach
# the shower temperature and "litres until it fell below it" means nothing
# (1/12: two draws of 6 and 18 L gave k_use 0.03, clamped to 0.5). A sample
# needs a draw of this share of the volume or more...
OUTLET_USABLE_MIN_SHARE = 0.2
# ... an outlet at or above the shower temperature for this long while the
# water flows before it falls, and this many readings in a row below it.
OUTLET_HOT_STABLE = timedelta(seconds=30)
OUTLET_FALL_READINGS = 2
# Outlet samples are used only from this many on (the default until then).
MIN_OUTLET_USABLE_SAMPLES = 3
# Version of the outlet k_use criteria: stored samples of an older one are
# discarded (and learned again by the history import).
# 3: the outlet readings are corrected by its calibration (0.15.2); samples
# learned from raw readings are forgotten (k_use and outlet stratification).
OUTLET_USABLE_FORMAT = 3
# k_use at the outlet (0.16.4): each draw compares the litres it served above
# the comfort temperature (as shower litres) with those the layered profile
# held when it started (k_use = 1). A draw whose outlet fell below comfort
# (or never reached it past the pipe's water) gives the exact value; one that
# did not, only a lower bound. Samples of the former basis (litres until the
# outlet fell below the shower temperature, over the energy above the mains
# water) are forgotten.
OUTLET_USABLE_BASIS = 2
# Draws this small are the pipe's water, not the tank's: nothing learned.
OUTLET_SAMPLE_MIN_L = 3.0
# Litres in a row below comfort (after it was reached) that make a fall.
OUTLET_FALL_LITERS = 2.0
MAX_USABLE_BOUNDS = 10
# Lower bounds raise k_use from this many on (the second highest is used, so
# one false reading does not).
MIN_USABLE_BOUNDS = 2
# Margin of the plan after shortages: each shortage session (shortages within
# this time count once) adds a step, up to a maximum; this many draws in a row
# of at least this size without a shortage take a step back.
SHORTAGE_MARGIN_STEP_L = 10.0
# ... and raises the temperature the plan requires of the useful layers by
# this much (litres alone do not help when a tank just above the comfort
# temperature already holds them, lukewarm).
SHORTAGE_MARGIN_STEP_C = 2.0
MAX_SHORTAGE_MARGIN_LEVEL = 3
SHORTAGE_SESSION = timedelta(hours=3)
CLEAN_USES_TO_LOWER = 3
CLEAN_USE_MIN_L = 10.0
# Mixing of the hot layer at rest, learned (0.16.4): the outlet's excess over
# the mean at the end of a draw (the new top) against its excess at the next
# draw (the hottest water it gives), across a quiet stretch (no draw and no
# heating) of at least this long. tau = hours / ln(excess before / after).
MIXING_MIN_REST = timedelta(hours=3)
MIXING_MIN_EXCESS = 3.0  # °C over the mean after the draw: else too little to tell
MIXING_MIN_RESIDUAL = 0.5  # °C over the mean at the next draw
MIXING_TAU_RANGE = (2.0, 24.0)  # h
MAX_MIXING_SAMPLES = 5  # moving average of the last ones
# From this many samples on, one outside this ratio of the average is dropped.
MIXING_OUTLIER_FROM = 3
MIXING_OUTLIER_RATIO = 2.0
MIN_USABLE_PREDICTED_L = 5.0
MAX_CONSUMPTIONS = 200
# k_use by temperature (0.23). A tepid tank gives a smaller share of what its
# profile holds than a hot one: the smaller the difference with the cold
# water entering, the more they mix. Exact samples keep the temperature of
# the top when the draw started, and k_use at a temperature is the median of
# the samples within this band of it (from this many on).
USABLE_NEAR_BAND = 6.0  # °C
MIN_USABLE_NEAR = 2
# Until there are samples near a temperature, with the probe in the sheath
# (the top is modelled, not measured): the full k_use from this excess of the
# top over the shower temperature on, this share of it up to the lower excess,
# linear in between. From the one case measured (10/12 06:35: mean 43.9 °C,
# top 48 °C, 88 L in the profile, the shower ran cold after 30 L of hot
# water, some 36 L at the shower temperature: 0.41).
USABLE_FULL_EXCESS = 18.0  # °C
USABLE_TEPID_EXCESS = 8.0  # °C
USABLE_TEPID_SHARE = 0.5
# The curve handed to the plan: k_use every this many degrees of the top.
USABLE_CURVE_STEP = 2.5  # °C
USABLE_CURVE_SPAN = 30.0  # °C above the shower temperature
# Immersion outlet probe (0.23): the water standing in the pipe leaves first.
# The pipe is purged when the outlet is steady (it moves less than this per
# second between two readings, within limits per step) with the first litres
# out and the settling time past, or after the litres configured.
PURGE_STABLE_RATE = 0.1  # °C/s
PURGE_STABLE_MIN_STEP = 0.3  # °C
PURGE_STABLE_MAX_STEP = 1.0  # °C
PURGE_MIN_LITERS = 1.0
# Never steady: purged after this many litres, or 1.25 times the longest of
# the purges measured (within limits).
PURGE_DEFAULT_LIMIT_L = 8.0
PURGE_LIMIT_RANGE = (3.0, 12.0)
MAX_PURGE_SAMPLES = 10
# A reading this far above the one that ended the purge, within the purge
# limit, means the pipe was not purged yet.
PURGE_REOPEN_RISE = 3.0  # °C
# The mean of the model never exceeds the learned cut-off by more than this.
MEAN_CEILING_TOLERANCE = 0.5  # °C
# A probe in the sheath reads the thermostat's surroundings, not the water:
# its offset over the water delivered after a full charge (an immersion
# outlet probe measures it; 16/12: 64.6 °C expected, 59.75 °C delivered).
PROBE_OFFSET_RANGE = (-3.0, 8.0)  # °C
# The probe in the sheath at rest: after this long without draws or heating.
SHEATH_REST = timedelta(minutes=30)
SHEATH_MAX_SHARE = 0.45  # share below the probe up to which it is used
# Mixing at rest from the sheath: the probe's deficit under the mean at the
# start of a quiet stretch against the deficit at its end.
SHEATH_MIXING_MIN_DEFICIT = 3.0  # °C
SHEATH_MIXING_MIN_END = 0.75  # °C
SHEATH_MIXING_MIN_DECAY = 1.0  # °C (MAX6675: 0.25 °C steps)
# Shortages not counted, and the predictions of the useful litres kept.
# Probe in the sheath with a hot water meter (0.25): the tank is kept as two
# layers, the cold water that came in below and the hot water above it. Once
# about as many litres as the tank holds below the probe have been drawn, the
# cold water reaches the probe: from then on it says where the thermocline
# is, not how hot the water above it is (17/12: it fell from 55 to 30.5 °C in
# a 32 L shower while the outlet stayed at 51 °C). This margin (litres)
# before the volume below the probe.
THERMOCLINE_MARGIN_L = 5.0
# The probe in the sheath is slow (minutes): it is only compared with the hot
# layer once it has moved less than this over this long, at rest.
SHEATH_STEADY_WINDOW = timedelta(minutes=10)
SHEATH_STEADY_SPAN = 0.5  # °C
# A probe below this share of the way from the mains water to the hot layer
# is in the cold water: the thermocline is at the probe or above it.
SHEATH_COLD_SHARE = 0.5
# While the element heats, the thermostat next to the probe has not opened:
# the water is not above what the probe reads, less its offset. The model is
# brought down to it with this time constant, short enough to keep up with
# the heating (0.2 °C/min), so the energy counted cannot carry the model to a
# full tank ahead of the thermostat (16-17/12: it sat at its ceiling 6 to
# 9 °C above the water, the heating stopped there and no cut-off came to
# correct it).
SHEATH_HEATING_TAU = timedelta(minutes=5)
# The two layers are one again when the cold one is this close to the hot one.
LAYER_MERGE_MARGIN = 0.5  # °C
# 0.27. The offset of the probe in the sheath was learned on a uniform tank
# (after thermostat cut-offs). It tells the temperature of the hot layer only
# while the tank is still uniform: left so by a cut-off, or by a heating that
# brought the lower layer up to the hot one, with no draw of this many litres
# since. A draw lets mains water in next to the probe, low in the tank
# (20/12: 9 L drawn from a uniform tank at 54 °C took the probe from 57.8 to
# 49.4 °C while the outlet still gave 53.3 °C, and 52.6 °C three hours later).
SHEATH_UNIFORM_MAX_DRAW_L = 3.0
# An immersion outlet probe reads the water that flows past it, never more:
# any reading can raise the hot layer. It lowers it only once the draw has
# run this many litres: before that the fitting is still warming up, however
# steady it looks (20/12 16:38: a 2 L draw "steady" at 51.6 °C left the hot
# layer at 50.1 °C; nine minutes later 19 L came out at 57.2 °C).
OUTLET_LOWER_MIN_L = 3.0
# 0.33.3. The litres are not enough to tell: a reading lowers the model (the
# hot layer, and the mean when the draw ends) only once the outlet has
# settled, that is, with readings of flowing water from at least this long
# ago and a rise of at most OUTLET_SETTLED_RISE since then. A reading still
# rising is the pipe and the fitting warming up, not the top of the tank: a
# 2 L draw in 80 s read 58.7 °C from a tank just heated to 62 °C, still
# rising 1.7 °C every 30 s; at rest, 3 L read 53.5 °C and 2 L more, 8 minutes
# later, 54.9 °C. A falling reading is settled: that is the hot water running
# out. The reading compared with is the newest one at least that old, and no
# older than OUTLET_SETTLED_MAX_AGE (the tap closed and opened again inside
# one draw starts over).
OUTLET_SETTLED_WINDOW = timedelta(seconds=30)
OUTLET_SETTLED_RISE = 0.5  # °C
OUTLET_SETTLED_MAX_AGE = timedelta(seconds=60)
# Why the last draw did not correct the mean (``last_draw_reconciliation``).
SKIPPED_OUTLET_NOT_SETTLED = "outlet_not_settled"
# The hot layer counts as measured (outlet, or the probe inside it) for this
# long after the reading; later it is the model's again.
HOT_ANCHOR_FRESH = timedelta(hours=3)
SOURCE_OUTLET = "outlet"
SOURCE_SHEATH = "sheath"
SOURCE_NONE = "none"
# Version of the accuracy samples: stored ones of an older basis are dropped.
# 2 (0.25): no sample from a draw whose remaining litres no probe confirms
# (the thermocline above the probe in the sheath).
ACCURACY_BASIS = 2
MAX_DISCARDED_SHORTAGES = 20
MAX_ACCURACY_SAMPLES = 20
ACCURACY_WINDOW = 10  # draws behind the published accuracy
DISCARD_NOT_PURGED = "not_purged"
DISCARD_BELOW_MINIMUM = "below_minimum"
# A draw is a shortage only if the probe went this far below the comfort
# temperature: water kept being drawn below it (about 6 litres or more), not
# just the end of a shower touching it. Measured on real showers: the
# shortages went 3-9.5 °C below 38 °C, the false ones 0.5-1.25 °C.
SHORTAGE_MARGIN = 1.5

# Probe filter time constants: smooth at rest, fast while following a draw
FILTER_TAU_S = 240.0
FILTER_FAST_TAU_S = 60.0

# Slow correction towards the probe at rest
SLOW_CORRECTION_TAU = timedelta(minutes=50)

# Gaps (restarts, unavailable sensors)
FILTER_RESET_GAP = timedelta(minutes=5)
LONG_GAP = timedelta(minutes=30)
# Maintenance windows kept to flag the draws that overlap them; samples of one
# window further apart than this start a new span.
MAX_MAINTENANCE_SPANS = 20
MAINTENANCE_SPAN_JOIN = timedelta(minutes=5)
# A drop of the probe across a gap of readings up to this long is recorded as
# a draw spread over the gap; beyond it the time is too vague for the profile.
MAX_GAP_DRAW = timedelta(hours=12)
# The prediction across a gap drifts (losses, metered heat): a drop is a draw
# only beyond 1 °C plus this much per hour of gap and share of the heat.
GAP_DRAW_DRIFT_PER_HOUR = 0.25  # °C
GAP_DRAW_HEAT_SHARE = 0.1
# Heater energy across a gap below this is meter noise, not a heating.
GAP_HEATING_MIN_KWH = MIN_EPISODE_ENERGY_KWH

# Hot water meter (litres leaving the tank)
# A draw ends after this long without a new litre (single pulses are grouped).
METER_DRAW_END = timedelta(minutes=3)
# A volume jump beyond this flow (plus one litre) is a glitch, not a draw.
METER_MAX_FLOW_L_PER_MIN = 30.0
# The last probe reading may be this old to give the outlet temperature.
METER_PROBE_MAX_AGE = timedelta(minutes=60)
# Outlet probe (on the hot water pipe, e.g. a DS18B20 read every few seconds).
# The water standing in the pipe leaves first: readings this soon after the
# first litre of a draw do not tell the tank's outlet temperature.
OUTLET_SETTLE = timedelta(seconds=15)
# A reading this close to a counted litre is taken while the water flows
# (after the flow stops the pipe cools: not the tank's water).
OUTLET_FLOW_WINDOW = timedelta(seconds=15)
# The published outlet temperature is the measured one while it is this fresh.
OUTLET_FRESH = timedelta(minutes=2)
# A real shortage: this many readings while flowing below the comfort
# temperature by this margin (DS18B20: ±0.5 °C).
OUTLET_SHORTAGE_MARGIN = 0.5
OUTLET_SHORTAGE_READINGS = 3
# Stratification: probe drop per litre against the drop of a mixed tank.
STRATIFICATION_SETTLE = timedelta(minutes=10)  # after the last litre
MIN_STRATIFICATION_DROP = 4.0  # °C expected in a mixed tank (MAX6675: ±1 °C)
MIN_STRATIFICATION_RATIO = 0.2
MAX_STRATIFICATION_RATIO = 1.5
MAX_STRATIFICATION_SAMPLES = 20
MIN_STRATIFICATION_SAMPLES = 3
STRATIFICATION_BAND = 5.0  # °C, samples this close to a temperature are used
# The tank is treated as stratified (useful energy down to the mains water,
# times k_use) once the ratio is learned and clearly below a mixed tank's.
STRATIFIED_MAX_RATIO = 0.8
# With an outlet probe the stratification is measured at the outlet: at the
# end of a draw, the water still leaving this much above the mean of the
# model (a mixed tank delivers its mean, or less after the pipe). Only draws
# of this share of the volume or more: in smaller ones the mean barely moves.
# The median of the samples decides, from MIN_OUTLET_STRATIFICATION_SAMPLES.
OUTLET_STRATIFIED_MARGIN = 2.0  # °C
OUTLET_STRATIFICATION_MIN_SHARE = 0.1
MIN_OUTLET_STRATIFICATION_SAMPLES = 3
MAX_OUTLET_STRATIFICATION_SAMPLES = 20
# A probe in the thermostat's sheath sits low, by the cold water inlet: in a
# stratified tank it falls more than a mixed tank's (ratio above 1). Until the
# outlet decides, a ratio this high is taken as stratified.
SHEATH_STRATIFIED_MIN_RATIO = 1.25
# What the stratification was decided from (None: not known, mixed).
STRATIFICATION_BASIS_OUTLET = "outlet"
STRATIFICATION_BASIS_SHEATH = "sheath_ratio"
STRATIFICATION_BASIS_PROBE = "probe_ratio"
# With a meter the energy balance is trusted: the probe only corrects the
# model beyond this difference (resolution and noise of the probe).
METERED_PROBE_DEADBAND = 1.0  # °C

# Loss learning (rest windows)
LOSS_SETTLE = timedelta(minutes=30)  # after heating, draws or meter activity
LOSS_MIN_WINDOW = timedelta(hours=2)
LOSS_MAX_WINDOW = timedelta(hours=4)
MIN_LOSS_EXCESS = 10.0  # °C above ambient
MAX_LOSS_SCATTER = 1.0  # °C, median absolute residual
# Once UA is learned, a rest window that implies a UA outside this range of
# the current value is a slow draw (or a sensor glitch), not losses: a slow
# draw cannot be told apart from losses inside one window.
LOSS_PLAUSIBLE_RATIO = (0.5, 1.8)
# Merging an imported history with a running model: beyond these relative
# differences an estimated parameter of the running model is not coherent
# with the history and the history wins. Lists of measurements (cut-offs,
# capacity and usable factors) keep the source with more of them: each one
# is a real measurement, and the cut-off really varies from day to day.
MERGE_TOLERANCE = {"ua": 0.30, "power": 0.10}
MIN_LOSS_WINDOWS = 3
# Rest windows not used, by reason, so the reason can be told: "rising" (the
# probe went up: with the probe low in the tank, after a draw the cold water
# around it warms from the hot layer for hours), "low_excess", "scatter",
# "implausible" and "short" (interrupted after this long, before the minimum).
LOSS_SHORT_REPORT = timedelta(hours=1)
LOSS_REJECTION_REASONS = ("rising", "low_excess", "scatter", "implausible", "short")
# Heat losses by energy balance between two consecutive thermostat cut-offs
# (a full tank at both ends), with the hot water meter and the outlet probe:
#   losses = heater energy - metered draws - change of the stored energy
#   UA = losses / integral of (T_mean - T_ambient) dt
# Draws are litres times (outlet - mains), so the meter must be valid for the
# whole interval: a meter losing pulses would show as losses.
BALANCE_MIN_DURATION = timedelta(hours=12)
MAX_BALANCE_SAMPLES = 10
# With the probe in the sheath (rest windows are rare and biased by the
# stratification) the balance is the main source of UA from this many on:
# one interval of 12 h or more says more than a two-hour rest window. As
# many lets the status leave "learning" (like MIN_LOSS_WINDOWS windows).
MIN_BALANCE_SAMPLES = 1
# Litres without an outlet reading while flowing (Home Assistant records the
# probe only when it changes: a single litre often has none) are counted at
# the model's outlet temperature (calibrated). The uncertainty they add to UA
# has a random part, independent from draw to draw (root of the sum of the
# squares of the litres of each draw), and a systematic part of the model,
# common to all of them (on their total); both are added in quadrature. The
# interval is used only if it stays within the limit, and if they are at
# most BALANCE_MAX_UNMEASURED_SHARE of the litres.
BALANCE_UNMEASURED_RANDOM_ERROR = 10.0  # °C, per draw
BALANCE_UNMEASURED_SYSTEMATIC_ERROR = 3.0  # °C, common
BALANCE_MAX_UA_UNCERTAINTY = 0.15  # W/K
BALANCE_MAX_UNMEASURED_SHARE = 0.2
BALANCE_REJECTION_REASONS = (
    "short",  # under BALANCE_MIN_DURATION
    "gap",  # readings of the probe or the power missing
    "energy",  # the heater energy meter missing or reset
    "no_meter",  # no hot water meter
    "no_outlet",  # no outlet probe, or litres without a reading adding too
    # much uncertainty to UA (or more than BALANCE_MAX_UNMEASURED_SHARE)
    "outlet_uncalibrated",  # the outlet probe is not calibrated yet
    "meter_invalid",  # an interval of the meter invalidated by hand
    "meter_suspect",  # the meter check found it losing litres
    "maintenance",  # a maintenance window of the regulator
    "estimated",  # a draw estimated (across a gap of the meter)
    "implausible",  # losses not positive or UA out of range
)
MAX_LOSS_TIMES = 50  # times of the accepted rest windows kept
MAX_METER_INVALID = 20  # intervals of a non valid meter kept
RLS_FORGETTING = 0.95
RLS_INITIAL_COVARIANCE = 0.002
METER_IDLE_KWH = 0.001  # per sample

# Effective capacity learning (heating episodes without draws)
CAPACITY_SETTLE = POST_HEATING
MIN_CAPACITY_EPISODE_KWH = 0.3
MIN_CAPACITY_EPISODE_RISE = 2.0  # °C
MAX_CAPACITY_SAMPLES = 10


class ModelStatus(StrEnum):
    """Confidence in the tank state."""

    CALIBRATED = "calibrated"
    UNCERTAIN = "uncertain"
    LEARNING = "learning"


# Why the model is not calibrated (``TankState.status_reason``).
REASON_CALIBRATED = "calibrated"
# Uncertain: the stored energy is not anchored to a heating to the cut-off.
REASON_NEVER_CALIBRATED = "never_calibrated"
REASON_DATA_GAP = "data_gap"  # readings missing for more than LONG_GAP
# Learning: not enough rest windows to trust the heat losses.
REASON_FEW_LOSS_WINDOWS = "few_loss_windows"
# Learning: a new water heater (``reset_tank``), not heated to its cut-off yet.
REASON_TANK_RESET = "tank_reset"


class HeaterState(StrEnum):
    """Heating element state machine."""

    IDLE = "idle"
    HEATING = "heating"
    CHECKING = "checking"


@dataclass(frozen=True, slots=True)
class TankParams:
    """Physical parameters and comfort settings of the tank."""

    volume_l: float = 100.0
    rated_power_w: float = 1500.0
    mains_temperature: float = 17.0
    ambient_temperature: float = DEFAULT_AMBIENT_TEMPERATURE
    comfort_min_temperature: float = 38.0
    shower_temperature: float = 40.0
    cutoff_temperature: float = 68.0
    power_threshold_w: float = 50.0
    # Initial effective capacity factor k_cap (then learned).
    capacity_factor: float = DEFAULT_CAPACITY_FACTOR
    # The probe is at the top and sees the water leaving. False: it is in the
    # thermostat's sheath, low in the tank, where the cold water arrives; it
    # stays hot during the first litres of a draw and then falls quickly when
    # the cold front reaches it, long before the hot water at the top runs out.
    probe_at_top: bool = True
    # k_use while none is learned with the probe in the sheath (it cannot be
    # learned from that probe): a prudent share of the energy above mains.
    usable_factor_default: float = 0.85
    # Share of the volume below a probe in the sheath: the cold water fills it
    # before reaching the probe (24/11: about 30 L of 100 L).
    probe_volume_below: float = 0.3
    # Useful water (stratified, 0.16.4): layers at least this much above the
    # shower temperature (a layer below it cannot give a shower at it, and the
    # pipe loses some on the way). Shortages are still the outlet below the
    # comfort temperature.
    useful_margin: float = DEFAULT_USEFUL_MARGIN
    # Immersion outlet probe: litres of standing water in the pipe that leave
    # before the tank's (0: detected in each draw from the readings).
    outlet_purge_liters: float = 0.0
    # A shortage counts from this many litres below the comfort temperature
    # (without an outlet probe: litres of the draw) or this much energy
    # missing to reach the shower temperature.
    shortage_min_liters: float = 3.0
    shortage_min_wh: float = 50.0

    @property
    def useful_threshold(self) -> float:
        """Temperature above which a layer of a stratified tank is useful."""
        return self.shower_temperature + self.useful_margin

    @property
    def heat_capacity(self) -> float:
        """Return the heat capacity of the tank in kWh/K."""
        return self.volume_l * WATER_HEAT_CAPACITY_KWH_PER_L_K


@dataclass(frozen=True, slots=True)
class PowerDrop:
    """The heating element power fell below the threshold (event time)."""

    timestamp: datetime
    # The regulator asked for power at that instant (manual mode on or output
    # above 10 %) and had not just been lowered: the thermostat, not the
    # regulator, stopped the heating.
    demand: bool
    # The regulator was unavailable, restarted, did not heat in its mode or
    # asked for no power before the drop, or became unavailable or restarted
    # after it: never a thermostat cut-off.
    disturbed: bool = False
    # Regulator output at the drop (%), and whether it asked for more power
    # after it (then a later stop does not withdraw the demand).
    regulator: float | None = None
    insisted: bool = False
    # At full output (or in manual mode) at the drop and since: held there
    # for REGULATOR_HOLD, it counts as asking for more.
    full: bool = False


class PowerDropDetector:
    """Capture the regulator state at the instant the power falls.

    Fed with every state change of the power, regulator output and manual
    mode, in the order they happen, and of the regulator's health entities
    (mode, uptime, restart reason, output switch) when configured. The last
    drop is kept until the power rises again.
    """

    def __init__(
        self,
        threshold_w: float,
        active_modes: Iterable[str] = DEFAULT_REGULATOR_ACTIVE_MODES,
    ) -> None:
        """Initialise the detector."""
        self._threshold_w = threshold_w
        self._active_modes = frozenset(active_modes)
        self._regulator: float | None = None
        self._manual: bool | None = None
        self._falls: list[datetime] = []
        self._heating: bool | None = None
        self.drop: PowerDrop | None = None
        # Regulator health: sources in an abnormal state now (True when
        # unavailable), the recent moments it was disturbed, and the last
        # known uptime and restart reason (kept while unavailable, to see a
        # restart when it returns).
        self._abnormal: dict[str, bool] = {}
        self._disturbances: list[datetime] = []
        self._uptime: float | None = None
        self._restart_reason: str | None = None

    def _disturb(self, timestamp: datetime, unavailable: bool) -> None:
        """Record a moment the regulator was disturbed.

        ``unavailable``: it was lost or restarted, which is reported late and
        is the only disturbance that counts after the drop.
        """
        self._disturbances = [
            moment
            for moment in self._disturbances
            if timestamp - moment <= REGULATOR_DISTURBED_BEFORE
        ]
        self._disturbances.append(timestamp)
        drop = self.drop
        if (
            unavailable
            and drop is not None
            and not drop.disturbed
            and timedelta(0)
            <= timestamp - drop.timestamp
            <= REGULATOR_UNAVAILABLE_AFTER
        ):
            self.drop = replace(drop, disturbed=True)

    def _set_abnormal(
        self, timestamp: datetime, source: str, abnormal: bool, unavailable: bool
    ) -> None:
        """Track a source entering, staying in or leaving an abnormal state."""
        was = self._abnormal.pop(source, None)
        if abnormal:
            self._abnormal[source] = unavailable
            self._disturb(timestamp, unavailable)
        elif was is not None:
            self._disturb(timestamp, was)

    def _disturbed_at(self, timestamp: datetime) -> bool:
        """Return True if the regulator was disturbed shortly before ``timestamp``."""
        return bool(self._abnormal) or any(
            timedelta(0) <= timestamp - moment <= REGULATOR_DISTURBED_BEFORE
            for moment in self._disturbances
        )

    def update_mode(self, timestamp: datetime, value: str | None) -> None:
        """Record a regulator mode change (None: unavailable)."""
        self._set_abnormal(
            timestamp,
            "mode",
            value is None or value not in self._active_modes,
            value is None,
        )

    def update_uptime(self, timestamp: datetime, value: float | None) -> None:
        """Record the regulator uptime (s); a lower value is a restart."""
        self._set_abnormal(timestamp, "uptime", value is None, True)
        if value is None:
            return
        if self._uptime is not None and value < self._uptime:
            self._disturb(timestamp, True)
        self._uptime = value

    def update_restart_reason(self, timestamp: datetime, value: str | None) -> None:
        """Record the regulator's last restart reason; a new one is a restart."""
        self._set_abnormal(timestamp, "restart_reason", value is None, True)
        if value is None:
            return
        if self._restart_reason is not None and value != self._restart_reason:
            self._disturb(timestamp, True)
        self._restart_reason = value

    def update_output(self, timestamp: datetime, value: bool | None) -> None:
        """Record the regulator output switch (only its availability matters)."""
        self._set_abnormal(timestamp, "output", value is None, True)

    def _record_fall(self, timestamp: datetime) -> None:
        self._falls.append(timestamp)
        self._falls = [
            moment
            for moment in self._falls
            if timestamp - moment <= REGULATOR_FALLING_WINDOW
        ]

    def _after_drop(self, timestamp: datetime) -> PowerDrop | None:
        """The current drop, if ``timestamp`` is shortly after it."""
        drop = self.drop
        if (
            drop is not None
            and timedelta(0) <= timestamp - drop.timestamp <= REGULATOR_STOP_AFTER
        ):
            return drop
        return None

    def _withdraw(self, timestamp: datetime) -> None:
        """The regulator stopped right after the power fell: not a cut-off.

        Its state is reported a few seconds after the power, so a stop just
        after the drop may be its cause. Not once it asked for more power
        with the element drawing none: the thermostat had cut off.
        """
        drop = self._after_drop(timestamp)
        if drop is not None and drop.demand and not drop.insisted:
            self.drop = replace(drop, demand=False)

    def _held(self, timestamp: datetime) -> None:
        """Called before a regulator change: was it held at full since the drop?"""
        drop = self._after_drop(timestamp)
        if (
            drop is not None
            and drop.full
            and timestamp - drop.timestamp >= REGULATOR_HOLD
        ):
            self._insist(timestamp)

    def _insist(self, timestamp: datetime) -> None:
        """The regulator asked for more power right after the drop."""
        drop = self._after_drop(timestamp)
        if drop is not None and drop.demand and not drop.insisted:
            self.drop = replace(drop, insisted=True)

    def update_regulator(self, timestamp: datetime, value: float | None) -> None:
        """Record a regulator output change (%; None: unavailable)."""
        self._held(timestamp)
        if (
            (drop := self.drop) is not None
            and drop.full
            and not self._manual
            and (value is None or value < REGULATOR_FULL_PERCENT)
        ):
            self.drop = replace(drop, full=False)
        if (
            value is not None
            and self._regulator is not None
            and value < self._regulator
        ):
            if value <= REGULATOR_DEMAND_PERCENT:
                self._record_fall(timestamp)
                self._withdraw(timestamp)
            elif self._regulator - value >= REGULATOR_FALL_STEP:
                self._record_fall(timestamp)
        drop = self.drop
        if (
            value is not None
            and drop is not None
            and (
                value >= REGULATOR_FULL_PERCENT
                or (
                    drop.regulator is not None
                    and value >= drop.regulator + REGULATOR_INSIST_RISE
                )
            )
        ):
            self._insist(timestamp)
        self._regulator = value
        self._set_abnormal(
            timestamp, "regulator", value is None or value <= 0, value is None
        )

    def update_manual(self, timestamp: datetime, value: bool | None) -> None:
        """Record a manual mode change (full power requested when on)."""
        self._held(timestamp)
        if (
            (drop := self.drop) is not None
            and drop.full
            and value is not True
            and (self._regulator is None or self._regulator < REGULATOR_FULL_PERCENT)
        ):
            self.drop = replace(drop, full=False)
        if value is False and self._manual:
            self._record_fall(timestamp)
            self._withdraw(timestamp)
        elif value is True and not self._manual:
            self._insist(timestamp)
        self._manual = value
        self._set_abnormal(timestamp, "manual", value is None, True)

    @property
    def demand(self) -> bool:
        """Return True if the regulator currently asks for power."""
        return bool(self._manual) or (
            self._regulator is not None and self._regulator > REGULATOR_DEMAND_PERCENT
        )

    def update_power(self, timestamp: datetime, value: float | None) -> None:
        """Record a heating element power change (W)."""
        if value is None:
            return
        heating = value > self._threshold_w
        if heating:
            self.drop = None
        elif self._heating:
            falling = any(
                timedelta(0) <= timestamp - moment <= REGULATOR_FALLING_WINDOW
                for moment in self._falls
            )
            self.drop = PowerDrop(
                timestamp=timestamp,
                demand=self.demand and not falling,
                disturbed=self._disturbed_at(timestamp),
                regulator=self._regulator,
                full=bool(self._manual)
                or (
                    self._regulator is not None
                    and self._regulator >= REGULATOR_FULL_PERCENT
                ),
            )
        self._heating = heating


@dataclass(frozen=True, slots=True)
class TankSample:
    """One reading of the inputs (°C, W, kWh, %)."""

    timestamp: datetime
    temperature: float | None
    power: float | None
    energy: float | None = None
    regulator: float | None = None
    manual_mode: bool | None = None
    ambient_temperature: float | None = None
    # Last power drop seen by a PowerDropDetector, if any.
    power_drop: PowerDrop | None = None
    # A regulator (manual mode or PWM output) is configured. When it is but
    # its state is unavailable, a stop of the heating is left undecided: the
    # temperature backup criterion is only for installations without one.
    regulator_configured: bool = False
    # Hot water meter: cumulative litres and flow (L/min); ``meter_configured``
    # switches the draw detection from the probe to the litres.
    hot_water_volume: float | None = None
    hot_water_flow: float | None = None
    meter_configured: bool = False
    # Outlet probe: its readings (time, °C) and the meter's (time, litres)
    # since the previous sample, for the energy of each litre. Used only
    # with the meter and ``outlet_configured``.
    outlet_configured: bool = False
    outlet_readings: tuple[tuple[datetime, float], ...] = ()
    meter_readings: tuple[tuple[datetime, float], ...] = ()
    # Inlet probe on the pipe: the steady temperature of the cold water in
    # the last valid draw (its end, °C). The measured energy of that draw is
    # counted against it instead of the learned mains temperature.
    inlet_draw: tuple[datetime, float] | None = None
    # A maintenance window is open (devices updated or restarting): the model
    # keeps its energy balance but learns nothing, and the draws it detects
    # meanwhile are neither shortages nor part of the demand profile.
    maintenance: bool = False
    # The window is open only because of the device of the tank probe, which
    # gives no other input, and the hot water meter and the outlet probe are
    # valid: the draws they measure are still demand and their shortages
    # still count. What needs the tank probe (cut-off, losses, heater power,
    # stratification, k_use) is not learned, as in any window.
    maintenance_probe_only: bool = False

    @property
    def valid(self) -> bool:
        """Return True when the required inputs (probe and power) are present."""
        return self.temperature is not None and self.power is not None

    @property
    def regulator_known(self) -> bool:
        """Return True if the regulator state is known."""
        return self.regulator is not None or self.manual_mode is not None

    @property
    def regulator_demand(self) -> bool:
        """Return True if the regulator asks for power."""
        return bool(self.manual_mode) or (
            self.regulator is not None and self.regulator > REGULATOR_DEMAND_PERCENT
        )


@dataclass(frozen=True, slots=True)
class ConsumptionEvent:
    """A detected hot water draw."""

    start: datetime
    end: datetime
    energy_kwh: float
    start_temperature: float
    min_temperature: float
    while_heating: bool
    shortage: bool
    # Detected by the slow draw detector (60-minute window).
    slow: bool = False
    # Factor applied by the energy reconciliation (None: not reconciled).
    reconciled: float | None = None
    # Not observed: inferred from the probe drop across a gap of readings
    # (start and end are the bounds of the gap).
    estimated: bool = False
    # Litres measured by the hot water meter (None: no meter).
    liters: float | None = None
    # Overlaps a maintenance window: not a shortage, not learned as demand.
    maintenance: bool = False
    # It was a shortage until the maintenance window took it back.
    shortage_ignored: bool = False
    # Overlaps an interval where the hot water meter was not valid (by hand,
    # ``invalidate_meter``): not a shortage, not learned as demand.
    meter_invalid: bool = False
    # Shortage measured at the outlet: litres that came out below the comfort
    # temperature, and the energy they lacked to reach the shower temperature
    # (the demand the household really had). None / 0: not measured.
    short_liters: float | None = None
    missing_kwh: float = 0.0
    # Immersion outlet probe (0.23): energy delivered after the pipe's purge
    # (litre by litre, outlet minus inlet), the steady outlet temperature,
    # the litres of the purge and the inlet temperature used (None: not
    # measured).
    energy_measured_kwh: float | None = None
    outlet_stable_temperature: float | None = None
    purge_liters: float | None = None
    inlet_temperature: float | None = None

    @property
    def demand_kwh(self) -> float:
        """Return the energy the household wanted: drawn plus what was missing."""
        return self.energy_kwh + self.missing_kwh

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "energy_kwh": round(self.energy_kwh, 4),
            "start_temperature": round(self.start_temperature, 2),
            "min_temperature": round(self.min_temperature, 2),
            "while_heating": self.while_heating,
            "shortage": self.shortage,
            "slow": self.slow,
            "reconciled": (
                round(self.reconciled, 3) if self.reconciled is not None else None
            ),
            "estimated": self.estimated,
            "liters": round(self.liters, 1) if self.liters is not None else None,
            # Only shortages measured at the outlet carry them (0.16.5).
            **(
                {
                    "short_liters": round(self.short_liters, 1),
                    "missing_kwh": round(self.missing_kwh, 4),
                }
                if self.short_liters is not None
                else {}
            ),
            **({"maintenance": True} if self.maintenance else {}),
            **({"shortage_ignored": True} if self.shortage_ignored else {}),
            **({"meter_invalid": True} if self.meter_invalid else {}),
            # Only draws measured by an immersion outlet probe (0.23).
            **(
                {
                    "energy_measured_kwh": round(self.energy_measured_kwh, 4),
                    "outlet_stable_temperature": (
                        None
                        if self.outlet_stable_temperature is None
                        else round(self.outlet_stable_temperature, 2)
                    ),
                    "purge_liters": (
                        None
                        if self.purge_liters is None
                        else round(self.purge_liters, 1)
                    ),
                    "inlet_temperature": (
                        None
                        if self.inlet_temperature is None
                        else round(self.inlet_temperature, 2)
                    ),
                }
                if self.energy_measured_kwh is not None
                else {}
            ),
        }

    @property
    def metered(self) -> bool:
        """Return True if the draw was measured by the hot water meter."""
        return self.liters is not None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ConsumptionEvent:
        """Rebuild an event from :meth:`as_dict` output (or format 1)."""
        minimum = data.get("min_temperature", data.get("end_temperature"))
        if minimum is None:
            raise KeyError("min_temperature")
        return cls(
            start=datetime.fromisoformat(data["start"]),
            end=datetime.fromisoformat(data["end"]),
            energy_kwh=float(data["energy_kwh"]),
            start_temperature=float(data["start_temperature"]),
            min_temperature=float(minimum),
            while_heating=bool(data["while_heating"]),
            shortage=bool(data.get("shortage", False)),
            slow=bool(data.get("slow", False)),
            estimated=bool(data.get("estimated", False)),
            liters=None if data.get("liters") is None else float(data["liters"]),
            maintenance=bool(data.get("maintenance", False)),
            shortage_ignored=bool(data.get("shortage_ignored", False)),
            meter_invalid=bool(data.get("meter_invalid", False)),
            short_liters=(
                None
                if data.get("short_liters") is None
                else float(data["short_liters"])
            ),
            missing_kwh=float(data.get("missing_kwh") or 0.0),
            reconciled=(
                None if data.get("reconciled") is None else float(data["reconciled"])
            ),
            energy_measured_kwh=_optional(data.get("energy_measured_kwh")),
            outlet_stable_temperature=_optional(data.get("outlet_stable_temperature")),
            purge_liters=_optional(data.get("purge_liters")),
            inlet_temperature=_optional(data.get("inlet_temperature")),
        )


@dataclass(frozen=True, slots=True)
class TankState:
    """Published state of the tank model."""

    timestamp: datetime
    available: bool
    status: ModelStatus
    heater_state: HeaterState
    drawing: bool
    probe_temperature: float | None
    equivalent_temperature: float | None
    mains_temperature: float
    stored_energy_kwh: float | None
    useful_energy_kwh: float | None
    charge_percent: float | None
    liters_available: float | None  # useful litres (see DEFAULT_USABLE_FACTOR)
    liters_theoretical: float | None  # all the heat above mains, stratified
    cutoff_temperature: float
    cutoff_samples: tuple[float, ...]
    ua_w_per_k: float
    loss_windows: int
    capacity_factor: float
    capacity_samples: int
    usable_factor: float
    usable_samples: int
    heater_power_w: float
    calibration_count: int
    last_calibration: datetime | None
    last_consumption: ConsumptionEvent | None
    # Why the status is not "calibrated", and the evidence of each parameter.
    status_reason: str = REASON_CALIBRATED
    uncertain_since: datetime | None = None
    heater_power_samples: int = 0
    # Hot water meter: probe drop per litre against a mixed tank (1: mixed).
    stratification_ratio: float = 1.0
    stratification_samples: int = 0
    # Stratification learned: the useful energy is k_use times the energy
    # above the mains water, not the energy above the comfort temperature of
    # a mixed tank. ``useful_floor_temperature`` is that lower limit (the
    # comfort temperature, or the mains water when stratified).
    stratified: bool = False
    useful_floor_temperature: float = 38.0
    # What decided it (STRATIFICATION_BASIS_*; None: not enough evidence) and
    # the outlet samples: the median of how much the outlet stayed above the
    # mean of the model at the end of large draws.
    stratification_basis: str | None = None
    outlet_stratification_margin: float | None = None
    outlet_stratification_samples: int = 0
    # Temperature of the hot layer at the outlet (what the probe sees), as
    # opposed to the equivalent (mixed) temperature.
    outlet_temperature: float | None = None
    # The last thermostat cut-off observed, the highest probe reading with
    # the element still heating, and the ceiling of the model and the plan.
    last_cutoff: datetime | None = None
    heating_peak: float | None = None
    temperature_ceiling: float | None = None
    # Water at the top (what leaves first) and the profile's useful layers;
    # margin of the plan after shortages; lower bounds of k_use (0.16.4).
    top_temperature: float | None = None
    margin_liters: float = 0.0
    margin_temperature: float = 0.0
    usable_bounds: int = 0
    # Time constant of the mixing of the hot layer at rest, and its samples.
    mixing_tau_hours: float = 6.0
    mixing_samples: int = 0
    # The temperature profile in layers (0.21): the one the useful litres are
    # counted on, uniform at the mean for a mixed tank. None: no mean.
    profile: TankProfile | None = None
    # 0.23. The mean of a full tank: the cut-off less the offset of a probe
    # in the sheath over the water (the cut-off itself without one); None
    # only in states built by hand, which mean the cut-off.
    full_temperature: float | None = None
    probe_offset: float = 0.0
    # k_use by temperature of the top, for the plan: (°C, k_use) points,
    # rising. ``usable_factor`` is the one of a full tank;
    # ``usable_factor_now`` the one the litres available are counted with.
    usable_curve: tuple[tuple[float, float], ...] = ()
    usable_factor_now: float | None = None
    # Litres of hot water as they leave the tank (``liters_available`` are
    # litres at the shower temperature, mixed with cold water).
    hot_liters: float | None = None
    # Predicted against measured useful litres over the last draws: mean
    # absolute error (L and % of the prediction), mean signed error (L,
    # positive: the model promised more), and how many draws.
    accuracy_error_liters: float | None = None
    accuracy_error_percent: float | None = None
    accuracy_bias_liters: float | None = None
    accuracy_samples: int = 0
    # Immersion outlet probe: litres of the pipe's purge (median measured).
    purge_liters: float | None = None
    discarded_shortages: int = 0
    # 0.25. Probe in the sheath with a hot water meter: the tank in two
    # layers. Litres of the cold one (the height of the thermocline), the
    # temperature of the hot one, and what last set it: ``outlet``, ``sheath``
    # or ``none`` (the model alone). None: the layers are not followed.
    thermocline_liters: float | None = None
    hot_layer_temperature: float | None = None
    reconcile_source: str | None = None
    # 0.27. The temperature of the lower layer (the water below the
    # thermocline, which a heating warms first); the mean when the tank is
    # one layer. None: the layers are not followed.
    lower_layer_temperature: float | None = None
    # 0.25.1, for the plan: k_use by temperature of a hot layer a probe has
    # measured, and the hours that measurement still stands (0: not measured).
    usable_curve_measured: tuple[tuple[float, float], ...] = ()
    hot_measured_hours: float = 0.0

    @property
    def full(self) -> float:
        """The mean temperature of a full tank (°C)."""
        if self.full_temperature is not None:
            return self.full_temperature
        return self.cutoff_temperature

    def loss_power_w(self, ambient_temperature: float) -> float | None:
        """Return the current standing loss in W."""
        if self.equivalent_temperature is None:
            return None
        return self.ua_w_per_k * (self.equivalent_temperature - ambient_temperature)


@dataclass(slots=True)
class _HistoryPoint:
    timestamp: datetime
    probe: float


@dataclass(slots=True)
class _ActiveEvent:
    start: datetime
    start_temperature: float
    energy_kwh: float
    min_probe: float
    min_time: datetime
    detected: datetime
    while_heating: bool
    slow: bool = False
    # Draw energy accumulated when the probe crossed the comfort temperature.
    energy_at_comfort: float | None = None


@dataclass(slots=True)
class _MeterDraw:
    """A draw measured by the hot water meter, still running."""

    start: datetime
    last_flow: datetime
    outlet: float  # tank temperature when it started (°C)
    liters: float = 0.0
    energy_kwh: float = 0.0
    min_probe: float | None = None
    heating: bool = False
    estimated: bool = False  # litres counted across a gap of the meter
    energy_at_comfort: float | None = None
    # Outlet probe: first litre, last settled reading while flowing, litres
    # before it fell below the shower temperature, readings below comfort,
    # and the model when the draw started (for k_use).
    flow_start: datetime | None = None
    settled_outlet: float | None = None
    outlet_min: float | None = None
    liters_at_shower: float | None = None
    below_comfort: int = 0
    start_equivalent: float | None = None
    start_floor: float | None = None
    # Last settled outlet reading minus the mean of the model then (°C).
    outlet_margin: float | None = None
    # k_use: the outlet reached the shower temperature stably (since when the
    # current run above it started), readings in a row below it afterwards,
    # and the last reading already looked at.
    outlet_hot: bool = False
    outlet_hot_since: datetime | None = None
    outlet_below_streak: int = 0
    outlet_fall_liters: float | None = None  # at the first reading below
    outlet_seen: datetime | None = None
    # k_use (0.16.4): useful litres of the profile when it started (k = 1),
    # shower litres served above comfort, the highest settled reading, and
    # whether the outlet fell below comfort after reaching it.
    start_useful: float | None = None
    served_liters: float = 0.0
    outlet_peak: float | None = None
    comfort_fell: bool = False
    below_comfort_liters: float = 0.0
    # Litres that came out below the comfort temperature (settled readings)
    # and the energy they lacked to reach the shower temperature.
    short_liters: float = 0.0
    missing_kwh: float = 0.0
    # Mixing at rest: the end of the previous draw (time, top, mean) when the
    # stretch since then was quiet and long enough.
    mixing_anchor: tuple[datetime, float, float] | None = None
    # Immersion outlet probe (0.23): the pipe is purged, the litres that
    # left before, the reading that ended the purge, whether it was found
    # steady, the last reading (time, °C), the litres and litres times °C
    # measured after the purge, and what the model said when it started.
    immersion: bool = False
    purged: bool = False
    purge_liters: float = 0.0
    purge_temperature: float | None = None
    purge_steady: bool = False
    last_outlet: tuple[datetime, float] | None = None
    measured_liters: float = 0.0
    measured_sum: float = 0.0
    start_liters: float | None = None
    start_top: float | None = None
    discard_reason: str | None = None
    # 0.33.3: the last readings while flowing (time, °C), whether the last
    # one found the outlet settled, and whether any did since the purge.
    outlet_trail: list[tuple[datetime, float]] = field(default_factory=list)
    outlet_steady: bool = False
    outlet_settled: bool = False


@dataclass(slots=True)
class _StratificationProbe:
    """Probe drop against the metered draws since a reading before them."""

    start_probe: float
    start_time: datetime
    expected: float = 0.0  # °C the model drops for the metered energy
    heating: bool = False


@dataclass(slots=True)
class _HeaterTracker:
    state: HeaterState = HeaterState.IDLE
    episode_energy: float = 0.0
    below_since: datetime | None = None
    demand_since: datetime | None = None
    last_heating_end: datetime | None = None
    last_heating_sample: datetime | None = None
    # Regulator demand captured when the power fell (None: not known).
    drop_demand: bool | None = None
    # Highest probe reading from the power drop to the confirmation: the
    # probe in the sheath keeps rising a little after the cut, then falls.
    # Of two consecutive readings, the lower one: a single spike is noise.
    peak_probe: float | None = None
    last_reading: float | None = None


@dataclass(slots=True)
class _CapacityEpisode:
    """A heating episode used to learn the effective capacity factor."""

    start_probe: float
    energy_kwh: float = 0.0
    draw_seen: bool = False
    probe_sum: float = 0.0
    ambient_sum: float = 0.0
    samples: int = 0
    hours: float = 0.0


@dataclass(slots=True)
class _Anchor:
    """A settled state after a heating, start of an energy balance."""

    time: datetime
    probe: float
    heat_kwh: float = 0.0
    loss_kwh: float = 0.0


@dataclass(frozen=True, slots=True)
class Reconciliation:
    """Result of an energy balance between two settled heatings."""

    start: datetime
    end: datetime
    heat_kwh: float
    loss_kwh: float
    measured_kwh: float
    actual_kwh: float
    factor: float | None

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "heat_kwh": round(self.heat_kwh, 3),
            "loss_kwh": round(self.loss_kwh, 3),
            "measured_kwh": round(self.measured_kwh, 3),
            "actual_kwh": round(self.actual_kwh, 3),
            "factor": round(self.factor, 3) if self.factor is not None else None,
        }


@dataclass(frozen=True, slots=True)
class _UsableObservation:
    """A real shortage, waiting for the reconciliation of its interval."""

    anchor_time: datetime
    anchor_probe: float
    energy_before_kwh: float  # draws since the anchor, before this one
    energy_until_comfort_kwh: float  # this draw until the comfort crossing
    mains: float
    shower: float
    comfort: float
    volume_l: float


@dataclass(slots=True)
class _BalanceWindow:
    """Energy balance since the last thermostat cut-off."""

    start: datetime
    stored_kwh: float  # C · (T - T_mains) at the cut-off
    heater_kwh: float  # heater energy meter reading at the cut-off
    last_time: datetime
    last_heater_kwh: float
    kelvin_hours: float = 0.0  # integral of (T_mean - T_ambient) dt
    draws_kwh: float = 0.0
    liters: float = 0.0
    unmeasured_liters: float = 0.0  # without an outlet reading
    unmeasured_squares: float = 0.0  # sum of (litres of each such draw)²
    invalid: str | None = None


@dataclass(slots=True)
class _LossWindow:
    points: list[tuple[datetime, float]] = field(default_factory=list)
    ambient_sum: float = 0.0
    ambients: list[float] = field(default_factory=list)


class TankModel:
    """Energy-balance model of the tank, updated once per sample."""

    def __init__(self) -> None:
        """Create an uninitialised model (state taken from the first sample)."""
        self._equivalent: float | None = None
        self._ua = DEFAULT_UA
        self._ua_covariance = RLS_INITIAL_COVARIANCE
        self._loss_windows = 0
        self._loss_rejections: dict[str, int] = {}
        self._last_loss_rejection: dict[str, Any] | None = None
        # UA by energy balance between cut-offs: accepted samples (details),
        # intervals not used by reason, the last one, and the open interval.
        self._balance_samples: list[dict[str, Any]] = []
        self._balance_rejections: dict[str, int] = {}
        self._last_balance_rejection: dict[str, Any] | None = None
        self._balance: _BalanceWindow | None = None
        self._loss_rejected = 0  # runtime: windows rejected as implausible
        self._capacity_samples: list[float] = []
        self._heater_power_w: float | None = None
        self._heater_power_samples = 0
        # Learned cut-offs (time, °C), oldest first; the time is None for
        # samples saved before 0.12.3. Samples discarded by hand are kept
        # apart, so a history import does not bring them back.
        self._cutoffs: list[tuple[datetime | None, float]] = []
        # Highest probe reading while the element kept drawing power (two
        # consecutive readings: a single spike does not count). The
        # thermostat had not cut there: the cut-off is at least that high.
        self._heating_peak: float | None = None
        self._heating_peak_time: datetime | None = None
        self._last_heating_reading: float | None = None
        # The current sample is a maintenance sample only because the meter
        # was not valid: the cut-off does not depend on the meter.
        self._meter_only_maintenance = False
        self._discarded_cutoffs: list[tuple[datetime | None, float]] = []
        self._uncertain = True
        self._uncertain_reason = REASON_NEVER_CALIBRATED
        self._uncertain_since: datetime | None = None
        self._calibration_count = 0
        self._last_calibration: datetime | None = None
        self._last_valid_time: datetime | None = None
        self._last_energy: float | None = None
        self._last_power: float | None = None
        self._consumptions: deque[ConsumptionEvent] = deque(maxlen=MAX_CONSUMPTIONS)
        # Maintenance windows seen lately (start, end), and whether this sample
        # is in one: nothing is learned from it.
        self._maintenance_spans: deque[tuple[datetime, datetime]] = deque(
            maxlen=MAX_MAINTENANCE_SPANS
        )
        self._maintenance = False
        # Hot water meter: last reading, (temperature, ratio) samples of the
        # stratification, and how far the probe is expected above the model.
        self._meter_volume: float | None = None
        self._meter_time: datetime | None = None
        self._stratification: list[tuple[float, float]] = []
        self._stratification_offset = 0.0
        # Probe in the thermostat's sheath: temperature of the hot layer at
        # the top (the last full charge, less the losses; draws do not lower
        # it while hot water remains).
        self._hot: float | None = None
        # ... and, with a hot water meter too, the litres of the cold layer
        # below it: those drawn since the tank was last mixed (None: not
        # followed). What last set the hot layer (outlet or sheath) and when.
        self._cold_liters: float | None = None
        self._hot_source: str | None = None
        self._hot_anchored: datetime | None = None
        # 0.27. The tank was left uniform (a thermostat cut-off, or a heating
        # that merged the layers) and no draw of SHEATH_UNIFORM_MAX_DRAW_L
        # has been made since: the probe in the sheath can tell the
        # temperature of the hot layer.
        self._uniform = True
        # The estimate made without the probe was adopted: the next sample
        # is taken as the first one after a gap.
        self._resume_gap = False
        # Accuracy samples of an older basis dropped when the store was read.
        self.accuracy_discarded = 0
        # When the water heater was replaced (``reset_tank``): a history
        # import learns the tank only from then on.
        self._tank_since: datetime | None = None
        # k_use measured by an outlet probe (useful litres until the outlet
        # falls below the shower temperature): preferred to the old samples.
        self._outlet_usable_samples: list[float] = []
        # Lower bounds of k_use: draws that did not run out (0.16.4).
        self._usable_bounds: list[float] = []
        # Margin of the plan after shortages (steps), clean draws since the
        # last change, and the last shortage that raised it.
        self._margin_level = 0
        self._clean_uses = 0
        self._last_margin_raise: datetime | None = None
        # Time constant of the mixing at rest, learned (h), and the last
        # sample refused; runtime: the end of the last draw, if quiet since.
        self._mixing_samples: list[float] = []
        self.last_mixing_rejection: dict[str, Any] | None = None
        self._mixing_anchor: tuple[datetime, float, float] | None = None
        # Runtime: outlet k_use samples of an old format forgotten on load.
        self.discarded_outlet_usable = 0
        # When each learning sample was taken (None: before 0.14.1), so that
        # an interval of bad data can take back what it taught.
        self._stratification_times: list[datetime | None] = []
        # Outlet probe: outlet minus the mean of the model at the end of
        # large draws (°C), oldest first, and when each was taken.
        self._outlet_margins: list[float] = []
        self._outlet_margin_times: list[datetime | None] = []
        # The last sample came with an outlet probe configured.
        self._outlet_configured = False
        self._usable_times: list[datetime | None] = []
        self._outlet_usable_times: list[datetime | None] = []
        self._loss_times: list[datetime] = []  # accepted rest windows
        # Intervals where the hot water meter was not valid (by hand).
        self._meter_invalid: list[tuple[datetime, datetime]] = []
        # The meter counts much less than the probes show (automatic): the
        # draws are estimated from the probe until it counts well again.
        self.meter_check = MeterCheck()
        # The outlet probe reads less than the water (it loses heat to the
        # room): learned after cut-offs, not used by the model until then.
        self.outlet_calibration = OutletCalibration()
        self._outlet_present = False  # configured, calibrated or not
        # 0.23. Temperature of the top when each outlet k_use sample was
        # taken (None: before 0.23), litres of the pipe's purge measured,
        # shortages not counted (with the reason) and the predictions of the
        # useful litres against what the draws measured.
        self._outlet_usable_tops: list[float | None] = []
        self._purge_samples: list[float] = []
        self._discarded_shortages: deque[dict[str, Any]] = deque(
            maxlen=MAX_DISCARDED_SHORTAGES
        )
        self._accuracy: deque[dict[str, Any]] = deque(maxlen=MAX_ACCURACY_SAMPLES)
        # The last correction of the stored energy by a measured draw.
        self.last_draw_reconciliation: dict[str, Any] | None = None
        # The probe is in the thermostat's sheath (from the last sample).
        self._sheath = False
        # Runtime: the quiet stretch the sheath is learning the mixing from
        # (start, deficit under the mean then, last deficit and its time, the
        # probe's rise since the start).
        self._sheath_rest: tuple[datetime, float, float, datetime, float] | None = None
        self._sheath_start = 0.0  # the probe (water) when the stretch started

        # Runtime only (not persisted)
        self._filter = ProbeFilter(tau_s=FILTER_TAU_S)
        self._probe: float | None = None
        self._heater = _HeaterTracker()
        self._history: deque[_HistoryPoint] = deque()
        self._residuals: deque[tuple[datetime, float]] = deque()
        self._event: _ActiveEvent | None = None
        self._last_consumption_end: datetime | None = None
        self._last_meter_activity: datetime | None = None
        self._quiet_since: datetime | None = None
        self._loss = _LossWindow()
        self._episode: _CapacityEpisode | None = None
        self._anchor: _Anchor | None = None
        self._reconciliations: deque[Reconciliation] = deque(maxlen=MAX_RECONCILIATIONS)
        self._usable_samples: list[float] = []
        self._pending_usable: list[_UsableObservation] = []
        self._meter_draw: _MeterDraw | None = None
        self._strat_probe: _StratificationProbe | None = None
        self._last_probe_time: datetime | None = None
        # Last outlet reading taken while the water flowed (time, °C).
        self._outlet_measured: tuple[datetime, float] | None = None
        # Inlet probe: the steady cold water of its last valid draw (end, °C).
        self._inlet_draw: tuple[datetime, float] | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def _cutoff_samples(self) -> list[float]:
        """Learned cut-off temperatures, oldest first."""
        return [value for _, value in self._cutoffs]

    @_cutoff_samples.setter
    def _cutoff_samples(self, values: list[float]) -> None:
        """Replace the samples by temperatures without a time (tests, old data)."""
        self._cutoffs = [(None, float(value)) for value in values]

    @property
    def consumptions(self) -> list[ConsumptionEvent]:
        """Return the most recent detected draws, oldest first."""
        return list(self._consumptions)

    @property
    def reconciliations(self) -> list[Reconciliation]:
        """Return the recent energy balances, oldest first."""
        return list(self._reconciliations)

    @property
    def ua(self) -> float:
        """Return the learned loss coefficient UA (W/K)."""
        return self._ua

    def capacity_factor(self, params: TankParams) -> float:
        """Return the learned effective capacity factor k_cap."""
        if not self._capacity_samples:
            return params.capacity_factor
        return _clamp(
            median(self._capacity_samples), MIN_CAPACITY_FACTOR, MAX_CAPACITY_FACTOR
        )

    @property
    def usable_factor(self) -> float:
        """Return the learned share of the useful litres really available.

        Measured at the outlet when there are such samples; otherwise the
        ones learned from the probe's shortages.
        """
        samples = self._outlet_usable_in_use() or self._usable_samples
        if not samples:
            return DEFAULT_USABLE_FACTOR
        return self._with_bounds(
            _clamp(median(samples), MIN_USABLE_FACTOR, MAX_USABLE_FACTOR)
        )

    def _with_bounds(self, factor: float) -> float:
        """Raise a learned k_use to what draws that did not run out proved.

        The second highest bound, so that one false reading does not. Only
        over exact samples: bounds alone never raise the default (0.23), and
        nothing learned goes above :data:`MAX_USABLE_FACTOR`.
        """
        if len(self._usable_bounds) < MIN_USABLE_BOUNDS:
            return factor
        bound = sorted(self._usable_bounds)[-2]
        return _clamp(max(factor, bound), MIN_USABLE_FACTOR, MAX_USABLE_FACTOR)

    @property
    def usable_bounds(self) -> list[float]:
        """Lower bounds of k_use from draws that did not run out, oldest first."""
        return list(self._usable_bounds)

    @property
    def margin_liters(self) -> float:
        """Litres the plan adds to every requirement after recent shortages."""
        return self._margin_level * SHORTAGE_MARGIN_STEP_L

    @property
    def mixing_tau_hours(self) -> float:
        """Time constant of the mixing of the hot layer at rest (h)."""
        if not self._mixing_samples:
            return TOP_MIXING_TAU.total_seconds() / 3600
        return sum(self._mixing_samples) / len(self._mixing_samples)

    @property
    def mixing_samples(self) -> list[float]:
        """Learned mixing time constants (h), oldest first."""
        return list(self._mixing_samples)

    def _learn_mixing(self, draw: _MeterDraw) -> None:
        """Mixing time constant from a draw after a quiet stretch."""
        anchor = draw.mixing_anchor
        if (
            anchor is None
            or draw.outlet_peak is None
            or draw.start_equivalent is None
            or draw.heating
            or draw.estimated
            or draw.liters < OUTLET_SAMPLE_MIN_L
        ):
            return
        when, top, mean = anchor
        hours = (draw.start - when).total_seconds() / 3600
        before = top - mean
        after = draw.outlet_peak - draw.start_equivalent
        details = {
            "time": draw.start.isoformat(),
            "hours": round(hours, 2),
            "excess_before": round(before, 2),
            "excess_after": round(after, 2),
        }
        reason = None
        if before < MIXING_MIN_EXCESS:
            reason = "small_excess"
        elif after < MIXING_MIN_RESIDUAL or after >= before:
            reason = "no_decay" if after >= before else "mixed"
        if reason is not None:
            self.last_mixing_rejection = {"reason": reason, **details}
            return
        self._add_mixing_sample(hours / math.log(before / after), details)

    @property
    def margin_temperature(self) -> float:
        """Degrees the plan adds to the comfort temperature after shortages."""
        return self._margin_level * SHORTAGE_MARGIN_STEP_C

    @property
    def margin_state(self) -> dict[str, Any]:
        """Margin after shortages: level, clean draws, last raise."""
        return {
            "level": self._margin_level,
            "liters": self.margin_liters,
            "temperature": self.margin_temperature,
            "clean_uses": self._clean_uses,
            "clean_uses_to_lower": CLEAN_USES_TO_LOWER,
            "last_raise": _iso(self._last_margin_raise),
        }

    def _outlet_usable_in_use(self) -> list[float]:
        """Outlet k_use samples, once there are enough of them to be used."""
        if len(self._outlet_usable_samples) < MIN_OUTLET_USABLE_SAMPLES:
            return []
        return self._outlet_usable_samples

    @property
    def usable_samples(self) -> int:
        """Samples behind k_use (the outlet ones when there are enough)."""
        return len(self._outlet_usable_in_use() or self._usable_samples)

    @property
    def outlet_usable_samples(self) -> list[float]:
        """k_use samples measured at the outlet, oldest first."""
        return list(self._outlet_usable_samples)

    def usable_factor_for(self, params: TankParams) -> float:
        """Return k_use: learned, or the default while none is learned.

        The default is 1.0 with the probe at the top (as before 0.12.3) and
        ``params.usable_factor_default`` with the probe in the sheath, which
        cannot teach it.
        """
        default = (
            DEFAULT_USABLE_FACTOR
            if params.probe_at_top
            else params.usable_factor_default
        )
        outlet = self._outlet_usable_in_use()
        if outlet:
            # A sample taken with a tepid tank is brought to what it says of
            # a hot one (see :meth:`usable_factor_at`).
            tops = _aligned(self._outlet_usable_samples, self._outlet_usable_tops)
            values = [
                value / self._tepid_share(params, top)
                for value, top in zip(outlet, tops, strict=True)
            ]
            return self._with_bounds(
                _clamp(median(values), MIN_USABLE_FACTOR, MAX_USABLE_FACTOR)
            )
        if self._usable_samples:
            return self.usable_factor
        return default

    def usable_factor_at(
        self, params: TankParams, top: float | None, *, measured: bool = False
    ) -> float:
        """Return k_use with the top of the tank at ``top`` (°C).

        The median of the exact samples taken near that temperature, from
        :data:`MIN_USABLE_NEAR` on. Without them, :meth:`usable_factor_for`;
        with the probe in the sheath, lowered for a tepid tank
        (:data:`USABLE_TEPID_SHARE`) unless the top is ``measured`` and at
        least :data:`USABLE_TEPID_EXCESS` above the shower temperature: the
        ramp up to the full k_use stands for a top the model only assumes
        (the one case behind it had 30 L of hot water where the model held
        88 L); a top barely above the shower temperature mixes away anyway.
        """
        base = self.usable_factor_for(params)
        if top is None:
            return base
        tops = _aligned(self._outlet_usable_samples, self._outlet_usable_tops)
        near = [
            value
            for value, at in zip(self._outlet_usable_samples, tops, strict=True)
            if at is not None and abs(at - top) <= USABLE_NEAR_BAND
        ]
        if len(near) >= MIN_USABLE_NEAR:
            return _clamp(median(near), MIN_USABLE_FACTOR, MAX_USABLE_FACTOR)
        if measured and top - params.shower_temperature >= USABLE_TEPID_EXCESS:
            return base
        return max(MIN_USABLE_FACTOR, base * self._tepid_share(params, top))

    def usable_factor_now(self, params: TankParams) -> float:
        """k_use the litres available now are counted with."""
        if not self.is_stratified(params):
            return self.usable_factor_for(params)
        return self.usable_factor_at(
            params, self.top_temperature(params), measured=self._hot_measured()
        )

    def _hot_measured(self) -> bool:
        """Whether a probe set the hot layer not long ago (two layers only)."""
        return (
            self._cold_liters is not None
            and self._hot_source is not None
            and self._hot_anchored is not None
            and self._last_valid_time is not None
            and self._last_valid_time - self._hot_anchored <= HOT_ANCHOR_FRESH
        )

    def _hot_measured_hours(self) -> float:
        """Hours the hot layer still counts as measured (0: it does not)."""
        if not self._hot_measured():
            return 0.0
        assert self._hot_anchored is not None and self._last_valid_time is not None
        left = HOT_ANCHOR_FRESH - (self._last_valid_time - self._hot_anchored)
        return max(0.0, left.total_seconds() / 3600)

    def layers(self, params: TankParams) -> tuple[float, float, float] | None:
        """The two layers of the tank: hot (°C), cold litres, cold (°C).

        None when they are not followed (no hot water meter, the probe at
        the top, or no mean yet): the linear profile is used then.
        """
        mean = self._equivalent
        if mean is None or self._cold_liters is None or params.probe_at_top:
            return None
        top = self.top_temperature(params)
        assert top is not None
        liters, cold = cold_layer(
            params.volume_l, mean, top, params.mains_temperature, self._cold_liters
        )
        return top, liters, cold

    @property
    def reconcile_source(self) -> str:
        """What last set the hot layer: ``outlet``, ``sheath`` or ``none``."""
        return self._hot_source or SOURCE_NONE

    def thermocline_above_probe(self, params: TankParams) -> bool:
        """Whether the cold water has reached a probe in the sheath.

        From the litres drawn since the tank was last mixed: the volume
        below the probe less :data:`THERMOCLINE_MARGIN_L`.
        """
        layers = self.layers(params)
        if layers is None:
            return False
        below = _clamp(params.probe_volume_below, 0.0, 0.95) * params.volume_l
        return layers[1] >= below - THERMOCLINE_MARGIN_L

    @staticmethod
    def _tepid_share(params: TankParams, top: float | None) -> float:
        """Share of the k_use of a hot tank that a tepid one gives.

        1 with the probe at the top (it measures the top) or without a
        temperature; with the probe in the sheath, from
        :data:`USABLE_TEPID_SHARE` to 1 with the excess of the top over the
        shower temperature.
        """
        if params.probe_at_top or top is None:
            return 1.0
        excess = top - params.shower_temperature
        if excess >= USABLE_FULL_EXCESS:
            return 1.0
        if excess <= USABLE_TEPID_EXCESS:
            return USABLE_TEPID_SHARE
        return USABLE_TEPID_SHARE + (1 - USABLE_TEPID_SHARE) * (
            excess - USABLE_TEPID_EXCESS
        ) / (USABLE_FULL_EXCESS - USABLE_TEPID_EXCESS)

    def usable_curve(
        self, params: TankParams, *, measured: bool = False
    ) -> tuple[tuple[float, float], ...]:
        """k_use by temperature of the top, rising (empty: the same at all).

        ``measured``: the curve for a top a probe has measured (see
        :meth:`usable_factor_at`).
        """
        points: list[tuple[float, float]] = []
        best = 0.0
        steps = int(USABLE_CURVE_SPAN / USABLE_CURVE_STEP)
        for index in range(steps + 1):
            top = params.shower_temperature + index * USABLE_CURVE_STEP
            best = max(best, self.usable_factor_at(params, top, measured=measured))
            points.append((top, round(best, 4)))
        if all(abs(value - points[0][1]) < 1e-6 for _, value in points):
            return ()
        return tuple(points)

    def liters_now(self, params: TankParams) -> float | None:
        """Useful litres now (at the shower temperature), with k_use."""
        raw = self.raw_useful_liters(params)
        if raw is None:
            return None
        return self.usable_factor_now(params) * raw

    def probe_offset(self, params: TankParams) -> float:
        """How much a probe in the sheath reads above the water (°C).

        Measured by an immersion outlet probe: what the model expected after
        a thermostat cut-off (the probe at the cut-off, less the losses)
        against what the first long draw delivered. 0 without such a probe
        or with the tank probe at the top.
        """
        calibration = self.outlet_calibration
        if params.probe_at_top or not calibration.immersion or not calibration.samples:
            return 0.0
        return _clamp(
            median(sample.expected - sample.reading for sample in calibration.samples),
            *PROBE_OFFSET_RANGE,
        )

    def full_temperature(self, params: TankParams) -> float:
        """Mean temperature of the water of a full tank (°C)."""
        return self.cutoff_temperature(params) - self.probe_offset(params)

    def mean_ceiling(self, params: TankParams) -> float:
        """The highest mean the model accepts.

        Once the cut-off is learned, the full tank plus
        :data:`MEAN_CEILING_TOLERANCE`; until then :meth:`temperature_ceiling`.
        """
        samples = self._cutoff_samples
        learned = len(samples) >= MIN_CUTOFF_SAMPLES or (
            len(samples) == 2 and abs(samples[0] - samples[1]) < CUTOFF_PAIR_SPREAD
        )
        offset = self.probe_offset(params)
        if learned:
            return self.cutoff_temperature(params) - offset + MEAN_CEILING_TOLERANCE
        return self.temperature_ceiling(params) - offset

    def purge_limit(self) -> float:
        """Litres after which the pipe is purged even if never steady."""
        if len(self._purge_samples) < MIN_OUTLET_USABLE_SAMPLES:
            return PURGE_DEFAULT_LIMIT_L
        return _clamp(1.25 * max(self._purge_samples), *PURGE_LIMIT_RANGE)

    @property
    def purge_liters(self) -> float | None:
        """Median litres of the pipe's purge measured (None: none yet)."""
        return median(self._purge_samples) if self._purge_samples else None

    @property
    def discarded_shortages(self) -> list[dict[str, Any]]:
        """Shortages not counted, with the reason, oldest first."""
        return [dict(item) for item in self._discarded_shortages]

    @property
    def accuracy_samples(self) -> list[dict[str, Any]]:
        """Predicted against measured useful litres per draw, oldest first."""
        return [dict(item) for item in self._accuracy]

    def accuracy(self) -> dict[str, Any] | None:
        """Mean error of the predicted useful litres over the last draws."""
        samples = list(self._accuracy)[-ACCURACY_WINDOW:]
        if not samples:
            return None
        errors = [float(item["error_l"]) for item in samples]
        predicted = sum(float(item["predicted_l"]) for item in samples)
        absolute = sum(abs(value) for value in errors)
        return {
            "error_l": absolute / len(errors),
            "bias_l": sum(errors) / len(errors),
            "error_percent": 100 * absolute / predicted if predicted > 0 else None,
            "samples": len(samples),
            "exact_samples": sum(bool(item.get("exact")) for item in samples),
        }

    def reset_cutoff_calibration(self, now: datetime) -> dict[str, int]:
        """The tank probe was replaced: forget what was learned with it.

        The cut-off samples (also the discarded ones), the highest reading
        while heating and, with an immersion outlet probe, the offset of the
        tank probe over the water (its samples). Everything else is kept:
        heat losses, heater power, capacity, usable factor, stratification,
        mixing, draws and the outlet probe's own settings. The model stays
        uncertain until a heating reaches the thermostat cut-off again.
        """
        removed = {
            "cutoff_samples": len(self._cutoffs),
            "discarded_cutoffs": len(self._discarded_cutoffs),
            "offset_samples": 0,
        }
        self._cutoffs.clear()
        self._discarded_cutoffs.clear()
        self._heating_peak = None
        self._heating_peak_time = None
        self._last_heating_reading = None
        calibration = self.outlet_calibration
        if calibration.immersion:
            removed["offset_samples"] = len(calibration.samples)
            calibration.samples = []
            calibration.last_rejection = None
        calibration.abandon()
        self._balance = None  # the interval started at a cut-off of the old probe
        self._sheath_rest = None
        self._heater = _HeaterTracker()
        self._filter.reset()
        self._set_uncertain(REASON_NEVER_CALIBRATED, now)
        return removed

    def reset_usable_factor(self) -> int:
        """Forget the learned k_use samples; return how many there were."""
        count = len(self._usable_samples) + len(self._outlet_usable_samples)
        self._usable_samples.clear()
        self._outlet_usable_samples.clear()
        self._outlet_usable_tops.clear()
        self._usable_bounds.clear()
        self._pending_usable = []
        return count

    def stratification_ratio(self, temperature: float | None = None) -> float:
        """Return the probe drop per metered energy against a mixed tank.

        1 means the probe falls as if the tank were fully mixed; less, that
        the water at the probe stays hot while cold water enters below it.
        Samples taken near ``temperature`` are preferred.
        """
        samples = self._stratification
        if temperature is not None:
            near = [
                ratio
                for start, ratio in samples
                if abs(start - temperature) <= STRATIFICATION_BAND
            ]
            if len(near) >= MIN_STRATIFICATION_SAMPLES:
                return median(near)
        if len(samples) >= MIN_STRATIFICATION_SAMPLES:
            return median(ratio for _, ratio in samples)
        return 1.0

    def is_stratified(self, params: TankParams) -> bool:
        """Return True when the tank is known to be stratified."""
        return self.stratification_basis(params)[0]

    def stratification_basis(self, params: TankParams) -> tuple[bool, str | None]:
        """Return whether the tank is stratified and what decided it.

        With an outlet probe, from :data:`MIN_OUTLET_STRATIFICATION_SAMPLES`
        large draws on, the outlet decides: the water kept leaving at least
        :data:`OUTLET_STRATIFIED_MARGIN` above the mean of the model (median).
        Before that, a probe in the sheath that falls clearly more than a
        mixed tank's (ratio from :data:`SHEATH_STRATIFIED_MIN_RATIO`) is taken
        as stratified. Otherwise (no outlet probe, or the probe at the top
        before the outlet decides) a probe falling clearly less than a mixed
        tank's (ratio up to :data:`STRATIFIED_MAX_RATIO`).
        """
        enough_ratios = len(self._stratification) >= MIN_STRATIFICATION_SAMPLES
        if self._outlet_configured:
            margin = self.outlet_stratification_margin()
            if margin is not None:
                return margin >= OUTLET_STRATIFIED_MARGIN, STRATIFICATION_BASIS_OUTLET
            if not params.probe_at_top:
                if not enough_ratios:
                    return False, None
                return (
                    self.stratification_ratio() >= SHEATH_STRATIFIED_MIN_RATIO,
                    STRATIFICATION_BASIS_SHEATH,
                )
        if not enough_ratios:
            return False, None
        return (
            self.stratification_ratio() <= STRATIFIED_MAX_RATIO,
            STRATIFICATION_BASIS_PROBE,
        )

    def outlet_stratification_margin(self) -> float | None:
        """Median outlet margin over the mean (None: too few samples)."""
        if len(self._outlet_margins) < MIN_OUTLET_STRATIFICATION_SAMPLES:
            return None
        return median(self._outlet_margins)

    @property
    def outlet_stratification_samples(self) -> list[float]:
        """Outlet margins over the mean at the end of large draws, oldest first."""
        return list(self._outlet_margins)

    def useful_floor_temperature(self, params: TankParams) -> float:
        """Return the temperature down to which the stored energy is useful.

        In a mixed tank only the heat above the comfort temperature is
        usable. In a stratified tank the water leaves hot while cold water
        fills the bottom: the energy above the mains water is usable, times
        the learned ``k_use`` (the mixing zone is lost).
        """
        if self.is_stratified(params):
            return params.mains_temperature
        return params.comfort_min_temperature

    def top_temperature(self, params: TankParams) -> float | None:
        """Temperature of the water at the top of the tank (what leaves first).

        With the probe at the top, what it reads; in the thermostat's sheath,
        the hot layer (measured at the outlet while it flows, otherwise the
        last charge less the losses and the mixing at rest). Never below the
        mean.
        """
        mean = self._equivalent
        if mean is None:
            return None
        if params.probe_at_top:
            top = self._probe if self._probe is not None else mean
            return max(mean, top, mean + self._stratification_offset)
        return max(mean, self._hot if self._hot is not None else mean)

    def raw_useful_liters(self, params: TankParams) -> float | None:
        """Useful litres now with k_use = 1 (shower litres above comfort).

        Stratified: the layers of the profile above the useful threshold
        (the shower temperature plus ``useful_margin``, :mod:`.profile`).
        Mixed: the energy above the comfort temperature.
        """
        mean = self._equivalent
        if mean is None:
            return None
        span = params.shower_temperature - params.mains_temperature
        if span <= 0:
            return 0.0
        if self.is_stratified(params):
            layers = self.layers(params)
            if layers is not None:
                # Two layers: the hot water above the cold water that came in.
                return layered_useful_liters(
                    params.volume_l,
                    *layers,
                    params.mains_temperature,
                    params.useful_threshold,
                    params.shower_temperature,
                )
            top = self.top_temperature(params)
            assert top is not None
            return profile_useful_liters(
                params.volume_l,
                mean,
                top,
                params.mains_temperature,
                params.useful_threshold,
                params.shower_temperature,
            )
        return max(
            0.0, params.volume_l * (mean - params.comfort_min_temperature) / span
        )

    def profile(self, params: TankParams) -> TankProfile | None:
        """The temperature profile of the tank in layers (None: no mean).

        The profile :meth:`raw_useful_liters` counts the useful litres on:
        stratified, linear from the top temperature down; mixed, uniform at
        the mean.
        """
        mean = self._equivalent
        if mean is None:
            return None
        layers = self.layers(params) if self.is_stratified(params) else None
        if layers is not None:
            return layered_profile(
                params.volume_l, *layers, params.comfort_min_temperature
            )
        return tank_profile(
            params.volume_l,
            mean,
            self.top_temperature(params) if self.is_stratified(params) else None,
            params.mains_temperature,
            params.comfort_min_temperature,
        )

    @property
    def stratification_samples(self) -> list[tuple[float, float]]:
        """Return the (start temperature, ratio) samples, oldest first."""
        return list(self._stratification)

    def heater_power(self, params: TankParams) -> float:
        """Return the learned heater power (W), or the rated one."""
        if self._heater_power_w is None:
            return params.rated_power_w
        return self._heater_power_w

    def cutoff_temperature(self, params: TankParams) -> float:
        """Return the learned thermostat cut-off temperature.

        The median from :data:`MIN_CUTOFF_SAMPLES` samples on; with two
        samples within :data:`CUTOFF_PAIR_SPREAD`, their mean; otherwise the
        configured one. Never above :meth:`temperature_ceiling`.
        """
        samples = self._cutoff_samples
        if len(samples) >= MIN_CUTOFF_SAMPLES:
            value = median(samples)
        elif len(samples) == 2 and abs(samples[0] - samples[1]) < CUTOFF_PAIR_SPREAD:
            value = (samples[0] + samples[1]) / 2
        else:
            value = params.cutoff_temperature
        return min(value, self.temperature_ceiling(params))

    def temperature_ceiling(self, params: TankParams) -> float:
        """Return the highest temperature the tank can reach.

        The highest cut-off observed (the configured one until a cut-off is
        observed), or the highest probe reading with the element still
        drawing power if higher, plus :data:`CUTOFF_CLAMP_MARGIN`.
        """
        samples = self._cutoff_samples
        high = max(samples) if samples else params.cutoff_temperature
        if self._heating_peak is not None:
            high = max(high, self._heating_peak)
        return high + CUTOFF_CLAMP_MARGIN

    def status(self) -> ModelStatus:
        """Return the confidence in the current state."""
        if self._uncertain and self._uncertain_reason == REASON_TANK_RESET:
            return ModelStatus.LEARNING  # a new water heater: learning it
        if self._uncertain:
            return ModelStatus.UNCERTAIN
        if not self.losses_learned:
            return ModelStatus.LEARNING
        return ModelStatus.CALIBRATED

    def status_reason(self) -> str:
        """Return why the status is what it is (``REASON_*``).

        Uncertain until a heating reaches the thermostat cut-off (never
        calibrated, or readings missing for a while); then learning until
        ``MIN_LOSS_WINDOWS`` rest windows have measured the heat losses.
        """
        if self._uncertain:
            return self._uncertain_reason
        if not self.losses_learned:
            return REASON_FEW_LOSS_WINDOWS
        return REASON_CALIBRATED

    def _set_uncertain(self, reason: str, now: datetime) -> None:
        if not self._uncertain or self._uncertain_since is None:
            self._uncertain_since = now
        self._uncertain = True
        self._uncertain_reason = reason

    def update(self, sample: TankSample, params: TankParams) -> TankState:
        """Process one sample and return the new state."""
        self._meter_only_maintenance = False
        sample = self._calibrate_outlet(sample, params)
        # Before the override: an interval of a non valid meter does not
        # remove the outlet probe.
        self._outlet_configured = sample.outlet_configured
        sample = self._meter_override(sample, params)
        self._track_maintenance(sample)
        self._apply_balance(params)
        if sample.power is not None and sample.power > params.power_threshold_w:
            self._mixing_anchor = None  # heating: not the mixing at rest
        try:
            return self._update(sample, params)
        finally:
            self._mark_maintenance_draws()

    # ------------------------------------------------------------------
    # Without the probe: the estimate (0.32)
    # ------------------------------------------------------------------

    def blind_copy(self) -> TankModel | None:
        """A copy to carry the tank on while the probe gives no data.

        The copy is advanced with :meth:`blind_step` and thrown away when
        the probe is back: this model stays frozen meanwhile, and nothing
        the copy does is learned. None: there is no state to carry on.
        """
        if self._equivalent is None or self._last_valid_time is None:
            return None
        other = copy.deepcopy(self)
        # The last reading says nothing about the tank any more: neither the
        # top of the tank nor the floor of the mean follow it.
        other._probe = None
        other._maintenance = True
        other._episode = None
        other._anchor = None
        other._pending_usable = []
        other._loss = _LossWindow()
        return other

    def blind_step(
        self, sample: TankSample, params: TankParams, *, draw_kwh: float = 0.0
    ) -> tuple[TankState, float] | None:
        """Advance a :meth:`blind_copy` one sample without the probe.

        From the last state: the learned heat losses, the energy the
        element really took (the energy meter, or the power) and the litres
        of the hot water meter, at the temperature of the outlet probe when
        there is one. ``draw_kwh`` is the energy drawn when no meter counts
        the litres (the prudent demand of the usage profile). Returns the
        state and the element energy of the step (kWh); None without a
        state to carry on.
        """
        if self._equivalent is None or self._last_valid_time is None:
            return None
        self._maintenance = True
        self._probe = None
        sample = self._calibrate_outlet(sample, params)
        self._outlet_configured = sample.outlet_configured
        if sample.meter_configured:
            self._track_meter(sample, params)
        now = sample.timestamp
        elapsed = now - self._last_valid_time
        if elapsed <= timedelta(0):
            return self._state(now, params, available=True), 0.0
        heat = self._heater_energy(sample, params, elapsed)
        ambient = self._ambient(sample, params)
        heating = sample.power is not None and sample.power > params.power_threshold_w
        self._heater.state = HeaterState.HEATING if heating else HeaterState.IDLE
        equivalent = self._predict(self._equivalent, heat, elapsed, params, ambient)
        if draw_kwh > 0:
            equivalent -= self.capacity_factor(params) * draw_kwh / params.heat_capacity
        self._equivalent = self._clamp_temperature(equivalent, params)
        self._update_hot(elapsed, ambient, params)
        self._settle_layers(sample, params)
        self._last_valid_time = now
        return self._state(now, params, available=True), heat

    def assume_full(self, params: TankParams) -> None:
        """The thermostat cut with the probe down: the tank is full.

        A full tank at the learned cut-off, in one layer: the new starting
        point of the estimate.
        """
        self._equivalent = self._clamp_temperature(
            self.full_temperature(params), params
        )
        self._hot = self._equivalent
        if self._cold_liters is not None:
            self._cold_liters = 0.0
        self._hot_source = None
        self._hot_anchored = None
        self._stratification_offset = 0.0
        self._uniform = True

    def heat_curve(
        self, params: TankParams, *, points: int = 12
    ) -> tuple[tuple[float, float], ...]:
        """Useful litres after so much more element energy: (kWh, litres).

        Up to the mean of a full tank, rising. Nothing changes in the model.
        """
        mean = self._equivalent
        if mean is None:
            return ()
        full = self.full_temperature(params)
        if full <= mean:
            return ()
        capacity = params.heat_capacity / self.capacity_factor(params)
        curve: list[tuple[float, float]] = []
        best = self.liters_now(params) or 0.0
        saved = (self._equivalent, self._hot)
        try:
            for index in range(1, points + 1):
                target = mean + (full - mean) * index / points
                self._equivalent = target
                if self._hot is not None and self._hot < target:
                    self._hot = target
                best = max(best, self.liters_now(params) or 0.0)
                curve.append((capacity * (target - mean), best))
        finally:
            self._equivalent, self._hot = saved
        return tuple(curve)

    def blind_overlay(self) -> dict[str, Any]:
        """The energy state of a :meth:`blind_copy`, to save and to adopt."""
        return {
            "equivalent": self._equivalent,
            "hot": self._hot,
            "cold_liters": self._cold_liters,
            "uniform": self._uniform,
            "stratification_offset": self._stratification_offset,
            "last_valid_time": _iso(self._last_valid_time),
            "last_energy": self._last_energy,
            "last_power": self._last_power,
            "meter_volume": self._meter_volume,
            "meter_time": _iso(self._meter_time),
        }

    def apply_blind_overlay(self, data: dict[str, Any], *, meter: bool = True) -> None:
        """Set the energy state saved with :meth:`blind_overlay`.

        ``meter``: also where the hot water meter was read last (a copy
        restored after a restart); not for the model that adopts the
        estimate, which read the meter itself.
        """
        equivalent = _optional(data.get("equivalent"))
        moment = _from_iso(data.get("last_valid_time"))
        if equivalent is None or moment is None:
            raise ValueError("estimate without a state")
        self._equivalent = equivalent
        self._hot = _optional(data.get("hot"))
        self._cold_liters = _optional(data.get("cold_liters"))
        self._uniform = bool(data.get("uniform", True))
        self._stratification_offset = float(data.get("stratification_offset") or 0.0)
        self._hot_source = None
        self._hot_anchored = None
        self._last_valid_time = moment
        self._last_energy = _optional(data.get("last_energy"))
        self._last_power = _optional(data.get("last_power"))
        if meter:
            self._meter_volume = _optional(data.get("meter_volume"))
            self._meter_time = _from_iso(data.get("meter_time"))

    def adopt_estimate(self, data: dict[str, Any]) -> None:
        """Take the estimate as the state the returning probe corrects.

        The energy the element took without the probe is in the estimate
        and nowhere else. The next sample goes through the recovery after a
        gap: the filter starts again and the probe corrects the estimate as
        it corrects the model after any gap, without learning from it.
        """
        self.apply_blind_overlay(data, meter=False)
        self._resume_gap = True

    def _calibrate_outlet(self, sample: TankSample, params: TankParams) -> TankSample:
        """Learn the outlet probe's gain; correct its readings once known.

        Until it is calibrated the model works as without an outlet probe
        (draws at the model's temperature, the stratification from the
        sheath, the default k_use, shortages from the probe): its raw
        readings only teach the calibration.
        """
        self._outlet_present = sample.outlet_configured
        if not sample.outlet_configured:
            return sample
        calibration = self.outlet_calibration
        ambient = self._ambient(sample, params)
        if self.meter_ignored_at(sample.timestamp):
            calibration.abandon()  # the litres of the draw are not known
        calibration.observe(
            sample.timestamp,
            readings=sample.outlet_readings,
            meter_readings=sample.meter_readings,
            volume=sample.hot_water_volume,
            heating=sample.power is not None
            and sample.power > params.power_threshold_w,
            ambient=ambient,
            ua_w_per_k=self._ua,
            heat_capacity_kwh_per_k=params.heat_capacity,
        )
        if not calibration.usable_at(sample.timestamp):
            return replace(sample, outlet_configured=False, outlet_readings=())
        return replace(
            sample,
            outlet_readings=tuple(
                (moment, calibration.correct(value, ambient))
                for moment, value in sample.outlet_readings
            ),
        )

    # ------------------------------------------------------------------
    # Hot water meter not valid
    # ------------------------------------------------------------------

    @property
    def meter_invalid(self) -> list[tuple[datetime, datetime]]:
        """Intervals where the hot water meter was not valid, oldest first."""
        return list(self._meter_invalid)

    def meter_invalid_at(self, moment: datetime) -> bool:
        """Return True if the meter is not valid at ``moment`` (by hand)."""
        return any(start <= moment <= end for start, end in self._meter_invalid)

    def meter_ignored_at(self, moment: datetime) -> bool:
        """Return True if the draws are estimated from the probe at ``moment``."""
        return self.meter_check.suspect or self.meter_invalid_at(moment)

    def _add_meter_invalid(self, start: datetime, end: datetime) -> None:
        intervals = sorted([*self._meter_invalid, (start, end)])
        merged: list[tuple[datetime, datetime]] = []
        for first, last in intervals:
            if merged and first <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], last))
            else:
                merged.append((first, last))
        self._meter_invalid = merged[-MAX_METER_INVALID:]

    def invalidate_meter(self, start: datetime, end: datetime) -> dict[str, Any]:
        """The hot water meter was not valid from ``start`` to ``end``.

        The draws that overlap it are no longer shortages nor part of the
        usage profile, and what was learned in it from the litres is taken
        back: stratification and k_use samples, and the heat losses if a
        rest window was accepted in it (they are learned again). Samples
        saved before their times were kept (0.14.1) are taken back too when
        they may fall in it: always, unless the water heater was replaced
        after it. From now on (and in a history import) the samples in the
        interval estimate the draws from the probe and teach nothing, as in
        a maintenance window. Returns what was taken back.
        """
        if end < start:
            start, end = end, start
        self._add_meter_invalid(start, end)
        draws = 0
        for index, event in enumerate(self._consumptions):
            if event.start <= end and start <= event.end and not event.meter_invalid:
                self._consumptions[index] = replace(
                    event, meter_invalid=True, shortage=False
                )
                draws += 1
        untimed_inside = self._tank_since is None or self._tank_since <= end

        def inside(moment: datetime | None) -> bool:
            if moment is None:
                return untimed_inside
            return start <= moment <= end

        removed: dict[str, int] = {}
        for name, samples_attr, times_attr in (
            ("stratification", "_stratification", "_stratification_times"),
            ("usable", "_usable_samples", "_usable_times"),
            ("outlet_usable", "_outlet_usable_samples", "_outlet_usable_times"),
            ("outlet_stratification", "_outlet_margins", "_outlet_margin_times"),
        ):
            samples = getattr(self, samples_attr)
            times = _aligned(samples, getattr(self, times_attr))
            keep = [index for index, moment in enumerate(times) if not inside(moment)]
            removed[name] = len(samples) - len(keep)
            setattr(self, samples_attr, [samples[index] for index in keep])
            setattr(self, times_attr, [times[index] for index in keep])
        if not self._stratification:
            self._stratification_offset = 0.0
        kept = [
            item
            for item in self._balance_samples
            if not (
                datetime.fromisoformat(item["start"]) <= end
                and start <= datetime.fromisoformat(item["end"])
            )
        ]
        removed["balance"] = len(self._balance_samples) - len(kept)
        self._balance_samples = kept
        self._balance_invalidate("meter_invalid")
        untimed_losses = self._loss_windows > len(self._loss_times)
        losses = any(inside(moment) for moment in self._loss_times) or (
            untimed_losses and untimed_inside
        )
        if losses:
            self.reset_losses()
        self.meter_check.clear()
        return {"draws": draws, **removed, "losses_reset": losses}

    def _meter_override(self, sample: TankSample, params: TankParams) -> TankSample:
        """Without a valid meter now, estimate the draws from the probe.

        In an interval invalidated by hand the sample is also a maintenance
        sample: nothing is learned and its draws are not usage. While the
        automatic check takes the meter as failing, the probe estimates the
        draws as without a meter. The meter's reading is kept as the baseline,
        so the litres of the interval are never counted at once afterwards.
        """
        if not sample.meter_configured:
            return sample
        invalid = self.meter_invalid_at(sample.timestamp)
        if not invalid:
            self.meter_check.observe(sample, params, self._last_calibration)
        if not invalid and not self.meter_check.suspect:
            return sample
        if self._meter_draw is not None:
            self._close_meter_draw(sample.timestamp, params)
        if sample.hot_water_volume is not None:
            self._meter_volume = sample.hot_water_volume
            self._meter_time = sample.timestamp
        self._strat_probe = None
        self._meter_only_maintenance = invalid and not sample.maintenance
        return replace(
            sample,
            meter_configured=False,
            outlet_configured=False,
            maintenance=sample.maintenance or invalid,
        )

    def _track_maintenance(self, sample: TankSample) -> None:
        """Extend the current maintenance span, or open one.

        Nothing is learned from the sample either way. A window of the tank
        probe alone opens no span: the meter and the outlet probe (valid and
        calibrated: checked after the overrides) measure the draws as ever.
        """
        self._maintenance = sample.maintenance
        if not sample.maintenance:
            return
        if (
            sample.maintenance_probe_only
            and sample.meter_configured
            and sample.outlet_configured
            and sample.hot_water_volume is not None
        ):
            return
        now = sample.timestamp
        spans = self._maintenance_spans
        if spans and now - spans[-1][1] <= MAINTENANCE_SPAN_JOIN:
            spans[-1] = (spans[-1][0], now)
        else:
            # It started at the previous sample at the latest.
            start = min(now, self._last_valid_time or now)
            spans.append((start, now))

    def _in_maintenance_span(self, event: ConsumptionEvent) -> bool:
        """Whether a draw overlaps a maintenance window seen lately."""
        return any(
            event.start <= end and start <= event.end
            for start, end in self._maintenance_spans
        )

    def _mark_maintenance_draws(self) -> None:
        """Flag the draws that overlap a maintenance window."""
        if not self._maintenance_spans:
            return
        oldest = self._maintenance_spans[0][0]
        for index, event in enumerate(self._consumptions):
            if event.maintenance or event.end < oldest:
                continue
            if self._in_maintenance_span(event):
                self._consumptions[index] = replace(
                    event,
                    maintenance=True,
                    shortage=False,
                    shortage_ignored=event.shortage or event.shortage_ignored,
                )

    def _update(self, sample: TankSample, params: TankParams) -> TankState:
        if sample.meter_configured:
            # Litres are counted even while the probe or the power is missing.
            self._track_meter(sample, params)
        if not sample.valid:
            # Safe mode: freeze everything, invent nothing.
            return self._state(sample.timestamp, params, available=False)
        assert sample.temperature is not None

        now = sample.timestamp
        if self._quiet_since is None:
            self._quiet_since = now

        if self._equivalent is None or self._last_valid_time is None:
            self._initialise(sample, params)
            return self._state(now, params, available=True)

        elapsed = now - self._last_valid_time
        if elapsed <= timedelta(0):
            return self._state(now, params, available=True)
        if elapsed > FILTER_RESET_GAP or self._resume_gap:
            self._resume_gap = False
            self._balance_invalidate("gap")
            self._recover_from_gap(sample, params, elapsed)
        else:
            self._step(sample, params, elapsed)
            self._balance_tick(sample, params)
        self._last_probe_time = now
        self._settle_layers(sample, params)
        if sample.meter_configured and not self._maintenance:
            self._learn_stratification(now, self._ambient(sample, params), params)
        return self._state(now, params, available=True)

    def reset_losses(self) -> None:
        """Forget the learned loss coefficient."""
        self._ua = DEFAULT_UA
        self._ua_covariance = RLS_INITIAL_COVARIANCE
        self._loss_windows = 0
        self._loss_times = []
        self._loss_rejections = {}
        self._last_loss_rejection = None
        self._loss = _LossWindow()
        self._balance_samples = []
        self._balance_rejections = {}
        self._last_balance_rejection = None
        self._balance = None

    def reset_learning(self) -> None:
        """Forget every learned parameter (losses, k_cap, power, cut-offs, draws)."""
        self.reset_losses()
        self._capacity_samples.clear()
        self._usable_samples.clear()
        self._heater_power_w = None
        self._heater_power_samples = 0
        self._cutoffs.clear()
        self._heating_peak = None
        self._heating_peak_time = None
        self._consumptions.clear()
        self._stratification.clear()
        self._outlet_margins.clear()
        self._outlet_margin_times.clear()
        self._stratification_offset = 0.0
        self._episode = None

    @property
    def tank_since(self) -> datetime | None:
        """When the water heater was replaced (None: never)."""
        return self._tank_since

    def reset_tank(self, now: datetime) -> None:
        """A new water heater: forget everything that depends on the tank.

        Heater power, heat losses, capacity and usable factors (old and
        outlet ones), cut-offs (also the discarded ones), stratification and
        the hot layer. The stored energy is taken again from the probe at the
        next sample, and the model stays learning until a heating reaches the
        new thermostat cut-off. The draws are kept: they are the household's
        usage (the demand profile learns from them), not the tank's.
        """
        self.reset_losses()
        self._capacity_samples.clear()
        self._usable_samples.clear()
        self._outlet_usable_samples.clear()
        self._outlet_usable_tops.clear()
        self._accuracy.clear()
        self._pending_usable = []
        self._heater_power_w = None
        self._heater_power_samples = 0
        self._cutoffs.clear()
        self._discarded_cutoffs.clear()
        self._heating_peak = None
        self._heating_peak_time = None
        self._stratification.clear()
        self._outlet_margins.clear()
        self._outlet_margin_times.clear()
        self._stratification_offset = 0.0
        self._hot = None
        self._cold_liters = None
        self._hot_source = None
        self._hot_anchored = None
        self._uniform = True
        self._equivalent = None
        self._calibration_count = 0
        self._last_calibration = None
        self._reconciliations.clear()
        self._meter_draw = None
        self._strat_probe = None
        self._outlet_measured = None
        self._tank_since = now
        self._reset_runtime(now)

    def learned_samples(self) -> int:
        """Return how much the model has learned (0: nothing at all)."""
        return (
            self._loss_windows
            + len(self._capacity_samples)
            + len(self._usable_samples)
            + len(self._outlet_usable_samples)
            + self._heater_power_samples
            + len(self._cutoff_samples)
            + len(self._consumptions)
            + len(self._stratification)
            + len(self._outlet_margins)
        )

    def merge_learning(self, other: TankModel) -> None:
        """Keep, parameter by parameter, what is better learned in ``other``.

        Used after a history import (``self`` is the imported model, ``other``
        the model that was running): every learned parameter with more
        evidence in the running model is taken from it, so an import never
        loses learning. But when both learned a parameter and the running
        value is not coherent with the history (beyond a tolerance), the
        history wins whatever the evidence: e.g. a heat loss coefficient
        inflated by slow draws. Draws are joined (the imported ones win where
        both overlap).
        """

        def keep_running(
            own_evidence: int,
            running_evidence: int,
            own: float,
            running: float,
            tolerance: float,
        ) -> bool:
            if running_evidence <= own_evidence:
                return False
            return own_evidence == 0 or abs(running - own) <= tolerance

        # Balance samples: both sides (the same interval once, the import's).
        imported_balance = {item["start"] for item in self._balance_samples}
        running_balance = {item["start"] for item in other._balance_samples}
        union = {item["start"]: dict(item) for item in other._balance_samples}
        union |= {item["start"]: dict(item) for item in self._balance_samples}
        balance = sorted(union.values(), key=lambda item: item["end"])
        if keep_running(
            self._loss_windows,
            other._loss_windows,
            self._ua,
            other._ua,
            MERGE_TOLERANCE["ua"] * self._ua,
        ):
            # The running UA is kept: the balances it never saw join it (with
            # the probe in the sheath their median decides at the next sample).
            missing = [
                item
                for item in balance
                if item["start"] in imported_balance - running_balance
            ]
            self._ua = other._ua
            self._ua_covariance = other._ua_covariance
            self._loss_windows = other._loss_windows
            self._loss_times = list(other._loss_times)
            for item in missing:
                hours = item["hours"]
                if hours > 0 and item["kelvin_hours"] > 0:
                    self._rls_update(
                        item["losses_kwh"] * 1000 / hours, item["kelvin_hours"] / hours
                    )
        self._balance_samples = balance[-MAX_BALANCE_SAMPLES:]
        if keep_running(
            len(self._capacity_samples),
            len(other._capacity_samples),
            median(self._capacity_samples or [0.0]),
            median(other._capacity_samples or [0.0]),
            math.inf,
        ):
            self._capacity_samples = list(other._capacity_samples)
        if keep_running(
            len(self._usable_samples),
            len(other._usable_samples),
            median(self._usable_samples or [0.0]),
            median(other._usable_samples or [0.0]),
            math.inf,
        ):
            self._usable_samples = list(other._usable_samples)
            self._usable_times = _aligned(other._usable_samples, other._usable_times)
        if len(other._outlet_usable_samples) > len(self._outlet_usable_samples):
            self._outlet_usable_samples = list(other._outlet_usable_samples)
            self._outlet_usable_times = _aligned(
                other._outlet_usable_samples, other._outlet_usable_times
            )
            self._outlet_usable_tops = _aligned(
                other._outlet_usable_samples, other._outlet_usable_tops
            )
        if len(other._purge_samples) > len(self._purge_samples):
            self._purge_samples = list(other._purge_samples)
        # What the running model measured draw by draw is kept as it is.
        if len(other._accuracy) > len(self._accuracy):
            self._accuracy = deque(other._accuracy, maxlen=MAX_ACCURACY_SAMPLES)
        if len(other._discarded_shortages) > len(self._discarded_shortages):
            self._discarded_shortages = deque(
                other._discarded_shortages, maxlen=MAX_DISCARDED_SHORTAGES
            )
        if self.last_draw_reconciliation is None:
            self.last_draw_reconciliation = other.last_draw_reconciliation
        if len(other._usable_bounds) > len(self._usable_bounds):
            self._usable_bounds = list(other._usable_bounds)
        if len(other._mixing_samples) > len(self._mixing_samples):
            self._mixing_samples = list(other._mixing_samples)
        # The margin after shortages: the larger of the two (an import sees
        # the shortages of its days; the running model the latest ones).
        if other._margin_level > self._margin_level:
            self._margin_level = other._margin_level
            self._clean_uses = other._clean_uses
        if other._last_margin_raise is not None and (
            self._last_margin_raise is None
            or other._last_margin_raise > self._last_margin_raise
        ):
            self._last_margin_raise = other._last_margin_raise
        if self._tank_since is None:
            self._tank_since = other._tank_since
        # Intervals of a non valid meter: the union of both.
        for interval in other._meter_invalid:
            self._add_meter_invalid(*interval)
        if keep_running(
            self._heater_power_samples,
            other._heater_power_samples,
            self._heater_power_w or 0.0,
            other._heater_power_w or 0.0,
            MERGE_TOLERANCE["power"] * (self._heater_power_w or 0.0),
        ):
            self._heater_power_w = other._heater_power_w
            self._heater_power_samples = other._heater_power_samples
        # The highest probe while heating: the highest of both.
        if other._heating_peak is not None and (
            self._heating_peak is None or other._heating_peak > self._heating_peak
        ):
            self._heating_peak = other._heating_peak
            self._heating_peak_time = other._heating_peak_time
        # Cut-offs: the union of both (an import of the last days may lack
        # older samples the running model has), without the discarded ones.
        discarded = _union_cutoffs(self._discarded_cutoffs, other._discarded_cutoffs)
        self._discarded_cutoffs = discarded[-MAX_CUTOFF_SAMPLES:]
        self._cutoffs = [
            sample
            # The imported samples first: they carry their time.
            for sample in _union_cutoffs(self._cutoffs, other._cutoffs)
            if not any(_same_cutoff(sample, gone) for gone in discarded)
        ][-MAX_CUTOFF_SAMPLES:]
        if len(other._stratification) > len(self._stratification):
            self._stratification = list(other._stratification)
            self._stratification_times = _aligned(
                other._stratification, other._stratification_times
            )
        if len(other._outlet_margins) > len(self._outlet_margins):
            self._outlet_margins = list(other._outlet_margins)
            self._outlet_margin_times = _aligned(
                other._outlet_margins, other._outlet_margin_times
            )
        self._outlet_configured = self._outlet_configured or other._outlet_configured
        self.outlet_calibration.merge(other.outlet_calibration)
        # Draws of the running model that the import did not see (or that
        # are older than the imported period) are kept; overlapping ones are
        # the same draw, recomputed by the import with the current models.
        imported = list(self._consumptions)
        kept = [
            event
            for event in other._consumptions
            if not any(
                event.start < item.end and item.start < event.end for item in imported
            )
        ]
        result = sorted([*imported, *kept], key=lambda event: event.start)
        self._consumptions = deque(result, maxlen=MAX_CONSUMPTIONS)

    def as_dict(self) -> dict[str, Any]:
        """Return the persistent part of the model."""
        return {
            "format": STORAGE_FORMAT,
            "equivalent_temperature": self._equivalent,
            "ua": self._ua,
            "ua_covariance": self._ua_covariance,
            "loss_windows": self._loss_windows,
            "capacity_samples": list(self._capacity_samples),
            "usable_samples": list(self._usable_samples),
            "heater_power_w": self._heater_power_w,
            "heater_power_samples": self._heater_power_samples,
            "cutoff_samples": list(self._cutoff_samples),
            "cutoff_times": [_iso(moment) for moment, _ in self._cutoffs],
            "discarded_cutoffs": [
                [_iso(moment), value] for moment, value in self._discarded_cutoffs
            ],
            "heating_peak": self._heating_peak,
            "heating_peak_time": _iso(self._heating_peak_time),
            "uncertain": self._uncertain,
            "uncertain_reason": self._uncertain_reason,
            "uncertain_since": _iso(self._uncertain_since),
            "calibration_count": self._calibration_count,
            "last_calibration": _iso(self._last_calibration),
            "last_valid_time": _iso(self._last_valid_time),
            "last_energy": self._last_energy,
            "consumptions": [event.as_dict() for event in self._consumptions],
            "meter_volume": self._meter_volume,
            "meter_time": _iso(self._meter_time),
            "stratification": [list(item) for item in self._stratification],
            "stratification_offset": self._stratification_offset,
            "hot_temperature": self._hot,
            "tank_since": _iso(self._tank_since),
            "outlet_usable_samples": list(self._outlet_usable_samples),
            "outlet_usable_format": OUTLET_USABLE_FORMAT,
            "outlet_usable_basis": OUTLET_USABLE_BASIS,
            "usable_bounds": list(self._usable_bounds),
            "margin": {
                "level": self._margin_level,
                "clean_uses": self._clean_uses,
                "last_raise": _iso(self._last_margin_raise),
            },
            "mixing": {
                "samples": [round(value, 3) for value in self._mixing_samples],
                "last_rejection": self.last_mixing_rejection,
            },
            "outlet_stratification": list(self._outlet_margins),
            "outlet_stratification_times": [
                _iso(moment)
                for moment in _aligned(self._outlet_margins, self._outlet_margin_times)
            ],
            "stratification_times": [
                _iso(moment)
                for moment in _aligned(self._stratification, self._stratification_times)
            ],
            "usable_times": [
                _iso(moment)
                for moment in _aligned(self._usable_samples, self._usable_times)
            ],
            "outlet_usable_times": [
                _iso(moment)
                for moment in _aligned(
                    self._outlet_usable_samples, self._outlet_usable_times
                )
            ],
            "loss_times": [_iso(moment) for moment in self._loss_times],
            "loss_rejections": dict(self._loss_rejections),
            "last_loss_rejection": self._last_loss_rejection,
            "balance_samples": [dict(item) for item in self._balance_samples],
            "balance_rejections": dict(self._balance_rejections),
            "last_balance_rejection": self._last_balance_rejection,
            "meter_invalid": [
                [_iso(start), _iso(end)] for start, end in self._meter_invalid
            ],
            "meter_check": self.meter_check.as_dict(),
            "outlet_calibration": self.outlet_calibration.as_dict(),
            # 0.23: new keys only (an older version ignores them).
            "outlet_usable_tops": _aligned(
                self._outlet_usable_samples, self._outlet_usable_tops
            ),
            "purge_samples": [round(value, 2) for value in self._purge_samples],
            "discarded_shortages": [dict(item) for item in self._discarded_shortages],
            "accuracy": [dict(item) for item in self._accuracy],
            "last_draw_reconciliation": self.last_draw_reconciliation,
            # 0.25: new keys only (an older version ignores them).
            "accuracy_basis": ACCURACY_BASIS,
            "cold_liters": self._cold_liters,
            "hot_source": self._hot_source,
            "hot_anchored": _iso(self._hot_anchored),
            # 0.27: new key only (an older version ignores it).
            "uniform": self._uniform,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], *, volume_l: float = 100.0) -> TankModel:
        """Restore a model saved with :meth:`as_dict`.

        Data saved by version 0.2 (format 1, losses as a 1/h coefficient) is
        converted; ``volume_l`` is needed for that conversion only.
        Raises ValueError if the data is not usable.
        """
        try:
            fmt = data.get("format")
            if fmt not in (1, STORAGE_FORMAT):
                raise ValueError(f"unsupported format {fmt!r}")
            model = cls()
            equivalent = data["equivalent_temperature"]
            model._equivalent = None if equivalent is None else float(equivalent)
            if fmt == 1:
                ua = (
                    float(data["loss_coefficient"])
                    * volume_l
                    * WATER_HEAT_CAPACITY_KWH_PER_L_K
                    * 1000
                )
            else:
                ua = float(data["ua"])
                model._ua_covariance = float(data["ua_covariance"])
                model._capacity_samples = [
                    float(value) for value in data["capacity_samples"]
                ][-MAX_CAPACITY_SAMPLES:]
                model._usable_samples = [
                    float(value) for value in data.get("usable_samples", [])
                ][-MAX_USABLE_SAMPLES:]
                power = data["heater_power_w"]
                model._heater_power_w = None if power is None else float(power)
                model._heater_power_samples = int(data["heater_power_samples"])
            model._ua = _clamp(ua, MIN_UA, MAX_UA)
            model._loss_windows = int(data["loss_windows"])
            values = [float(value) for value in data["cutoff_samples"]]
            times = data.get("cutoff_times") or []
            if len(times) != len(values):
                times = [None] * len(values)  # saved before 0.12.3
            model._cutoffs = [
                (_from_iso(moment), value)
                for moment, value in zip(times, values, strict=True)
            ][-MAX_CUTOFF_SAMPLES:]
            model._discarded_cutoffs = [
                (_from_iso(moment), float(value))
                for moment, value in data.get("discarded_cutoffs", [])
            ]
            peak = data.get("heating_peak")
            model._heating_peak = None if peak is None else float(peak)
            model._heating_peak_time = _from_iso(data.get("heating_peak_time"))
            model._uncertain = bool(data["uncertain"])
            model._calibration_count = int(data["calibration_count"])
            model._uncertain_reason = str(
                data.get("uncertain_reason")
                or (
                    REASON_NEVER_CALIBRATED
                    if model._calibration_count == 0
                    else REASON_DATA_GAP
                )
            )
            model._uncertain_since = _from_iso(data.get("uncertain_since"))
            model._last_calibration = _from_iso(data["last_calibration"])
            model._last_valid_time = _from_iso(data["last_valid_time"])
            last_energy = data["last_energy"]
            model._last_energy = None if last_energy is None else float(last_energy)
            for event in data["consumptions"]:
                model._consumptions.append(ConsumptionEvent.from_dict(event))
            volume = data.get("meter_volume")
            model._meter_volume = None if volume is None else float(volume)
            model._meter_time = _from_iso(data.get("meter_time"))
            model._stratification = [
                (float(start), float(ratio))
                for start, ratio in data.get("stratification", [])
            ][-MAX_STRATIFICATION_SAMPLES:]
            model._stratification_offset = float(data.get("stratification_offset", 0.0))
            hot = data.get("hot_temperature")
            model._hot = None if hot is None else float(hot)
            model._tank_since = _from_iso(data.get("tank_since"))
            model._outlet_usable_samples = [
                float(value) for value in data.get("outlet_usable_samples", [])
            ][-MAX_USABLE_SAMPLES:]
            outlet_usable_current = (
                data.get("outlet_usable_format") == OUTLET_USABLE_FORMAT
            )
            usable_basis_current = (
                data.get("outlet_usable_basis") == OUTLET_USABLE_BASIS
            )
            if not outlet_usable_current or not usable_basis_current:
                # Learned with the old criteria (small draws, the pipe's
                # water; or until the shower temperature over the energy
                # above the mains water, before 0.16.4): forgotten, the
                # history import learns them again.
                model.discarded_outlet_usable = len(model._outlet_usable_samples)
                model._outlet_usable_samples = []
            model._usable_bounds = [
                float(value) for value in data.get("usable_bounds", [])
            ][-MAX_USABLE_BOUNDS:]
            margin = data.get("margin") or {}
            model._margin_level = int(
                _clamp(margin.get("level", 0), 0, MAX_SHORTAGE_MARGIN_LEVEL)
            )
            model._clean_uses = int(margin.get("clean_uses", 0))
            model._last_margin_raise = _from_iso(margin.get("last_raise"))
            mixing = data.get("mixing") or {}
            model._mixing_samples = [
                _clamp(float(value), *MIXING_TAU_RANGE)
                for value in mixing.get("samples", [])
            ][-MAX_MIXING_SAMPLES:]
            last = mixing.get("last_rejection")
            model.last_mixing_rejection = dict(last) if isinstance(last, dict) else None
            model._outlet_margins = [
                float(value) for value in data.get("outlet_stratification", [])
            ][-MAX_OUTLET_STRATIFICATION_SAMPLES:]
            model._outlet_margin_times = [
                _from_iso(value)
                for value in data.get("outlet_stratification_times", [])
            ]
            if not outlet_usable_current:
                # Margins of raw readings (10 °C low on 1/12): forgotten too.
                model._outlet_margins = []
                model._outlet_margin_times = []
            model.outlet_calibration = OutletCalibration.from_dict(
                data.get("outlet_calibration") or {}
            )
            model._stratification_times = [
                _from_iso(value) for value in data.get("stratification_times", [])
            ]
            model._usable_times = [
                _from_iso(value) for value in data.get("usable_times", [])
            ]
            model._outlet_usable_times = (
                [_from_iso(value) for value in data.get("outlet_usable_times", [])]
                if outlet_usable_current and usable_basis_current
                else []
            )
            model._loss_rejections = {
                str(reason): int(count)
                for reason, count in (data.get("loss_rejections") or {}).items()
                if reason in LOSS_REJECTION_REASONS
            }
            last = data.get("last_loss_rejection")
            model._last_loss_rejection = dict(last) if isinstance(last, dict) else None
            model._balance_samples = [
                dict(item)
                for item in data.get("balance_samples") or []
                if isinstance(item, dict) and item.get("ua_w_per_k") is not None
            ][-MAX_BALANCE_SAMPLES:]
            model._balance_rejections = {
                str(reason): int(count)
                for reason, count in (data.get("balance_rejections") or {}).items()
                if reason in BALANCE_REJECTION_REASONS
            }
            last = data.get("last_balance_rejection")
            model._last_balance_rejection = (
                dict(last) if isinstance(last, dict) else None
            )
            model._loss_times = [
                moment
                for value in data.get("loss_times", [])
                if (moment := _from_iso(value)) is not None
            ][-MAX_LOSS_TIMES:]
            model._meter_invalid = [
                (start, end)
                for first, last in data.get("meter_invalid", [])
                if (start := _from_iso(first)) is not None
                and (end := _from_iso(last)) is not None
            ][-MAX_METER_INVALID:]
            model.meter_check = MeterCheck.from_dict(data.get("meter_check") or {})
            model._outlet_usable_tops = (
                [
                    None if value is None else float(value)
                    for value in data.get("outlet_usable_tops", [])
                ]
                if outlet_usable_current and usable_basis_current
                else []
            )
            model._purge_samples = [
                float(value) for value in data.get("purge_samples", [])
            ][-MAX_PURGE_SAMPLES:]
            for item in data.get("discarded_shortages") or []:
                if isinstance(item, dict):
                    model._discarded_shortages.append(dict(item))
            stored = [
                dict(item)
                for item in data.get("accuracy") or []
                if isinstance(item, dict) and "error_l" in item
            ]
            if int(data.get("accuracy_basis", 1)) >= ACCURACY_BASIS:
                model._accuracy.extend(stored)
            else:
                # Taken with a remainder no probe confirmed: not comparable.
                model.accuracy_discarded = len(stored)
            cold = data.get("cold_liters")
            model._cold_liters = None if cold is None else max(0.0, float(cold))
            source = data.get("hot_source")
            model._hot_source = (
                source if source in (SOURCE_OUTLET, SOURCE_SHEATH) else None
            )
            model._hot_anchored = _from_iso(data.get("hot_anchored"))
            uniform = data.get("uniform")
            if isinstance(uniform, bool):
                model._uniform = uniform
            else:
                # Saved before 0.27: uniform unless a draw has left cold
                # water below the hot layer.
                model._uniform = (model._cold_liters or 0.0) < (
                    SHEATH_UNIFORM_MAX_DRAW_L
                )
            last = data.get("last_draw_reconciliation")
            model.last_draw_reconciliation = (
                dict(last) if isinstance(last, dict) else None
            )
        except (KeyError, TypeError, ValueError) as err:
            raise ValueError(f"invalid tank model data: {err}") from err
        return model

    # ------------------------------------------------------------------
    # Update steps
    # ------------------------------------------------------------------

    def _initialise(self, sample: TankSample, params: TankParams) -> None:
        assert sample.temperature is not None
        self._filter.reset()
        self._probe = self._filter.update(sample.timestamp, sample.temperature)
        self._equivalent = self._clamp_temperature(self._probe, params)
        if self._calibration_count > 0:
            reason = REASON_DATA_GAP
        elif self._tank_since is not None:
            reason = REASON_TANK_RESET
        else:
            reason = REASON_NEVER_CALIBRATED
        self._set_uncertain(reason, sample.timestamp)
        self._last_valid_time = sample.timestamp
        self._last_probe_time = sample.timestamp
        self._last_energy = sample.energy
        self._last_power = sample.power

    def _recover_from_gap(
        self, sample: TankSample, params: TankParams, elapsed: timedelta
    ) -> None:
        """Resume after a restart or a period without valid readings."""
        assert sample.temperature is not None
        assert self._equivalent is not None
        now = sample.timestamp
        # Without a meter, heating during the gap cannot be known.
        heat = self._heater_energy(sample, params, elapsed, integrate_power=False)
        ambient = self._ambient(sample, params)
        predicted = self._predict(self._equivalent, heat, elapsed, params, ambient)

        before = self._probe
        gap_start = self._last_valid_time
        self._filter.reset()
        self._probe = self._filter.update(now, sample.temperature)
        hours = elapsed.total_seconds() / 3600
        tolerance = (
            -IDLE_DRAW_THRESHOLD
            + GAP_DRAW_DRIFT_PER_HOUR * hours
            + GAP_DRAW_HEAT_SHARE * heat / params.heat_capacity
        )
        if sample.meter_configured:
            # The litres drawn during the gap were counted (the model already
            # lost their energy): the probe only corrects what they do not
            # explain, e.g. heat added without an energy meter.
            self._stratification_offset = max(
                0.0,
                self._stratification_offset
                - self.capacity_factor(params) * heat / params.heat_capacity,
            )
            target = self._probe - self._stratification_offset
            # A probe in the thermostat's sheath says where the cold front
            # is, not how much energy is left: the metered balance stands.
            if params.probe_at_top and abs(predicted - target) > tolerance:
                predicted = target
        elif abs(predicted - self._probe) > -IDLE_DRAW_THRESHOLD:
            # Water was drawn (or heat added without a meter) during the gap:
            # follow the probe.
            drop = predicted - self._probe
            if drop > tolerance and gap_start is not None and elapsed <= MAX_GAP_DRAW:
                self._record_gap_draw(
                    gap_start, now, drop, before, predicted, heat, params
                )
            predicted = self._probe
        self._equivalent = self._clamp_temperature(predicted, params)
        self._apply_probe_floor(params)
        self._update_hot(elapsed, ambient, params)

        if elapsed > LONG_GAP and not self._maintenance:
            self._set_uncertain(REASON_DATA_GAP, now)
        self._reset_runtime(now)
        self._last_valid_time = now

    def _record_gap_draw(
        self,
        start: datetime,
        end: datetime,
        drop: float,
        before: float | None,
        predicted: float,
        heat: float,
        params: TankParams,
    ) -> None:
        """Record the draw that explains a probe drop across a gap.

        The drop is below what the losses (and the metered heat) explain;
        unknown heat could only hide part of the draw, so this is a lower
        bound. The energy is spread over the gap for the demand profile.
        """
        assert self._probe is not None
        self._consumptions.append(
            ConsumptionEvent(
                start=start,
                end=end,
                energy_kwh=drop * params.heat_capacity / self.capacity_factor(params),
                start_temperature=before if before is not None else predicted,
                min_temperature=self._probe,
                # Meter noise (a few mWh) is not a heating.
                while_heating=heat > GAP_HEATING_MIN_KWH,
                shortage=self._is_shortage(self._probe, params),
                estimated=True,
            )
        )

    def _step(self, sample: TankSample, params: TankParams, elapsed: timedelta) -> None:
        assert sample.temperature is not None
        assert sample.power is not None
        assert self._equivalent is not None
        now = sample.timestamp
        capacity = params.heat_capacity
        k_cap = self.capacity_factor(params)
        ambient = self._ambient(sample, params)

        heat = self._heater_energy(sample, params, elapsed)
        if heat > METER_IDLE_KWH:
            self._last_meter_activity = now
        if not self._maintenance:
            self._learn_heater_power(sample)

        previous_probe = self._probe
        self._probe = self._filter.update(now, sample.temperature)
        if previous_probe is None:  # first sample after a restore
            previous_probe = self._probe
        cooled = self._predict(self._equivalent, 0.0, elapsed, params, ambient)
        predicted = self._clamp_temperature(cooled + k_cap * heat / capacity, params)

        full = self._update_heater(sample, heat, params)
        self._track_heating_peak(sample, params)
        heating_window = self._in_heating_window(now)

        # Residual of the probe change against the prediction. While heating
        # the probe responds unevenly (stratification), so only drops count.
        observed = self._probe - previous_probe
        loss_change = cooled - self._equivalent
        full_residual = observed - loss_change - k_cap * heat / capacity
        residual = min(0.0, observed - loss_change) if heating_window else full_residual
        self._residuals.append((now, residual))
        while self._residuals and now - self._residuals[0][0] > SLOW_WINDOW:
            self._residuals.popleft()

        alpha = 1.0 - math.exp(-elapsed / SLOW_CORRECTION_TAU)
        if sample.meter_configured:
            # Draws are measured by the meter (their energy is already out of
            # the model): the probe only corrects the drift, beyond its
            # resolution, and is expected above the model while the water
            # at the probe is hotter than the mean (stratification).
            equivalent = predicted
            self._stratification_offset = max(
                0.0, self._stratification_offset - k_cap * heat / capacity
            )
            if params.probe_at_top and self._meter_draw is None and not heating_window:
                # In the thermostat's sheath the probe falls when the cold
                # front reaches it, not with the energy left: no correction
                # between full charges, which set the model at the probe.
                error = self._probe - self._stratification_offset - equivalent
                excess = max(0.0, abs(error) - METERED_PROBE_DEADBAND)
                equivalent += alpha * math.copysign(excess, error)
        else:
            equivalent = self._track_draws(
                now, predicted, full_residual, heating_window, params
            )
            if self._event is None and not heating_window:
                equivalent += alpha * (self._probe - equivalent)
        self._equivalent = self._clamp_temperature(equivalent, params)
        self._apply_probe_floor(params)
        self._update_hot(elapsed, ambient, params)
        self._anchor_sheath(now, params)
        if sample.meter_configured:
            self._sheath_layers(now, elapsed, params)

        if self._maintenance:
            # Episodes that include the window would learn from it: dropped.
            self._episode = None
            self._anchor = None
            self._pending_usable = []
        else:
            self._track_capacity_episode(sample, heat, elapsed, ambient, params)
            self._track_anchor(sample, heat, elapsed, ambient, params)
        # A power drop while devices restart is not a thermostat cut-off; an
        # interval with the meter not valid does not matter to the cut-off.
        if (
            (not self._maintenance or self._meter_only_maintenance)
            and full is not None
            and self._plausible_cutoff(params)
        ):
            self._calibrate(now, regulator_confirmed=full, params=params)

        self._history.append(_HistoryPoint(now, self._probe))
        while self._history and now - self._history[0].timestamp > HISTORY_SPAN:
            self._history.popleft()

        if self._maintenance:
            self._loss = _LossWindow()  # a loss window across it is not learned
        else:
            self._learn_losses(sample, now, heating_window, ambient, params)
        self._last_valid_time = now

    # ------------------------------------------------------------------
    # Energy balance
    # ------------------------------------------------------------------

    def probe_floor(self, params: TankParams) -> float | None:
        """Lowest mean a probe in the sheath allows (None: no bound).

        In a stably stratified tank the water gets warmer upwards: the water
        above the probe is at least at its temperature and the water below
        it at least at the mains temperature. So the mean is at least
        ``p · T_mains + (1 - p) · T_probe``, with ``p`` the share of the
        volume below the probe. Not the probe itself: the cold water fills
        the bottom below it first (24/11: the probe stayed at 68 °C for the
        first 30 L while the mean fell to 60 °C).
        """
        if params.probe_at_top or self._probe is None:
            return None
        share = _clamp(params.probe_volume_below, 0.0, 0.95)
        water = self._probe - self.probe_offset(params)
        return share * params.mains_temperature + (1 - share) * water

    def _apply_probe_floor(self, params: TankParams) -> None:
        """Raise a model that fell below what the probe in the sheath allows.

        E.g. draws counted at the temperature of a hot layer that was running
        out: the model lost energy the tank did not. The hot layer, above
        the probe, is never colder than it.
        """
        floor = self.probe_floor(params)
        if floor is None or self._equivalent is None:
            return
        if self._equivalent < floor:
            self._equivalent = self._clamp_temperature(floor, params)
        if self._hot is not None and self._probe is not None:
            water = self._probe - self.probe_offset(params)
            if self._hot < water:
                self._hot = self._clamp_temperature(water, params)

    def _update_hot(
        self, elapsed: timedelta, ambient: float, params: TankParams
    ) -> None:
        """Follow the hot layer at the top: losses lower it, heating raises it.

        Draws do not: cold water enters at the bottom and the water at the
        top leaves at its temperature until it runs out (plug flow). Nor
        does a heating while there is colder water below: the element is at
        the bottom, the water it heats rises only as far as water as warm as
        itself, and the energy goes into the lower layer (it is in the mean)
        until that one reaches the hot layer. Then they are one and the
        whole tank heats (:meth:`_settle_layers`).
        """
        if self._equivalent is None:
            return
        hot = self._equivalent if self._hot is None else self._hot
        rate = self._ua / (params.heat_capacity * 1000)  # 1/h
        hours = elapsed.total_seconds() / 3600
        hot = ambient + (hot - ambient) * math.exp(-rate * hours)
        if hot > self._equivalent and self._heater.state is not HeaterState.HEATING:
            # At rest the hot layer mixes with the water below it: its excess
            # over the mean fades (1-2/12: 49-54 °C over a 34 °C mean in the
            # evening, 38-39 °C the next morning).
            tau = self.mixing_tau_hours
            hot = self._equivalent + (hot - self._equivalent) * math.exp(-hours / tau)
        if not params.probe_at_top and self._probe is not None:
            # Above the probe: never colder.
            hot = max(hot, self._probe - self.probe_offset(params))
        self._hot = self._clamp_temperature(max(hot, self._equivalent), params)

    def _settle_layers(self, sample: TankSample, params: TankParams) -> None:
        """Keep the cold layer in step with the energy and the hot layer.

        Followed with a probe in the sheath and a hot water meter, from the
        energy at first (cold water at the mains temperature). Heating warms
        the cold layer (the element is at the bottom) and mixing at rest
        brings the hot one down: when they meet the tank is one layer again.
        Less energy than the litres counted allow means more cold water than
        was counted: the thermocline is higher. Not while a draw runs: its
        litres and its energy are settled when it ends.
        """
        if params.probe_at_top or not sample.meter_configured:
            self._cold_liters = None
            self._hot_source = None
            self._hot_anchored = None
            return
        mean = self._equivalent
        if mean is None or self._meter_draw is not None:
            return
        top = self.top_temperature(params)
        assert top is not None
        liters, cold = cold_layer(
            params.volume_l,
            mean,
            top,
            params.mains_temperature,
            self._cold_liters or 0.0,
        )
        if liters > 0 and cold >= top - LAYER_MERGE_MARGIN:
            # One layer again, at the mean: nothing measures its top now.
            liters = 0.0
            self._hot = mean
            self._hot_source = None
            self._hot_anchored = None
        if liters <= 0 and self._heater.state is HeaterState.HEATING:
            # One layer with the element heating it from the bottom (the
            # heating brought the lower layer up to the hot one, or a draw
            # found no hotter water at the top): uniform, as after a cut-off.
            self._uniform = True
        self._cold_liters = liters

    def _sheath_steady(self, now: datetime) -> bool:
        """The probe moved less than :data:`SHEATH_STEADY_SPAN` over the window."""
        if not self._history or now - self._history[0].timestamp < (
            SHEATH_STEADY_WINDOW
        ):
            return False
        recent = [
            point.probe
            for point in self._history
            if now - point.timestamp <= SHEATH_STEADY_WINDOW
        ]
        if self._probe is not None:
            recent.append(self._probe)
        return bool(recent) and max(recent) - min(recent) <= SHEATH_STEADY_SPAN

    def _sheath_layers(
        self, now: datetime, elapsed: timedelta, params: TankParams
    ) -> None:
        """Use a settled probe in the sheath for what it can say of the layers.

        The probe sits low in the tank, next to the thermostat and the cold
        water inlet, and its offset over the water was learned on a uniform
        tank. So it tells the temperature of the hot layer only while the
        tank is still uniform (:attr:`_uniform`: a cut-off or a heating that
        merged the layers, and no draw of a few litres since): then a hot
        layer the model holds hotter than the probe reads is brought down to
        it, and the energy with it.

        With two layers it is the lower one the probe is in, once the litres
        drawn reach the volume below it (less a margin): a lower layer the
        model holds warmer than the probe reads is brought down to it, and
        the hot layer is left alone. Its temperature is then the outlet's
        business, never the probe's. A cold probe also says where the
        thermocline is: at the probe or above it. With fewer litres drawn
        the probe is between the two and says nothing.

        The probe is slow, so it is used once it has stopped moving, with no
        draw for :data:`SHEATH_REST`. And while the element heats and the
        probe rises with it: the thermostat shares the sheath and has not
        opened, so the water around it (the lower layer, or the whole of a
        uniform tank) is not above the probe either, and the model follows
        it at once (:data:`SHEATH_HEATING_TAU`); that is no measurement of
        the hot layer. A probe that does not move while the element heats is
        not in the water being heated: it bounds nothing.
        """
        if (
            params.probe_at_top
            or self._cold_liters is None
            or self._probe is None
            or self._equivalent is None
            or self._hot is None
            or self._maintenance
            or not self._sheath_undisturbed(now)
        ):
            return
        heating = self._heater.state is HeaterState.HEATING
        steady = not heating and self._sheath_steady(now)
        if not steady and not (heating and self._sheath_rising(now)):
            return
        volume = params.volume_l
        below = _clamp(params.probe_volume_below, 0.0, 0.95) * volume
        water = self._probe - self.probe_offset(params)
        mains = params.mains_temperature
        hot = max(self._hot, self._equivalent)
        tau = SLOW_CORRECTION_TAU if steady else SHEATH_HEATING_TAU
        alpha = 1.0 - math.exp(-elapsed / tau)
        if self._cold_liters <= below - THERMOCLINE_MARGIN_L:
            if not self._uniform:
                return
            excess = hot - water - METERED_PROBE_DEADBAND
            if excess > 0:
                drop = alpha * excess
                share = (volume - self._cold_liters) / volume
                self._hot = self._clamp_temperature(hot - drop, params)
                self._equivalent = self._clamp_temperature(
                    self._equivalent - share * drop, params
                )
            if steady and hot - water <= 2 * METERED_PROBE_DEADBAND:
                # The probe agrees with the hot layer (or has brought it down).
                self._hot_source = SOURCE_SHEATH
                self._hot_anchored = now
            return
        # The probe is in the lower layer: only that one follows it.
        liters, lower = cold_layer(
            volume, self._equivalent, hot, mains, self._cold_liters
        )
        excess = lower - water - METERED_PROBE_DEADBAND
        if liters > 0 and excess > 0:
            self._equivalent = self._clamp_temperature(
                self._equivalent - alpha * excess * liters / volume, params
            )
        if steady and water <= mains + SHEATH_COLD_SHARE * (hot - mains):
            self._cold_liters = max(self._cold_liters, below)

    def _sheath_rising(self, now: datetime) -> bool:
        """The probe is at its highest of the window, well above its lowest."""
        if self._probe is None:
            return False
        recent = [
            point.probe
            for point in self._history
            if now - point.timestamp <= SHEATH_STEADY_WINDOW
        ]
        return (
            bool(recent)
            and self._probe >= max(recent)
            and self._probe - min(recent) >= SHEATH_STEADY_SPAN
        )

    def _sheath_undisturbed(self, now: datetime) -> bool:
        """No draw running, nor one that ended less than :data:`SHEATH_REST` ago.

        The cold water that came in passes by the probe and takes a while to
        settle below it.
        """
        ended = self._last_consumption_end
        return (
            self._meter_draw is None
            and self._event is None
            and (ended is None or now - ended >= SHEATH_REST)
        )

    def _sheath_resting(self, now: datetime) -> bool:
        """No draw and no heating for :data:`SHEATH_REST`."""
        ended = self._last_consumption_end
        heated = self._heater.last_heating_end
        return (
            self._meter_draw is None
            and self._event is None
            and not self._maintenance
            and not self._in_heating_window(now)
            and (ended is None or now - ended >= SHEATH_REST)
            and (heated is None or now - heated >= SHEATH_REST)
        )

    def _anchor_sheath(self, now: datetime, params: TankParams) -> None:
        """Follow the mixing at rest with a probe in the sheath.

        The probe is a point of the profile, at the share of the volume
        below it. It anchors the model from below all the time (the mean is
        at least :meth:`probe_floor` and the top at least the probe), and at
        rest its deficit under the mean fades as the tank mixes: that gives
        the time constant of the mixing across a quiet night, without
        waiting for two draws. It does not bound the top from above: on
        24/11 it read 32 °C under a 35 °C mean with the top still at 60 °C
        (a step, not a slope).
        """
        self._sheath = not params.probe_at_top
        share = params.probe_volume_below
        if (
            params.probe_at_top
            or self._probe is None
            or self._equivalent is None
            or share > SHEATH_MAX_SHARE
            or not self._sheath_resting(now)
        ):
            self._close_sheath_rest()
            return
        water = self._probe - self.probe_offset(params)
        deficit = self._equivalent - water
        rest = self._sheath_rest
        if rest is None:
            if deficit >= SHEATH_MIXING_MIN_DEFICIT:
                self._sheath_rest = (now, deficit, deficit, now, 0.0)
                self._sheath_start = water
            return
        self._sheath_rest = (rest[0], rest[1], deficit, now, water - self._sheath_start)
        if now - rest[0] >= MAX_GAP_DRAW:
            self._close_sheath_rest()

    def _close_sheath_rest(self) -> None:
        """The quiet stretch ended: a mixing sample if it was long enough."""
        rest, self._sheath_rest = self._sheath_rest, None
        if rest is None:
            return
        start, before, after, end, rise = rest
        hours = (end - start).total_seconds() / 3600
        if end - start < MIXING_MIN_REST:
            return
        details = {
            "time": end.isoformat(),
            "source": "sheath",
            "hours": round(hours, 2),
            "excess_before": round(before, 2),
            "excess_after": round(after, 2),
        }
        # The probe must have risen: a deficit that shrinks only because the
        # mean cools down is not mixing.
        if before - after < SHEATH_MIXING_MIN_DECAY or rise < SHEATH_MIXING_MIN_DECAY:
            self.last_mixing_rejection = {"reason": "no_decay", **details}
            return
        # Mixed before the end: the time constant is at most this.
        after = max(after, SHEATH_MIXING_MIN_END)
        self._add_mixing_sample(hours / math.log(before / after), details)

    def _add_mixing_sample(self, tau: float, details: dict[str, Any]) -> None:
        """Keep a mixing time constant unless it is far from the others."""
        tau = _clamp(tau, *MIXING_TAU_RANGE)
        details["tau_hours"] = round(tau, 2)
        current = self.mixing_tau_hours
        if len(self._mixing_samples) >= MIXING_OUTLIER_FROM and not (
            current / MIXING_OUTLIER_RATIO <= tau <= current * MIXING_OUTLIER_RATIO
        ):
            self.last_mixing_rejection = {"reason": "outlier", **details}
            return
        self._mixing_samples.append(tau)
        del self._mixing_samples[:-MAX_MIXING_SAMPLES]

    def _ambient(self, sample: TankSample, params: TankParams) -> float:
        if sample.ambient_temperature is not None:
            return sample.ambient_temperature
        return params.ambient_temperature

    def _heater_energy(
        self,
        sample: TankSample,
        params: TankParams,
        elapsed: timedelta,
        *,
        integrate_power: bool = True,
    ) -> float:
        """Return the heater energy (kWh) since the previous valid sample."""
        hours = elapsed.total_seconds() / 3600
        limit = params.rated_power_w / 1000 * hours * HEATER_ENERGY_MARGIN
        previous_power, self._last_power = self._last_power, sample.power
        previous, self._last_energy = self._last_energy, sample.energy
        if sample.energy is not None:
            if previous is None:
                return 0.0
            delta = sample.energy - previous
            if delta <= 0:
                return 0.0  # meter reset or no heating
            return min(delta, limit)
        # No energy meter: integrate the power (trapezoid).
        if not integrate_power or previous_power is None or sample.power is None:
            return 0.0
        average_w = max(0.0, (previous_power + sample.power) / 2)
        return min(average_w / 1000 * hours, limit)

    def _predict(
        self,
        equivalent: float,
        heat_kwh: float,
        elapsed: timedelta,
        params: TankParams,
        ambient: float,
    ) -> float:
        hours = elapsed.total_seconds() / 3600
        capacity = params.heat_capacity
        rate = self._ua / (capacity * 1000)  # 1/h
        cooled = ambient + (equivalent - ambient) * math.exp(-rate * hours)
        return self._clamp_temperature(
            cooled + self.capacity_factor(params) * heat_kwh / capacity, params
        )

    def _clamp_temperature(self, value: float, params: TankParams) -> float:
        return _clamp(
            value,
            min(params.mains_temperature, params.ambient_temperature),
            self.mean_ceiling(params),
        )

    def _learn_heater_power(self, sample: TankSample) -> None:
        """Learn the full heater power from samples at full regulator output."""
        assert sample.power is not None
        if sample.power <= HEATER_POWER_MIN_W:
            return
        if sample.regulator_known and not (
            sample.manual_mode
            or (
                sample.regulator is not None
                and sample.regulator >= REGULATOR_FULL_PERCENT
            )
        ):
            return
        self._heater_power_samples += 1
        if self._heater_power_w is None:
            self._heater_power_w = sample.power
            return
        alpha = max(1.0 / self._heater_power_samples, HEATER_POWER_MIN_ALPHA)
        self._heater_power_w += alpha * (sample.power - self._heater_power_w)

    # ------------------------------------------------------------------
    # Heater state machine and recalibration
    # ------------------------------------------------------------------

    def _update_heater(
        self, sample: TankSample, heat: float, params: TankParams
    ) -> bool | None:
        """Advance the heater state machine.

        Returns None when the tank is not confirmed full, True when the
        thermostat cut-off was confirmed by the regulator and False when it
        was confirmed by the temperature backup criterion.
        """
        assert sample.power is not None
        tracker = self._heater
        now = sample.timestamp

        if sample.power > params.power_threshold_w:
            if tracker.state is HeaterState.IDLE:
                tracker.episode_energy = 0.0
            tracker.state = HeaterState.HEATING
            tracker.episode_energy += heat
            tracker.below_since = None
            tracker.demand_since = None
            tracker.drop_demand = None
            tracker.last_heating_sample = now
            tracker.last_reading = sample.temperature
            return None

        if tracker.state is HeaterState.HEATING:
            tracker.episode_energy += heat
            tracker.state = HeaterState.CHECKING
            tracker.below_since = now
            tracker.last_heating_end = now
            tracker.drop_demand = None
            tracker.peak_probe = None
        reading = sample.temperature
        if tracker.state is HeaterState.CHECKING and reading is not None:
            if tracker.last_reading is not None:
                reading = min(reading, tracker.last_reading)
            if tracker.peak_probe is None or reading > tracker.peak_probe:
                tracker.peak_probe = reading
        tracker.last_reading = sample.temperature

        drop = sample.power_drop
        if (
            tracker.state is HeaterState.CHECKING
            and drop is not None
            and drop.timestamp <= now
            and (
                tracker.last_heating_sample is None
                or drop.timestamp >= tracker.last_heating_sample
            )
            and (tracker.drop_demand is None or drop.timestamp >= tracker.below_since)
        ):
            # Exact instant of the cut-off and the regulator state then.
            tracker.below_since = drop.timestamp
            tracker.last_heating_end = drop.timestamp
            tracker.drop_demand = drop.demand
            if drop.disturbed:
                # The regulator (or its power supply) stopped the heating:
                # the episode ends without a cut-off.
                tracker.state = HeaterState.IDLE
                tracker.drop_demand = None
                return None

        if tracker.state is not HeaterState.CHECKING:
            return None
        assert tracker.below_since is not None

        if tracker.episode_energy < MIN_EPISODE_ENERGY_KWH:
            # A short spike, not a heating episode.
            tracker.state = HeaterState.IDLE
            return None

        if tracker.drop_demand:
            # The regulator was asking for power when the element stopped
            # drawing it: the thermostat is open, even if the regulator is
            # switched off afterwards.
            if now - tracker.below_since >= FULL_CONFIRM:
                tracker.state = HeaterState.IDLE
                return True
            return None

        if sample.regulator_known:
            if sample.regulator_demand:
                if tracker.demand_since is None:
                    tracker.demand_since = now
                if now - tracker.demand_since >= FULL_CONFIRM:
                    tracker.state = HeaterState.IDLE
                    return True
            else:
                # Regulator at rest: heating stopped for lack of surplus.
                tracker.demand_since = None
            if now - tracker.below_since > FULL_CHECK_WINDOW:
                tracker.state = HeaterState.IDLE
            return None

        if sample.regulator_configured:
            # Regulator configured but unavailable: nothing can be concluded.
            if now - tracker.below_since > FULL_CHECK_WINDOW:
                tracker.state = HeaterState.IDLE
            return None

        # Backup criterion: no regulator in the installation.
        if now - tracker.below_since >= FULL_CONFIRM:
            tracker.state = HeaterState.IDLE
            assert self._probe is not None
            if self._probe >= self.cutoff_temperature(params) - BACKUP_FULL_MARGIN:
                return False
        return None

    def _plausible_cutoff(self, params: TankParams) -> bool:
        """Return True if the probe is plausible for a thermostat cut-off.

        Until a cut-off has been learned, high enough compared with the
        configured cut-off; afterwards, close to the known cut-off.
        """
        value = self._cutoff_reading()
        if self._cutoff_samples:
            known = self.cutoff_temperature(params)
            return abs(value - known) <= CUTOFF_PLAUSIBLE_NEAR
        return value >= params.cutoff_temperature - CUTOFF_PLAUSIBLE_BELOW

    def _cutoff_reading(self) -> float:
        """The probe at the cut-off: its highest reading from the drop on."""
        assert self._probe is not None
        peak = self._heater.peak_probe
        return self._probe if peak is None else peak

    def _track_heating_peak(self, sample: TankSample, params: TankParams) -> None:
        """Follow the highest probe reading while the element draws power."""
        heating = (
            sample.power is not None
            and sample.power > params.power_threshold_w
            and sample.temperature is not None
            and (not self._maintenance or self._meter_only_maintenance)
        )
        if not heating:
            self._last_heating_reading = None
            return
        assert sample.temperature is not None
        previous, self._last_heating_reading = (
            self._last_heating_reading,
            sample.temperature,
        )
        if previous is None:
            return
        reading = min(previous, sample.temperature)
        if self._heating_peak is None or reading > self._heating_peak:
            self._heating_peak = reading
            self._heating_peak_time = sample.timestamp

    @property
    def heating_peak(self) -> float | None:
        """Highest probe reading with the element still drawing power."""
        return self._heating_peak

    @property
    def last_cutoff(self) -> datetime | None:
        """When the last thermostat cut-off was observed (None: not known)."""
        times = [moment for moment, _ in self._cutoffs if moment is not None]
        return max(times) if times else None

    @property
    def cutoff_samples(self) -> tuple[float, ...]:
        """Return the learned cut-off samples, oldest first."""
        return tuple(self._cutoff_samples)

    def discard_cutoff_sample(
        self, *, index: int | None = None, value: float | None = None
    ) -> float:
        """Forget one learned cut-off sample and return it.

        ``index`` counts from the oldest (0; negative values from the newest,
        -1 being the last); ``value`` removes the sample closest to it, within
        :data:`CUTOFF_MATCH_MARGIN`. Raises ValueError if nothing matches.
        """
        samples = self._cutoff_samples
        if not samples:
            raise ValueError("no cut-off samples")
        # Remembered, so that a history import does not learn it again.
        if value is not None:
            position = min(range(len(samples)), key=lambda i: abs(samples[i] - value))
            if abs(samples[position] - value) > CUTOFF_MATCH_MARGIN:
                raise ValueError(f"no cut-off sample near {value}")
        elif index is not None:
            if not -len(samples) <= index < len(samples):
                raise ValueError(f"index {index} out of range")
            position = index % len(samples)
        else:
            raise ValueError("an index or a value is required")
        removed = self._cutoffs.pop(position)
        self._discarded_cutoffs = [*self._discarded_cutoffs, removed][
            -MAX_CUTOFF_SAMPLES:
        ]
        return removed[1]

    def purge_cutoffs(self, params: TankParams) -> int:
        """Forget learned cut-offs that cannot be thermostat cut-offs.

        Returns how many were removed.
        """
        minimum = params.cutoff_temperature - CUTOFF_PLAUSIBLE_BELOW
        kept = [sample for sample in self._cutoffs if sample[1] >= minimum]
        removed = len(self._cutoffs) - len(kept)
        self._cutoffs = kept
        return removed

    def _calibrate(
        self, now: datetime, *, regulator_confirmed: bool, params: TankParams
    ) -> None:
        assert self._probe is not None
        reading = self._cutoff_reading()
        if (
            regulator_confirmed
            or reading >= self.cutoff_temperature(params) - CUTOFF_LEARN_MARGIN
        ):
            self._cutoffs.append((now, reading))
            del self._cutoffs[:-MAX_CUTOFF_SAMPLES]
        # In water terms: a probe in the sheath reads above the water, and the
        # mean never goes beyond the learned cut-off plus its tolerance.
        offset = self.probe_offset(params)
        self._equivalent = min(
            (self._probe if regulator_confirmed else self.cutoff_temperature(params))
            - offset,
            self.mean_ceiling(params),
        )
        self._uncertain = False
        self._uncertain_since = None
        self._stratification_offset = 0.0  # heated to the cut-off: mixed
        self._hot = self._equivalent
        if self._cold_liters is not None:
            self._cold_liters = 0.0
        self._hot_source = None
        self._hot_anchored = None
        self._uniform = True
        self._calibration_count += 1
        self._last_calibration = now
        # As the probe reads it: the offset is learned against it.
        self.outlet_calibration.cutoff(now, self._equivalent + offset)
        self._balance_cutoff(now, params)
        self._heater.episode_energy = 0.0
        self._history.clear()
        self._residuals.clear()

    def _in_heating_window(self, now: datetime) -> bool:
        """Return True while heating or shortly after (probe still settling)."""
        tracker = self._heater
        return tracker.state is not HeaterState.IDLE or (
            tracker.last_heating_end is not None
            and now - tracker.last_heating_end <= POST_HEATING
        )

    # ------------------------------------------------------------------
    # Draw detection
    # ------------------------------------------------------------------

    def _residual_sum(self, now: datetime, window: timedelta) -> float:
        return sum(value for moment, value in self._residuals if now - moment < window)

    def _track_draws(
        self,
        now: datetime,
        predicted: float,
        full_residual: float,
        heating_window: bool,
        params: TankParams,
    ) -> float:
        """Detect and follow draws; return the corrected equivalent temperature.

        The draw energy is the residual accumulated since the draw started
        (``C · ΔT_residual / k_cap``), including the heat added meanwhile.
        """
        assert self._probe is not None
        capacity = params.heat_capacity
        k_cap = self.capacity_factor(params)
        event = self._event

        if event is not None:
            # While water is drawn the probe is the best estimate of the
            # mixed temperature; the model never rises faster than the heat
            # input. The draw energy is what the balance cannot explain.
            corrected = min(predicted, self._probe)
            event.energy_kwh -= full_residual * capacity / k_cap
            if (
                event.energy_at_comfort is None
                and self._probe < params.comfort_min_temperature
            ):
                event.energy_at_comfort = event.energy_kwh
            if self._probe < event.min_probe - MIN_TRACK_DROP:
                event.min_probe = self._probe
                event.min_time = now
            end_window, tolerance = (
                (SLOW_END_WINDOW, SLOW_END_TOLERANCE)
                if event.slow
                else (END_WINDOW, END_TOLERANCE)
            )
            if (
                now - event.detected >= end_window
                and self._residual_sum(now, end_window) > -tolerance
            ):
                self._close_event(now, params)
            return corrected

        threshold = HEATING_DRAW_THRESHOLD if heating_window else IDLE_DRAW_THRESHOLD
        window = RESIDUAL_WINDOW
        slow = False
        if self._residual_sum(now, RESIDUAL_WINDOW) >= threshold:
            if not self._slow_draw(now, heating_window, params):
                return predicted
            window = SLOW_WINDOW
            slow = True
            self._loss = _LossWindow()  # the window contained the draw

        recent = [point for point in self._history if now - point.timestamp <= window]
        reference = max(recent, key=lambda point: point.probe, default=None)
        start, start_temperature = (
            (reference.timestamp, reference.probe)
            if reference is not None
            else (now, self._probe)
        )
        corrected = min(predicted, self._probe)
        self._filter.tau_s = FILTER_FAST_TAU_S
        self._event = _ActiveEvent(
            start=start,
            start_temperature=start_temperature,
            energy_kwh=-self._residual_sum(now, window) * capacity / k_cap,
            min_probe=self._probe,
            min_time=now,
            detected=now,
            while_heating=heating_window,
            slow=slow,
        )
        if self._episode is not None:
            self._episode.draw_seen = True
        return corrected

    def _slow_draw(
        self, now: datetime, heating_window: bool, params: TankParams
    ) -> bool:
        """Return True if the probe fell slowly but clearly over an hour.

        Both the residual accumulated over the hour and the robust slope of
        the whole hour (less sensitive to noise than its two ends) must show
        a drop beyond the standing losses.
        """
        if heating_window or not self._residuals:
            return False
        if now - self._residuals[0][0] < SLOW_WINDOW - timedelta(minutes=5):
            return False  # not enough history yet
        for reference in (self._heater.last_heating_end, self._last_consumption_end):
            if reference is not None and now - reference < SLOW_SETTLE:
                return False
        if self._residual_sum(now, SLOW_WINDOW) >= SLOW_DRAW_THRESHOLD:
            return False
        points = [
            ((point.timestamp - now).total_seconds() / 3600, point.probe)
            for point in self._history
        ]
        if len(points) < 2:
            return False
        slope, _ = theil_sen(points)  # °C/h
        assert self._equivalent is not None
        loss_rate = (
            self._ua
            * (self._equivalent - params.ambient_temperature)
            / (params.heat_capacity * 1000)
        )
        hours = SLOW_WINDOW.total_seconds() / 3600
        return (slope + loss_rate) * hours < SLOW_DRAW_THRESHOLD

    def _close_event(self, now: datetime, params: TankParams) -> None:
        event = self._event
        assert event is not None
        self._consumptions.append(
            ConsumptionEvent(
                start=event.start,
                end=event.min_time,
                energy_kwh=max(0.0, event.energy_kwh),
                start_temperature=event.start_temperature,
                min_temperature=event.min_probe,
                while_heating=event.while_heating,
                shortage=self._is_shortage(event.min_probe, params),
                slow=event.slow,
            )
        )
        self._track_margin(self._consumptions[-1])
        self._mixing_anchor = None
        if self._consumptions[-1].shortage:
            self._observe_shortage(
                event.start,
                event.energy_at_comfort
                if event.energy_at_comfort is not None
                else event.energy_kwh,
                params,
            )
        self._event = None
        self._filter.tau_s = FILTER_TAU_S
        self._last_consumption_end = now
        self._history.clear()
        self._residuals.clear()

    def _is_shortage(self, probe_minimum: float, params: TankParams) -> bool:
        """Whether a draw left the water below the comfort temperature.

        With the probe at the top, its minimum tells. In the thermostat's
        sheath it falls below comfort long before the hot water at the top
        runs out: then only the model can tell, when no useful energy is left.
        """
        if params.probe_at_top:
            return probe_minimum <= params.comfort_min_temperature - SHORTAGE_MARGIN
        return (
            self._equivalent is not None
            and self._equivalent <= self.useful_floor_temperature(params)
        )

    def _observe_shortage(
        self, start: datetime, energy_until_comfort: float, params: TankParams
    ) -> None:
        """Keep a shortage (the last draw) to learn k_use when reconciled.

        Only with the probe at the top: the litres drawn until it crossed the
        comfort temperature are the useful litres. In the sheath it crosses
        it much earlier, so nothing is learned.
        """
        anchor = self._anchor
        if anchor is None or not params.probe_at_top:
            return
        before = sum(
            draw.energy_kwh
            for draw in list(self._consumptions)[:-1]
            if anchor.time <= draw.start < start
        )
        self._pending_usable.append(
            _UsableObservation(
                anchor_time=anchor.time,
                anchor_probe=anchor.probe,
                energy_before_kwh=before,
                energy_until_comfort_kwh=energy_until_comfort,
                mains=params.mains_temperature,
                shower=params.shower_temperature,
                comfort=params.comfort_min_temperature,
                volume_l=params.volume_l,
            )
        )

    # ------------------------------------------------------------------
    # Hot water meter
    # ------------------------------------------------------------------

    def _outlet_temperature(self, now: datetime, params: TankParams) -> float | None:
        """Return the temperature of the water leaving the tank now.

        With the probe at the top, its last reading, or the model with the
        expected stratification when it is too old. With the probe in the
        thermostat's sheath, the hot layer: the probe there reads the cold
        water entering, not the water leaving.
        """
        if not params.probe_at_top:
            if self._equivalent is None:
                return None
            return max(self._equivalent, self._hot or self._equivalent)
        if (
            self._probe is not None
            and self._last_probe_time is not None
            and now - self._last_probe_time <= METER_PROBE_MAX_AGE
        ):
            return self._probe
        if self._equivalent is None:
            return None
        return self._equivalent + self._stratification_offset

    def _track_meter(self, sample: TankSample, params: TankParams) -> None:
        """Count the litres leaving the tank and group them into draws.

        A draw starts with the first new litre and ends after
        ``METER_DRAW_END`` without another one (and without flow, if the
        flow rate is known). Its energy is ``litres · c · (T_out - T_mains)``
        with the tank temperature when it started: the water leaves hot
        nearly the whole draw in a stratified tank.
        """
        now = sample.timestamp
        heating = sample.power is not None and sample.power > params.power_threshold_w
        draw = self._meter_draw
        if sample.inlet_draw is not None:
            self._inlet_draw = sample.inlet_draw
        if heating:
            if draw is not None:
                draw.heating = True
            if self._strat_probe is not None:
                self._strat_probe.heating = True
        volume = sample.hot_water_volume
        if volume is None:
            return  # meter unavailable: its litres are counted when it returns
        previous, since = self._meter_volume, self._meter_time
        self._meter_volume, self._meter_time = volume, now
        if previous is None or since is None or now <= since:
            return
        delta = volume - previous
        elapsed = now - since
        limit = METER_MAX_FLOW_L_PER_MIN * elapsed.total_seconds() / 60 + 1
        if delta < 0 or delta > limit or elapsed > MAX_GAP_DRAW:
            return  # meter reset, glitch or too long a gap: count from here
        if delta > 0:
            outlet = self._outlet_temperature(now, params)
            if draw is None:
                if outlet is None:
                    return  # nothing known about the tank yet
                draw = self._open_meter_draw(since, now, outlet, heating, params)
            if elapsed > METER_DRAW_END:
                draw.estimated = True  # litres counted across a gap
            if sample.outlet_configured and draw.immersion:
                self._add_immersion_litres(draw, sample, previous, since, delta, params)
            elif sample.outlet_configured:
                self._add_measured_litres(draw, sample, previous, since, delta, params)
            else:
                self._add_meter_litres(draw, delta, params)
            draw.last_flow = now
        if draw is None:
            return
        if sample.temperature is not None:
            if draw.min_probe is None or sample.temperature < draw.min_probe:
                draw.min_probe = sample.temperature
            if (
                draw.energy_at_comfort is None
                and sample.temperature < params.comfort_min_temperature
            ):
                draw.energy_at_comfort = draw.energy_kwh
        flowing = sample.hot_water_flow is not None and sample.hot_water_flow > 0
        if delta <= 0 and not flowing and now - draw.last_flow >= METER_DRAW_END:
            self._close_meter_draw(now, params)

    def _open_meter_draw(
        self,
        since: datetime,
        now: datetime,
        outlet: float,
        heating: bool,
        params: TankParams,
    ) -> _MeterDraw:
        draw = _MeterDraw(
            start=since,
            last_flow=now,
            outlet=outlet,
            heating=heating,
            start_equivalent=self._equivalent,
            start_floor=self.useful_floor_temperature(params),
            start_useful=self.raw_useful_liters(params),
            start_liters=self.liters_now(params),
            start_top=self.top_temperature(params),
            immersion=self._outlet_configured and self.outlet_calibration.immersion,
        )
        anchor, self._mixing_anchor = self._mixing_anchor, None
        if anchor is not None and since - anchor[0] >= MIXING_MIN_REST:
            draw.mixing_anchor = anchor
        self._meter_draw = draw
        if self._episode is not None:
            self._episode.draw_seen = True
        if (
            self._strat_probe is None
            and not heating
            and not self._in_heating_window(now)
            and self._probe is not None
            and self._last_probe_time is not None
            and now - self._last_probe_time <= METER_PROBE_MAX_AGE
        ):
            self._strat_probe = _StratificationProbe(
                start_probe=self._probe, start_time=self._last_probe_time
            )
        return draw

    def _add_measured_litres(
        self,
        draw: _MeterDraw,
        sample: TankSample,
        previous: float,
        since: datetime,
        delta: float,
        params: TankParams,
    ) -> None:
        """Take the litres out of the model at the measured outlet temperature.

        Litre by litre: each increment of the meter at the temperature read
        at the outlet then (the last settled reading while flowing, or the
        next one). Readings in the first ``OUTLET_SETTLE`` of the draw are the
        water standing in the pipe; without a settled reading yet, the model's
        outlet temperature is used. Without the meter's own readings the
        litres of the sample go at its end, and every reading in between is
        taken as flowing.
        """
        increments, exact = self._meter_increments(sample, previous, since, delta)
        if draw.flow_start is None:
            draw.flow_start = increments[0][0] if exact else since
        settle = draw.flow_start + OUTLET_SETTLE
        times = [moment for moment, _ in increments]

        def flowing(moment: datetime) -> bool:
            if not exact:
                return since < moment <= sample.timestamp
            return any(abs(moment - item) <= OUTLET_FLOW_WINDOW for item in times)

        readings = [
            (moment, value)
            for moment, value in sorted(sample.outlet_readings)
            if moment >= settle and flowing(moment)
        ]
        comfort = params.comfort_min_temperature - OUTLET_SHORTAGE_MARGIN
        for _moment, value in readings:
            draw.below_comfort += value < comfort
            draw.outlet_min = (
                value if draw.outlet_min is None else min(draw.outlet_min, value)
            )
        for moment, liters in increments:
            for when, value in readings:
                if when <= moment:
                    self._track_outlet_fall(draw, when, value, params)
            before = [value for when, value in readings if when <= moment]
            after = [value for when, value in readings if when > moment]
            if before:
                outlet = before[-1]
            elif draw.settled_outlet is not None:
                outlet = draw.settled_outlet
            elif after:
                outlet = after[0]
            else:
                outlet = None
            if before and before[-1] < comfort:
                # Measured below comfort (the pipe's standing water is not in
                # ``readings``): what the household lacked.
                draw.short_liters += liters
                draw.missing_kwh += (
                    liters
                    * WATER_HEAT_CAPACITY_KWH_PER_L_K
                    * max(0.0, params.shower_temperature - before[-1])
                )
            if outlet is not None:
                draw.settled_outlet = outlet
                self._track_comfort(
                    draw,
                    liters,
                    outlet,
                    params,
                    params.useful_threshold
                    if self.is_stratified(params)
                    else params.comfort_min_temperature,
                )
            temperature = draw.outlet if outlet is None else outlet
            self._take_litres(draw, liters, temperature, params)
        for when, value in readings:
            self._track_outlet_fall(draw, when, value, params)
        if readings:
            moment, value = readings[-1]
            self._outlet_measured = (moment, value)
            if self._equivalent is not None:
                draw.outlet_margin = value - self._equivalent
            # The water leaving is the hot layer: measured, not assumed from
            # the last full charge.
            self._hot = self._clamp_temperature(value, params)
            self._hot_source, self._hot_anchored = SOURCE_OUTLET, moment

    @staticmethod
    def _meter_increments(
        sample: TankSample, previous: float, since: datetime, delta: float
    ) -> tuple[list[tuple[datetime, float]], bool]:
        """The litres of a sample one by one (time, litres), oldest first.

        From the meter's own readings; what they do not explain goes at the
        end of the sample. The second value says whether there were any.
        """
        increments: list[tuple[datetime, float]] = []
        volume = previous
        for moment, value in sorted(sample.meter_readings):
            if since < moment <= sample.timestamp and value > volume:
                increments.append((moment, value - volume))
                volume = value
        exact = bool(increments)
        rest = delta - sum(liters for _, liters in increments)
        if rest > 1e-9:
            increments.append((sample.timestamp, rest))
        return increments, exact

    def _add_immersion_litres(
        self,
        draw: _MeterDraw,
        sample: TankSample,
        previous: float,
        since: datetime,
        delta: float,
        params: TankParams,
    ) -> None:
        """Take the litres out of the model with an immersion outlet probe.

        The probe reads the water itself, but only once the water standing
        in the pipe has left: until the pipe is purged the litres go at the
        model's outlet temperature, and when it is, all of them are counted
        again at what the outlet reads then (they left the tank at that
        temperature; the probe was reading the pipe). After the purge every
        litre goes at the reading in force: that is the energy delivered,
        and only those litres can be a shortage.
        """
        increments, exact = self._meter_increments(sample, previous, since, delta)
        if draw.flow_start is None:
            draw.flow_start = increments[0][0] if exact else since
        start = draw.flow_start
        times = [moment for moment, _ in increments]

        def flowing(moment: datetime) -> bool:
            if moment < start:
                return False
            if not exact:
                return since < moment <= sample.timestamp
            return any(abs(moment - item) <= OUTLET_FLOW_WINDOW for item in times)

        events: list[tuple[datetime, int, float]] = [
            (moment, 0, value)
            for moment, value in sample.outlet_readings
            if flowing(moment)
        ]
        events += [(moment, 1, liters) for moment, liters in increments]
        for moment, kind, value in sorted(events):
            if kind == 0:
                self._immersion_reading(draw, moment, value, params)
            else:
                self._immersion_litres(draw, moment, value, params)

    def _immersion_reading(
        self, draw: _MeterDraw, moment: datetime, value: float, params: TankParams
    ) -> None:
        """One reading of the immersion probe while the water flows."""
        last, draw.last_outlet = draw.last_outlet, (moment, value)
        self._track_outlet_settling(draw, moment, value)
        if (
            draw.purged
            and draw.purge_temperature is not None
            and value > draw.purge_temperature + PURGE_REOPEN_RISE
            and draw.liters <= self.purge_limit()
            and params.outlet_purge_liters <= 0
        ):
            # Still warming up: what looked steady was the pipe.
            draw.purged = False
            draw.outlet_settled = draw.outlet_steady
            draw.served_liters = 0.0
            draw.outlet_peak = None
            draw.comfort_fell = False
            draw.below_comfort_liters = 0.0
            draw.below_comfort = 0
            draw.short_liters = 0.0
            draw.missing_kwh = 0.0
            draw.outlet_min = None
            draw.settled_outlet = None
            draw.measured_liters = 0.0
            draw.measured_sum = 0.0
        if not draw.purged:
            steady = False
            if last is not None:
                seconds = (moment - last[0]).total_seconds()
                if seconds > 0:
                    step = _clamp(
                        PURGE_STABLE_RATE * seconds,
                        PURGE_STABLE_MIN_STEP,
                        PURGE_STABLE_MAX_STEP,
                    )
                    steady = abs(value - last[1]) <= step
            self._check_purge(draw, moment, params, steady=steady)
            if not draw.purged:
                return
        comfort = params.comfort_min_temperature - OUTLET_SHORTAGE_MARGIN
        draw.below_comfort += value < comfort
        draw.outlet_min = (
            value if draw.outlet_min is None else min(draw.outlet_min, value)
        )
        draw.settled_outlet = value
        self._track_outlet_fall(draw, moment, value, params)
        self._outlet_measured = (moment, value)
        if self._equivalent is not None:
            draw.outlet_margin = value - self._equivalent
        self._anchor_hot(draw, value, moment, params)

    @staticmethod
    def _track_outlet_settling(
        draw: _MeterDraw, moment: datetime, value: float
    ) -> None:
        """Follow whether the outlet of a draw has settled.

        Settled: there is a reading of flowing water at least
        :data:`OUTLET_SETTLED_WINDOW` old (and no older than
        :data:`OUTLET_SETTLED_MAX_AGE`), and this one is at most
        :data:`OUTLET_SETTLED_RISE` above the lowest since the newest such
        reading. Until then the pipe and the fitting are still warming up.
        """
        trail = draw.outlet_trail
        if trail and moment <= trail[-1][0]:
            return
        trail.append((moment, value))
        while trail[0][0] < moment - OUTLET_SETTLED_MAX_AGE:
            del trail[0]
        old = [
            index
            for index, (when, _) in enumerate(trail)
            if when <= moment - OUTLET_SETTLED_WINDOW
        ]
        if not old:
            draw.outlet_steady = False
            return
        lowest = min(reading for _, reading in trail[old[-1] :])
        draw.outlet_steady = value - lowest <= OUTLET_SETTLED_RISE
        if draw.outlet_steady:
            draw.outlet_settled = True

    def _outlet_lowers_hot(self, draw: _MeterDraw, value: float) -> bool:
        """Whether a reading below the hot layer may bring it down.

        Only once the draw has run :data:`OUTLET_LOWER_MIN_L` and the outlet
        has settled (:meth:`_track_outlet_settling`); a reading within
        :data:`METERED_PROBE_DEADBAND` of the hot layer needs only the
        litres.
        """
        if self._hot is None or value >= self._hot:
            return True
        if draw.liters < OUTLET_LOWER_MIN_L:
            return False
        return draw.outlet_steady or value >= self._hot - METERED_PROBE_DEADBAND

    def _anchor_hot(
        self, draw: _MeterDraw, value: float, moment: datetime, params: TankParams
    ) -> None:
        """Set the hot layer at what an immersion outlet probe reads.

        The water leaving is the hot layer: measured. A reading above the
        model always counts (the probe never reads more than the water); one
        below it only when :meth:`_outlet_lowers_hot` allows it.
        """
        if not self._outlet_lowers_hot(draw, value):
            return
        self._hot = self._clamp_temperature(value, params)
        self._hot_source, self._hot_anchored = SOURCE_OUTLET, moment

    def _check_purge(
        self, draw: _MeterDraw, moment: datetime, params: TankParams, *, steady: bool
    ) -> None:
        """End the purge of the pipe when the outlet is steady or the litres
        configured (or the limit) are out."""
        if draw.last_outlet is None or draw.flow_start is None:
            return
        configured = params.outlet_purge_liters
        if configured > 0:
            steady = False
            done = draw.liters >= configured
        else:
            # A steady reading below the comfort temperature may be the
            # pipe's water still (a long pipe): only the litres end the purge.
            steady = (
                steady
                and draw.liters >= PURGE_MIN_LITERS
                and moment - draw.flow_start >= OUTLET_SETTLE
                and draw.last_outlet[1]
                >= params.comfort_min_temperature - OUTLET_SHORTAGE_MARGIN
            )
            done = steady or draw.liters >= self.purge_limit()
        if not done:
            return
        value = draw.last_outlet[1]
        draw.purged = True
        draw.purge_liters = draw.liters
        draw.purge_temperature = value
        draw.purge_steady = steady
        # The litres so far left the tank at this temperature.
        energy = (
            draw.liters
            * WATER_HEAT_CAPACITY_KWH_PER_L_K
            * max(0.0, value - params.mains_temperature)
        )
        self._shift_draw_energy(draw, energy - draw.energy_kwh, params)

    def _shift_draw_energy(
        self, draw: _MeterDraw, energy: float, params: TankParams
    ) -> None:
        """Correct the energy a draw took out of the model by ``energy`` kWh."""
        draw.energy_kwh += energy
        if self._equivalent is None:
            return
        drop = self.capacity_factor(params) * energy / params.heat_capacity
        self._equivalent = self._clamp_temperature(self._equivalent - drop, params)
        if self._strat_probe is not None:
            self._strat_probe.expected += drop

    def _immersion_litres(
        self, draw: _MeterDraw, moment: datetime, liters: float, params: TankParams
    ) -> None:
        """Some litres counted by the meter, with an immersion outlet probe."""
        if not draw.purged:
            self._take_litres(draw, liters, draw.outlet, params)
            self._check_purge(draw, moment, params, steady=False)
            return
        assert draw.last_outlet is not None
        value = draw.last_outlet[1]
        if value < params.comfort_min_temperature - OUTLET_SHORTAGE_MARGIN:
            draw.short_liters += liters
            draw.missing_kwh += (
                liters
                * WATER_HEAT_CAPACITY_KWH_PER_L_K
                * max(0.0, params.shower_temperature - value)
            )
        self._track_comfort(
            draw,
            liters,
            value,
            params,
            params.useful_threshold
            if self.is_stratified(params)
            else params.comfort_min_temperature,
        )
        self._take_litres(draw, liters, value, params)
        draw.measured_liters += liters
        draw.measured_sum += liters * value

    def _add_meter_litres(
        self, draw: _MeterDraw, liters: float, params: TankParams
    ) -> None:
        """Take the energy of some litres out of the model."""
        self._take_litres(draw, liters, draw.outlet, params)

    def _take_litres(
        self, draw: _MeterDraw, liters: float, outlet: float, params: TankParams
    ) -> None:
        """Take the energy of some litres leaving at ``outlet`` out of the model."""
        energy = (
            liters
            * WATER_HEAT_CAPACITY_KWH_PER_L_K
            * max(0.0, outlet - params.mains_temperature)
        )
        draw.liters += liters
        draw.energy_kwh += energy
        if self._cold_liters is not None:
            # As much cold water came in at the bottom.
            self._cold_liters = min(params.volume_l, self._cold_liters + liters)
        if draw.liters >= SHEATH_UNIFORM_MAX_DRAW_L:
            # ... next to the probe in the sheath: it no longer reads the
            # water of the hot layer.
            self._uniform = False
        if self._equivalent is None:
            return
        drop = self.capacity_factor(params) * energy / params.heat_capacity
        self._equivalent = self._clamp_temperature(self._equivalent - drop, params)
        # The probe is expected to fall only part of it (stratification).
        ratio = self.stratification_ratio(draw.outlet)
        self._stratification_offset = max(
            0.0, self._stratification_offset + (1 - ratio) * drop
        )
        if self._strat_probe is not None:
            self._strat_probe.expected += drop

    @staticmethod
    def _track_outlet_fall(
        draw: _MeterDraw, when: datetime, value: float, params: TankParams
    ) -> None:
        """Follow the outlet for k_use: hot first, then a fall below the shower.

        The litres at the fall count only after the outlet stayed at or above
        the shower temperature for :data:`OUTLET_HOT_STABLE` (the pipe's
        standing water is past) and :data:`OUTLET_FALL_READINGS` readings in
        a row are below it.
        """
        if draw.outlet_seen is not None and when <= draw.outlet_seen:
            return
        draw.outlet_seen = when
        if draw.liters_at_shower is not None:
            return
        if value >= params.shower_temperature:
            draw.outlet_below_streak = 0
            if draw.outlet_hot_since is None:
                draw.outlet_hot_since = when
            if when - draw.outlet_hot_since >= OUTLET_HOT_STABLE:
                draw.outlet_hot = True
            return
        draw.outlet_hot_since = None
        if not draw.outlet_hot:
            return
        draw.outlet_below_streak += 1
        if draw.outlet_below_streak == 1:
            draw.outlet_fall_liters = draw.liters
        if draw.outlet_below_streak >= OUTLET_FALL_READINGS:
            draw.liters_at_shower = draw.outlet_fall_liters

    @staticmethod
    def _track_comfort(
        draw: _MeterDraw,
        liters: float,
        outlet: float,
        params: TankParams,
        threshold: float,
    ) -> None:
        """Count the shower litres a draw served above the comfort temperature.

        Settled readings only (the pipe's standing water is past). Water at
        or above ``threshold`` counts, as the prediction counts it (the useful
        threshold of a stratified tank, the comfort temperature of a mixed
        one); the
        draw has fallen when the outlet stays below the comfort temperature
        for :data:`OUTLET_FALL_LITERS` in a row after reaching it; while it is
        still warming the pipe (rising) nothing has fallen.
        """
        if draw.comfort_fell:
            return
        comfort = params.comfort_min_temperature
        span = params.shower_temperature - params.mains_temperature
        peak = draw.outlet_peak
        draw.outlet_peak = outlet if peak is None else max(peak, outlet)
        if outlet >= threshold and span > 0:
            draw.served_liters += liters * (outlet - params.mains_temperature) / span
        if outlet >= comfort:
            draw.below_comfort_liters = 0.0
            return
        if peak is None or peak < comfort:
            return  # never useful yet: not a fall
        if outlet < comfort - OUTLET_SHORTAGE_MARGIN:
            draw.below_comfort_liters += liters
            if draw.below_comfort_liters >= OUTLET_FALL_LITERS:
                draw.comfort_fell = True

    def _learn_outlet_usable(self, draw: _MeterDraw, params: TankParams) -> None:
        """k_use from the water a draw served above the comfort temperature.

        The shower litres served above comfort over the useful litres of the
        profile when the draw started (k_use = 1). If the outlet fell below
        comfort, or never reached it past the pipe's water, that was all: an
        exact sample. Otherwise there was at least that much: a lower bound.
        Not for draws of 1-2 litres (the pipe's water), while heating, across
        a gap of the meter or in a maintenance window, nor when the profile
        held too little to compare.
        """
        if (
            draw.liters < OUTLET_SAMPLE_MIN_L
            or draw.heating
            or draw.estimated
            or self._maintenance
            or draw.start_useful is None
            or draw.start_useful < MIN_USABLE_PREDICTED_L
            or draw.outlet_peak is None
        ):
            return
        comfort = params.comfort_min_temperature - OUTLET_SHORTAGE_MARGIN
        ratio = draw.served_liters / draw.start_useful
        if draw.comfort_fell or draw.outlet_peak < comfort:
            tops = _aligned(self._outlet_usable_samples, self._outlet_usable_tops)
            times = _aligned(self._outlet_usable_samples, self._outlet_usable_times)
            self._outlet_usable_samples.append(
                _clamp(ratio, MIN_USABLE_FACTOR, MAX_USABLE_FACTOR)
            )
            self._outlet_usable_times = [*times, draw.last_flow]
            self._outlet_usable_tops = [*tops, draw.start_top]
            del self._outlet_usable_samples[:-MAX_USABLE_SAMPLES]
            del self._outlet_usable_times[:-MAX_USABLE_SAMPLES]
            del self._outlet_usable_tops[:-MAX_USABLE_SAMPLES]
        elif ratio > MIN_USABLE_FACTOR:
            self._usable_bounds.append(min(ratio, MAX_USABLE_FACTOR))
            del self._usable_bounds[:-MAX_USABLE_BOUNDS]

    def _track_margin(self, event: ConsumptionEvent) -> None:
        """Raise the plan's margin after a shortage, lower it after clean draws.

        Shortages within :data:`SHORTAGE_SESSION` of each other are one
        session (one step). Draws of 1-2 litres (the pipe's water), estimated
        ones and those in a maintenance window or a non valid meter interval
        teach nothing.
        """
        if event.estimated or event.maintenance or event.meter_invalid:
            return
        if self._in_maintenance_span(event):
            # Flagged once this sample is done: it must not teach before.
            return
        if event.liters is not None and event.liters < OUTLET_SAMPLE_MIN_L:
            return
        if event.shortage:
            last = self._last_margin_raise
            if last is None or event.start - last > SHORTAGE_SESSION:
                self._margin_level = min(
                    MAX_SHORTAGE_MARGIN_LEVEL, self._margin_level + 1
                )
            self._last_margin_raise = event.start
            self._clean_uses = 0
            return
        liters = event.liters
        if liters is None:
            span_kwh = WATER_HEAT_CAPACITY_KWH_PER_L_K * 25.0
            liters = event.energy_kwh / span_kwh
        if liters < CLEAN_USE_MIN_L or self._margin_level == 0:
            return
        self._clean_uses += 1
        if self._clean_uses >= CLEAN_USES_TO_LOWER:
            self._margin_level -= 1
            self._clean_uses = 0

    def _learn_outlet_stratification(
        self, draw: _MeterDraw, params: TankParams
    ) -> None:
        """Outlet minus the mean of the model at the end of a large draw.

        A mixed tank delivers its mean (less after the pipe); a stratified
        one keeps delivering the hot layer while the mean falls. Not while
        heating, across a gap of the meter or in a maintenance window, nor
        for draws under :data:`OUTLET_STRATIFICATION_MIN_SHARE` of the volume.
        """
        if (
            draw.outlet_margin is None
            or draw.heating
            or draw.estimated
            or self._maintenance
            or draw.liters < OUTLET_STRATIFICATION_MIN_SHARE * params.volume_l
        ):
            return
        self._outlet_margins.append(draw.outlet_margin)
        self._outlet_margin_times.append(draw.last_flow)
        del self._outlet_margins[:-MAX_OUTLET_STRATIFICATION_SAMPLES]
        del self._outlet_margin_times[:-MAX_OUTLET_STRATIFICATION_SAMPLES]

    def _close_meter_draw(self, now: datetime, params: TankParams) -> None:
        draw = self._meter_draw
        assert draw is not None
        self._meter_draw = None
        measured = draw.flow_start is not None  # with the outlet probe
        immersion = measured and draw.immersion
        extra = self._close_immersion_draw(draw, now, params) if immersion else {}
        minimum = draw.outlet_min if measured else draw.min_probe
        if minimum is None:
            minimum = (
                self._equivalent + self._stratification_offset
                if self._equivalent is not None
                else draw.outlet
            )
        shortage = self._draw_shortage(draw, minimum, params)
        event = ConsumptionEvent(
            start=draw.start,
            end=draw.last_flow,
            energy_kwh=draw.energy_kwh,
            start_temperature=draw.outlet,
            min_temperature=minimum,
            while_heating=draw.heating,
            # With the outlet probe a shortage is real: the water left below
            # the comfort temperature while it flowed.
            shortage=shortage,
            estimated=draw.estimated,
            liters=draw.liters,
            short_liters=draw.short_liters if shortage and measured else None,
            missing_kwh=draw.missing_kwh if shortage and measured else 0.0,
            **extra,
        )
        if draw.discard_reason is not None:
            self._discarded_shortages.append(
                {
                    "time": draw.start.isoformat(),
                    "reason": draw.discard_reason,
                    "liters": round(draw.liters, 1),
                    "short_liters": round(draw.short_liters, 1) if measured else None,
                    "missing_wh": round(draw.missing_kwh * 1000) if measured else None,
                    "min_temperature": round(minimum, 1),
                    "purged": draw.purged if immersion else None,
                }
            )
        self._balance_draw(draw)
        self._consumptions.append(event)
        self._track_margin(event)
        self._last_consumption_end = now
        if measured:
            self._track_accuracy(draw, params)
            self._learn_outlet_usable(draw, params)
            self._learn_outlet_stratification(draw, params)
            self._learn_mixing(draw)
            if (
                draw.settled_outlet is not None
                and self._equivalent is not None
                and not draw.estimated
            ):
                # The water now at the top: what the outlet gave last.
                self._mixing_anchor = (
                    draw.last_flow,
                    draw.settled_outlet,
                    self._equivalent,
                )
        elif event.shortage:
            self._observe_shortage(
                event.start,
                draw.energy_at_comfort
                if draw.energy_at_comfort is not None
                else draw.energy_kwh,
                params,
            )

    def _draw_shortage(
        self, draw: _MeterDraw, minimum: float, params: TankParams
    ) -> bool:
        """Whether a metered draw was a shortage; else why it was not counted.

        Outlet probe: readings below the comfort temperature while the water
        flowed (immersion: past the pipe's purge) and at least
        ``shortage_min_liters`` below it or ``shortage_min_wh`` missing to
        reach the shower temperature. Without one: what the tank probe or the
        model say (:meth:`_is_shortage`) in a draw of at least those litres.
        A candidate that is not counted leaves its reason in the draw.
        """
        measured = draw.flow_start is not None
        enough = (
            draw.short_liters >= params.shortage_min_liters
            or draw.missing_kwh * 1000 >= params.shortage_min_wh
        )
        if measured and draw.immersion:
            if not draw.purged:
                # The pipe's water, whatever it read (22:25 on 10/12: 2 L at
                # 25.9 °C right after a heating, with the tank hot).
                last = draw.last_outlet
                comfort = params.comfort_min_temperature - OUTLET_SHORTAGE_MARGIN
                if last is not None and last[1] < comfort:
                    draw.discard_reason = DISCARD_NOT_PURGED
                return False
            if draw.short_liters <= 0:
                return False
            if not enough:
                draw.discard_reason = DISCARD_BELOW_MINIMUM
            return enough
        if measured:
            if draw.below_comfort < OUTLET_SHORTAGE_READINGS:
                return False
            if not enough:
                draw.discard_reason = DISCARD_BELOW_MINIMUM
            return enough
        if not self._is_shortage(minimum, params):
            return False
        if draw.liters < params.shortage_min_liters:
            draw.discard_reason = DISCARD_BELOW_MINIMUM
            return False
        return True

    def _close_immersion_draw(
        self, draw: _MeterDraw, now: datetime, params: TankParams
    ) -> dict[str, Any]:
        """Reconcile the model with a draw measured by an immersion probe.

        Returns the measured fields of the draw's event. The litres of the
        purge are counted at the steady temperature the outlet reached. The
        energy delivered is that of the litres after the purge, against the
        inlet temperature of this draw when the inlet probe found it steady
        (else the learned mains temperature). And the stored energy is
        corrected: the hottest water of the draw was the top of the tank, so
        the mean before it was at most that, and the mean now at most that
        less what the draw took out. Only if the outlet settled
        (:meth:`_track_outlet_settling`): in a short draw the hottest reading
        is the fitting still warming up, and bounding the mean by it would
        turn the heat that was never missing into litres of cold water.
        """
        if not draw.purged or draw.purge_temperature is None:
            return {}
        stable = max(draw.outlet_peak or draw.purge_temperature, draw.purge_temperature)
        self._shift_draw_energy(
            draw,
            draw.purge_liters
            * WATER_HEAT_CAPACITY_KWH_PER_L_K
            * (stable - draw.purge_temperature),
            params,
        )
        inlet = None
        if (
            self._inlet_draw is not None
            and draw.start - METER_DRAW_END <= self._inlet_draw[0] <= now
        ):
            inlet = self._inlet_draw[1]
        cold = params.mains_temperature if inlet is None else inlet
        measured_kwh = max(
            0.0,
            WATER_HEAT_CAPACITY_KWH_PER_L_K
            * (draw.measured_sum - draw.measured_liters * cold),
        )
        if draw.purge_steady and not self._maintenance and not draw.estimated:
            self._purge_samples.append(draw.purge_liters)
            del self._purge_samples[:-MAX_PURGE_SAMPLES]
        before = self._equivalent
        if before is not None and not draw.heating and not draw.estimated:
            capacity = params.heat_capacity
            bound = stable - self.capacity_factor(params) * draw.energy_kwh / capacity
            skipped = before > bound and not draw.outlet_settled
            if before > bound and draw.outlet_settled:
                self._equivalent = self._clamp_temperature(bound, params)
                self._apply_probe_floor(params)
            assert self._equivalent is not None
            self.last_draw_reconciliation = {
                "time": draw.last_flow.isoformat(),
                "liters": round(draw.liters, 1),
                "outlet_stable_temperature": round(stable, 2),
                "mean_before": round(before, 2),
                "mean_after": round(self._equivalent, 2),
                "correction_kwh": round((self._equivalent - before) * capacity, 3),
                "reconcile_source": SOURCE_OUTLET,
                "outlet_settled": draw.outlet_settled,
            }
            if skipped:
                self.last_draw_reconciliation["skipped_reason"] = (
                    SKIPPED_OUTLET_NOT_SETTLED
                )
        if (
            draw.settled_outlet is not None
            and self._equivalent is not None
            and self._outlet_lowers_hot(draw, draw.settled_outlet)
        ):
            self._hot = self._clamp_temperature(
                max(draw.settled_outlet, self._equivalent), params
            )
        return {
            "energy_measured_kwh": measured_kwh,
            "outlet_stable_temperature": stable,
            "purge_liters": draw.purge_liters,
            "inlet_temperature": inlet,
        }

    def _track_accuracy(self, draw: _MeterDraw, params: TankParams) -> None:
        """Compare the useful litres predicted with what a draw measured.

        The prediction is the litres available when the draw started. If the
        outlet fell below comfort (or never reached it), what the draw served
        was all there was: an exact sample. Otherwise the litres served plus
        those the model holds after the draw (reconciled with it).
        """
        if (
            draw.liters < OUTLET_SAMPLE_MIN_L
            or draw.heating
            or draw.estimated
            or self._maintenance
            or draw.start_liters is None
            or draw.outlet_peak is None
        ):
            return
        comfort = params.comfort_min_temperature - OUTLET_SHORTAGE_MARGIN
        exact = draw.comfort_fell or draw.outlet_peak < comfort
        measured = draw.served_liters
        if not exact:
            if self.thermocline_above_probe(params):
                # What is left is the model's word alone: the cold water has
                # reached the probe in the sheath, which cannot confirm the
                # hot water above it. Comparing the model with itself is not
                # a measurement (17/12: 157 L predicted against 42 L served
                # plus 25 L the model had just written down, "90.5 L off").
                return
            measured += self.liters_now(params) or 0.0
        self._accuracy.append(
            {
                "time": draw.last_flow.isoformat(),
                "predicted_l": round(draw.start_liters, 1),
                "measured_l": round(measured, 1),
                "error_l": round(draw.start_liters - measured, 1),
                "exact": exact,
                "top": None if draw.start_top is None else round(draw.start_top, 1),
            }
        )

    def _learn_stratification(
        self, now: datetime, ambient: float, params: TankParams
    ) -> None:
        """Compare the probe drop with the metered draws, once settled.

        The ratio of the observed drop (losses removed) to the drop of a
        mixed tank says how much of the cold water reaches the probe. Only
        drops the probe can resolve are used (``MIN_STRATIFICATION_DROP``).
        """
        probe = self._strat_probe
        if probe is None or self._meter_draw is not None or self._probe is None:
            return
        end = self._last_consumption_end
        if end is None or now - end < STRATIFICATION_SETTLE:
            return
        self._strat_probe = None
        if probe.heating or probe.expected < MIN_STRATIFICATION_DROP:
            return
        hours = (now - probe.start_time).total_seconds() / 3600
        mean = (probe.start_probe + self._probe) / 2
        loss = self._ua * (mean - ambient) * hours / (params.heat_capacity * 1000)
        observed = probe.start_probe - self._probe - loss
        ratio = _clamp(
            observed / probe.expected,
            MIN_STRATIFICATION_RATIO,
            MAX_STRATIFICATION_RATIO,
        )
        self._stratification.append((probe.start_probe, ratio))
        self._stratification_times.append(now)
        del self._stratification[:-MAX_STRATIFICATION_SAMPLES]
        del self._stratification_times[:-MAX_STRATIFICATION_SAMPLES]

    # ------------------------------------------------------------------
    # Energy reconciliation
    # ------------------------------------------------------------------

    def _track_anchor(
        self,
        sample: TankSample,
        heat: float,
        elapsed: timedelta,
        ambient: float,
        params: TankParams,
    ) -> None:
        """Balance the energy between settled states after heatings."""
        assert sample.power is not None
        assert self._probe is not None
        assert self._equivalent is not None
        now = sample.timestamp
        anchor = self._anchor
        if anchor is not None:
            anchor.heat_kwh += heat
            hours = elapsed.total_seconds() / 3600
            anchor.loss_kwh += self._ua * (self._equivalent - ambient) * hours / 1000

        tracker = self._heater
        settled = (
            tracker.state is HeaterState.IDLE
            and sample.power <= params.power_threshold_w
            and tracker.last_heating_end is not None
            and now - tracker.last_heating_end >= POST_HEATING
            and self._event is None
            and self._meter_draw is None
        )
        if not settled:
            return
        if anchor is None:
            self._anchor = _Anchor(now, self._probe)
            return
        if anchor.heat_kwh < MIN_RECONCILE_HEAT_KWH:
            return  # no real heating since the anchor: keep balancing from it
        self._reconcile(anchor, now, params)
        self._anchor = _Anchor(now, self._probe)

    def _reconcile(self, anchor: _Anchor, now: datetime, params: TankParams) -> None:
        """Scale the draws since the anchor to the energy really drawn.

        With the probe at the top, a draw is seen late and too small when
        the cold water stays at the bottom; the next heating mixes the tank
        and reveals the energy that is really missing.
        """
        assert self._probe is not None
        capacity = params.heat_capacity
        k_cap = self.capacity_factor(params)
        interval = [
            index
            for index, event in enumerate(self._consumptions)
            if anchor.time <= event.start < now
        ]
        # Metered draws are measured, not estimated: they are never scaled,
        # and the rest of the balance is what the estimated ones drew.
        metered = sum(
            self._consumptions[index].energy_kwh
            for index in interval
            if self._consumptions[index].metered
        )
        indexes = [index for index in interval if not self._consumptions[index].metered]
        measured = sum(self._consumptions[index].energy_kwh for index in indexes)
        drawn_at_probe = (
            k_cap * anchor.heat_kwh
            - anchor.loss_kwh
            - capacity * (self._probe - anchor.probe)
        )
        actual = max(0.0, drawn_at_probe / k_cap - metered)
        factor = None
        if measured >= MIN_RECONCILE_DRAWS_KWH:
            factor = _clamp(
                actual / measured, MIN_RECONCILE_FACTOR, MAX_RECONCILE_FACTOR
            )
            for index in indexes:
                event = self._consumptions[index]
                self._consumptions[index] = replace(
                    event, energy_kwh=event.energy_kwh * factor, reconciled=factor
                )
        self._learn_usable(anchor, factor if factor is not None else 1.0, now)
        self._reconciliations.append(
            Reconciliation(
                start=anchor.time,
                end=now,
                heat_kwh=anchor.heat_kwh,
                loss_kwh=anchor.loss_kwh,
                measured_kwh=measured,
                actual_kwh=actual,
                factor=factor,
            )
        )

    def _learn_usable(self, anchor: _Anchor, factor: float, now: datetime) -> None:
        """Learn k_use from the shortages of a reconciled interval."""
        pending, self._pending_usable = self._pending_usable, []
        for item in pending:
            if item.anchor_time != anchor.time:
                continue  # older interval (e.g. before a restart): dropped
            span = item.shower - item.mains
            if span <= 0:
                continue
            predicted = item.volume_l * (item.anchor_probe - item.comfort) / span
            if predicted < MIN_USABLE_PREDICTED_L:
                continue
            drawn_kwh = (
                item.energy_before_kwh + item.energy_until_comfort_kwh
            ) * factor
            drawn_l = drawn_kwh / (WATER_HEAT_CAPACITY_KWH_PER_L_K * span)
            self._usable_samples.append(
                _clamp(drawn_l / predicted, MIN_USABLE_FACTOR, MAX_USABLE_FACTOR)
            )
            del self._usable_samples[:-MAX_USABLE_SAMPLES]
            self._usable_times.append(now)
            del self._usable_times[:-MAX_USABLE_SAMPLES]

    # ------------------------------------------------------------------
    # Effective capacity learning
    # ------------------------------------------------------------------

    def _track_capacity_episode(
        self,
        sample: TankSample,
        heat: float,
        elapsed: timedelta,
        ambient: float,
        params: TankParams,
    ) -> None:
        """Compare heating energy with the probe rise (episodes without draws)."""
        assert sample.power is not None
        assert self._probe is not None
        heating = sample.power > params.power_threshold_w
        episode = self._episode
        if episode is None:
            if heating and self._event is None and self._meter_draw is None:
                self._episode = _CapacityEpisode(start_probe=self._probe)
                self._episode.energy_kwh += heat
            return

        episode.energy_kwh += heat
        episode.probe_sum += self._probe
        episode.ambient_sum += ambient
        episode.samples += 1
        episode.hours += elapsed.total_seconds() / 3600
        if self._event is not None or self._meter_draw is not None:
            episode.draw_seen = True

        tracker = self._heater
        if heating or tracker.last_heating_end is None:
            return
        if sample.timestamp - tracker.last_heating_end < CAPACITY_SETTLE:
            return

        self._episode = None
        rise = self._probe - episode.start_probe
        if (
            episode.draw_seen
            or episode.energy_kwh < MIN_CAPACITY_EPISODE_KWH
            or rise < MIN_CAPACITY_EPISODE_RISE
            or episode.samples == 0
        ):
            return
        capacity = params.heat_capacity
        mean_excess = (episode.probe_sum - episode.ambient_sum) / episode.samples
        loss_kwh = self._ua * mean_excess * episode.hours / 1000
        observed = (capacity * rise + loss_kwh) / episode.energy_kwh
        self._capacity_samples.append(
            _clamp(observed, MIN_CAPACITY_FACTOR, MAX_CAPACITY_FACTOR)
        )
        del self._capacity_samples[:-MAX_CAPACITY_SAMPLES]

    # ------------------------------------------------------------------
    # Loss learning
    # ------------------------------------------------------------------

    def _learn_losses(
        self,
        sample: TankSample,
        now: datetime,
        heating_window: bool,
        ambient: float,
        params: TankParams,
    ) -> None:
        assert sample.temperature is not None
        window = self._loss
        settle_refs = [
            ref
            for ref in (
                self._quiet_since,
                self._heater.last_heating_end,
                self._last_consumption_end,
                self._last_meter_activity,
            )
            if ref is not None
        ]
        quiet = (
            not heating_window
            and self._event is None
            and self._meter_draw is None
            and all(now - ref >= LOSS_SETTLE for ref in settle_refs)
        )
        if quiet:
            window.points.append((now, sample.temperature))
            window.ambient_sum += ambient
            window.ambients.append(ambient)
            if now - window.points[0][0] < LOSS_MAX_WINDOW:
                return
        if not quiet and self._event is not None and window.points:
            # A draw ended the window. It was detected late (the slow draw
            # detector looks an hour back): its beginning is still in the
            # window and would look like losses. Drop that part.
            limit = self._event.start - SLOW_WINDOW
            kept = [
                index for index, point in enumerate(window.points) if point[0] < limit
            ]
            window.points = window.points[: len(kept)]
            window.ambients = window.ambients[: len(kept)]
            window.ambient_sum = sum(window.ambients)
        span = window.points[-1][0] - window.points[0][0] if window.points else None
        if span is not None and span >= LOSS_MIN_WINDOW:
            self._fit_loss_window(window, params)
        elif span is not None and span >= LOSS_SHORT_REPORT:
            self._reject_loss_window(window, "short")
        self._loss = _LossWindow()

    def _reject_loss_window(
        self,
        window: _LossWindow,
        reason: str,
        *,
        slope: float | None = None,
        excess: float | None = None,
    ) -> None:
        """Count a rest window not used for the losses, and remember the last."""
        self._loss_rejections[reason] = self._loss_rejections.get(reason, 0) + 1
        start, end = window.points[0][0], window.points[-1][0]
        self._last_loss_rejection = {
            "reason": reason,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "hours": round((end - start).total_seconds() / 3600, 2),
            "slope_k_per_h": None if slope is None else round(slope, 3),
            "excess": None if excess is None else round(excess, 1),
        }

    @property
    def loss_rejections(self) -> dict[str, int]:
        """Rest windows not used for the losses, by reason."""
        return dict(self._loss_rejections)

    @property
    def last_loss_rejection(self) -> dict[str, Any] | None:
        """The last rest window not used for the losses, and why."""
        return (
            None
            if self._last_loss_rejection is None
            else dict(self._last_loss_rejection)
        )

    def _fit_loss_window(self, window: _LossWindow, params: TankParams) -> None:
        """Update UA by recursive least squares with one rest window."""
        points = window.points
        start = points[0][0]
        xy = [((t - start).total_seconds() / 3600, value) for t, value in points]
        slope, intercept = theil_sen(xy)
        mean_temperature = sum(value for _, value in xy) / len(xy)
        excess = mean_temperature - window.ambient_sum / len(points)
        scatter = median(abs(y - (intercept + slope * x)) for x, y in xy)
        reason = (
            "rising"
            if slope >= 0
            else "low_excess"
            if excess < MIN_LOSS_EXCESS
            else "scatter"
            if scatter > MAX_LOSS_SCATTER
            else None
        )
        if reason is not None:
            self._reject_loss_window(window, reason, slope=slope, excess=excess)
            return
        observed_w = -slope * params.heat_capacity * 1000  # W
        if self._loss_windows >= MIN_LOSS_WINDOWS:
            low, high = LOSS_PLAUSIBLE_RATIO
            if not low * self._ua <= observed_w / excess <= high * self._ua:
                self._loss_rejected += 1
                self._reject_loss_window(
                    window, "implausible", slope=slope, excess=excess
                )
                return
        if not self._balance_is_main(params):
            self._rls_update(observed_w, excess)
        self._loss_windows += 1
        self._loss_times.append(points[-1][0])
        del self._loss_times[:-MAX_LOSS_TIMES]

    def _rls_update(self, observed_w: float, excess: float) -> None:
        """Move UA by recursive least squares towards ``observed_w / excess``."""
        covariance = self._ua_covariance
        gain = covariance * excess / (RLS_FORGETTING + excess * covariance * excess)
        self._ua = _clamp(
            self._ua + gain * (observed_w - excess * self._ua), MIN_UA, MAX_UA
        )
        self._ua_covariance = min(
            (1 - gain * excess) * covariance / RLS_FORGETTING,
            RLS_INITIAL_COVARIANCE,
        )

    # ------------------------------------------------------------------
    # Loss learning by energy balance between cut-offs
    # ------------------------------------------------------------------

    @property
    def loss_evidence(self) -> int:
        """Rest windows plus balance samples behind UA."""
        return self._loss_windows + len(self._balance_samples)

    @property
    def losses_learned(self) -> bool:
        """Enough rest windows, or a balance between cut-offs (worth more)."""
        return (
            self._loss_windows >= MIN_LOSS_WINDOWS
            or len(self._balance_samples) >= MIN_BALANCE_SAMPLES
        )

    def _apply_balance(self, params: TankParams) -> None:
        """With the probe in the sheath, UA is the median of the balances.

        Applied at every sample, so a model restored or merged by a history
        import (0.16.0 kept the running rest-window UA, 0.746 W/K, beside an
        imported balance of 0.987) follows its balance samples at once.
        """
        if self._balance_is_main(params):
            self._ua = _clamp(
                median(item["ua_w_per_k"] for item in self._balance_samples),
                MIN_UA,
                MAX_UA,
            )

    @property
    def balance_samples(self) -> list[dict[str, Any]]:
        """UA samples by energy balance between cut-offs, oldest first."""
        return [dict(item) for item in self._balance_samples]

    @property
    def balance_rejections(self) -> dict[str, int]:
        """Intervals between cut-offs not used for UA, by reason."""
        return dict(self._balance_rejections)

    @property
    def last_balance_rejection(self) -> dict[str, Any] | None:
        """The last interval between cut-offs not used for UA, and why."""
        return (
            None
            if self._last_balance_rejection is None
            else dict(self._last_balance_rejection)
        )

    @property
    def balance_in_progress(self) -> dict[str, Any] | None:
        """The interval since the last cut-off (None before the first one)."""
        window = self._balance
        if window is None:
            return None
        return {
            "start": window.start.isoformat(),
            "hours": round((window.last_time - window.start).total_seconds() / 3600, 2),
            "heater_kwh": round(window.last_heater_kwh - window.heater_kwh, 3),
            "draws_kwh": round(window.draws_kwh, 3),
            "liters": round(window.liters, 1),
            "unmeasured_liters": round(window.unmeasured_liters, 1),
            "invalid": window.invalid,
        }

    def _balance_is_main(self, params: TankParams) -> bool:
        """With the probe in the sheath, the balance decides UA once there are
        enough samples (the rest windows are then only counted)."""
        return (
            not params.probe_at_top
            and len(self._balance_samples) >= MIN_BALANCE_SAMPLES
        )

    def _balance_invalidate(self, reason: str) -> None:
        if self._balance is not None and self._balance.invalid is None:
            self._balance.invalid = reason

    def _balance_tick(self, sample: TankSample, params: TankParams) -> None:
        """Account one valid sample of the interval since the last cut-off."""
        window = self._balance
        if window is None or self._equivalent is None:
            return
        now = sample.timestamp
        if sample.energy is None or sample.energy < window.last_heater_kwh:
            self._balance_invalidate("energy")
        else:
            window.last_heater_kwh = sample.energy
        if self._maintenance or sample.maintenance:
            self._balance_invalidate("maintenance")
        if self.meter_invalid_at(now):
            self._balance_invalidate("meter_invalid")
        elif self.meter_check.suspect:
            self._balance_invalidate("meter_suspect")
        elif not sample.meter_configured:
            self._balance_invalidate("no_meter")
        elif not self._outlet_configured:
            # Its readings must be corrected: 10 °C low on 1/12.
            self._balance_invalidate(
                "outlet_uncalibrated" if self._outlet_present else "no_outlet"
            )
        hours = (now - window.last_time).total_seconds() / 3600
        if hours > 0:
            excess = self._equivalent - self._ambient(sample, params)
            window.kelvin_hours += excess * hours
            window.last_time = now

    def _balance_draw(self, draw: _MeterDraw) -> None:
        """A metered draw of the interval: its energy leaves the tank."""
        window = self._balance
        if window is None:
            return
        window.draws_kwh += draw.energy_kwh
        window.liters += draw.liters
        if draw.estimated:
            self._balance_invalidate("estimated")
        elif self._outlet_configured and draw.settled_outlet is None:
            # No outlet reading while the water flowed: the litres were
            # counted at the model's temperature.
            window.unmeasured_liters += draw.liters
            window.unmeasured_squares += draw.liters**2

    def _balance_cutoff(self, now: datetime, params: TankParams) -> None:
        """A cut-off: close the interval since the previous one, open the next."""
        assert self._equivalent is not None
        stored = params.heat_capacity * (self._equivalent - params.mains_temperature)
        if self._balance is not None:
            self._close_balance(self._balance, now, stored, params)
        heater = self._last_energy
        self._balance = (
            None
            if heater is None
            else _BalanceWindow(
                start=now,
                stored_kwh=stored,
                heater_kwh=heater,
                last_time=now,
                last_heater_kwh=heater,
            )
        )

    def _close_balance(
        self,
        window: _BalanceWindow,
        now: datetime,
        stored: float,
        params: TankParams,
    ) -> None:
        heater = self._last_energy
        if heater is None or heater < window.last_heater_kwh:
            self._balance_invalidate("energy")
        else:
            window.last_heater_kwh = heater
        if any(
            window.start <= start <= now or window.start <= end <= now
            for start, end in self._meter_invalid
        ):
            self._balance_invalidate("meter_invalid")
        if any(
            check.result == "suspect" and window.start <= check.time <= now
            for check in self.meter_check.checks
        ):
            self._balance_invalidate("meter_suspect")
        hours = (now - window.start).total_seconds() / 3600
        heat = window.last_heater_kwh - window.heater_kwh
        delta_stored = stored - window.stored_kwh
        losses = heat - window.draws_kwh - delta_stored
        details: dict[str, Any] = {
            "start": window.start.isoformat(),
            "end": now.isoformat(),
            "hours": round(hours, 2),
            "heater_kwh": round(heat, 3),
            "draws_kwh": round(window.draws_kwh, 3),
            "liters": round(window.liters, 1),
            "delta_stored_kwh": round(delta_stored, 3),
            "losses_kwh": round(losses, 3),
            "kelvin_hours": round(window.kelvin_hours, 1),
        }
        details["unmeasured_liters"] = round(window.unmeasured_liters, 1)
        uncertainty = None
        if window.kelvin_hours > 0:
            per_kelvin = WATER_HEAT_CAPACITY_KWH_PER_L_K * 1000 / window.kelvin_hours
            random = (
                BALANCE_UNMEASURED_RANDOM_ERROR
                * math.sqrt(window.unmeasured_squares)
                * per_kelvin
            )
            systematic = (
                BALANCE_UNMEASURED_SYSTEMATIC_ERROR
                * window.unmeasured_liters
                * per_kelvin
            )
            uncertainty = math.hypot(random, systematic)
            details["ua_uncertainty_random"] = round(random, 3)
            details["ua_uncertainty_systematic"] = round(systematic, 3)
        details["ua_uncertainty_w_per_k"] = (
            None if uncertainty is None else round(uncertainty, 3)
        )
        reason = window.invalid
        if reason is None and (
            window.unmeasured_liters
            > BALANCE_MAX_UNMEASURED_SHARE * max(window.liters, 1.0)
            or (uncertainty is not None and uncertainty > BALANCE_MAX_UA_UNCERTAINTY)
        ):
            reason = "no_outlet"
        if reason is None and now - window.start < BALANCE_MIN_DURATION:
            reason = "short"
        ua = losses * 1000 / window.kelvin_hours if window.kelvin_hours > 0 else None
        details["ua_w_per_k"] = None if ua is None else round(ua, 3)
        if reason is None and (ua is None or not MIN_UA <= ua <= MAX_UA):
            reason = "implausible"
        if reason is not None:
            self._balance_rejections[reason] = (
                self._balance_rejections.get(reason, 0) + 1
            )
            self._last_balance_rejection = {"reason": reason, **details}
            return
        assert ua is not None
        self._balance_samples.append(details)
        del self._balance_samples[:-MAX_BALANCE_SAMPLES]
        if self._balance_is_main(params):
            self._apply_balance(params)
        else:
            # Combined with the rest windows: one more observation of the
            # mean loss power at the mean excess of the interval.
            self._rls_update(losses * 1000 / hours, window.kelvin_hours / hours)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _reset_runtime(self, now: datetime) -> None:
        self._heater = _HeaterTracker()
        self._history.clear()
        self._residuals.clear()
        self._event = None
        self._episode = None
        self._anchor = None
        self._pending_usable = []
        self._filter.tau_s = FILTER_TAU_S
        self._loss = _LossWindow()
        self._quiet_since = now

    def _state(
        self, now: datetime, params: TankParams, *, available: bool
    ) -> TankState:
        cutoff = self.cutoff_temperature(params)
        equivalent = self._equivalent if available else None
        stored = useful = charge = liters = theoretical = outlet = None
        stratified, basis = self.stratification_basis(params)
        floor = self.useful_floor_temperature(params)
        if equivalent is not None:
            capacity = params.heat_capacity
            mains = params.mains_temperature
            stored = max(0.0, capacity * (equivalent - mains))
            share = self.usable_factor_for(params) if stratified else 1.0
            k_now = self.usable_factor_now(params)
            span = params.shower_temperature - mains
            if stratified:
                # The layers above the comfort temperature (0.16.4), times
                # k_use: a tepid tank holds little or nothing, a full one as
                # much as the energy above the mains water.
                raw = self.raw_useful_liters(params) or 0.0
                useful = (
                    k_now * raw * WATER_HEAT_CAPACITY_KWH_PER_L_K * span
                    if span > 0
                    else 0.0
                )
            else:
                useful = max(0.0, share * capacity * (equivalent - floor))
            full_useful = share * capacity * (self.full_temperature(params) - floor)
            measured = self._outlet_measured
            if (
                measured is not None
                and self._meter_draw is not None
                and now - measured[0] <= OUTLET_FRESH
            ):
                # Drawing, with an outlet probe: what it measures.
                outlet = measured[1]
            elif params.probe_at_top:
                # The probe sees the hot layer; the model is the mean.
                outlet = self._clamp_temperature(
                    equivalent + self._stratification_offset, params
                )
            else:
                outlet = max(equivalent, self._hot or equivalent)
            charge = (
                _clamp(100 * useful / full_useful, 0.0, 100.0)
                if full_useful > 0
                else 0.0
            )
            if span > 0:
                theoretical = max(0.0, params.volume_l * (equivalent - mains) / span)
                if stratified:
                    liters = k_now * (self.raw_useful_liters(params) or 0.0)
                else:
                    liters = max(
                        0.0,
                        self.usable_factor_for(params)
                        * params.volume_l
                        * (equivalent - floor)
                        / span,
                    )
            else:
                theoretical = liters = 0.0
        # The same heat as litres of hot water as they leave the tank.
        hot_liters = None
        top = self.top_temperature(params) if equivalent is not None else None
        if liters is not None and top is not None:
            mains = params.mains_temperature
            hot_liters = (
                min(
                    params.volume_l,
                    liters * (params.shower_temperature - mains) / (top - mains),
                )
                if top > max(mains, params.comfort_min_temperature)
                else 0.0
            )
        accuracy = self.accuracy()
        layers = self.layers(params) if equivalent is not None else None
        return TankState(
            timestamp=now,
            available=available and equivalent is not None,
            status=self.status(),
            heater_state=self._heater.state,
            drawing=self._event is not None or self._meter_draw is not None,
            probe_temperature=self._probe if available else None,
            equivalent_temperature=equivalent,
            mains_temperature=params.mains_temperature,
            stored_energy_kwh=stored,
            useful_energy_kwh=useful,
            charge_percent=charge,
            liters_available=liters,
            liters_theoretical=theoretical,
            cutoff_temperature=cutoff,
            cutoff_samples=tuple(self._cutoff_samples),
            ua_w_per_k=self._ua,
            loss_windows=self._loss_windows,
            capacity_factor=self.capacity_factor(params),
            capacity_samples=len(self._capacity_samples),
            usable_factor=self.usable_factor_for(params),
            usable_samples=self.usable_samples,
            heater_power_w=self.heater_power(params),
            calibration_count=self._calibration_count,
            last_calibration=self._last_calibration,
            last_consumption=self._consumptions[-1] if self._consumptions else None,
            status_reason=self.status_reason(),
            uncertain_since=self._uncertain_since if self._uncertain else None,
            heater_power_samples=self._heater_power_samples,
            stratification_ratio=self.stratification_ratio(
                self._probe if available else None
            ),
            stratification_samples=len(self._stratification),
            stratified=stratified,
            # Below the comfort temperature no water is useful (0.16.4: the
            # stratified tank counts its layers above it, not the energy
            # above the mains water).
            useful_floor_temperature=params.useful_threshold if stratified else floor,
            top_temperature=self.top_temperature(params) if available else None,
            margin_liters=self.margin_liters,
            margin_temperature=self.margin_temperature,
            usable_bounds=len(self._usable_bounds),
            mixing_tau_hours=self.mixing_tau_hours,
            mixing_samples=len(self._mixing_samples),
            stratification_basis=basis,
            outlet_stratification_margin=self.outlet_stratification_margin(),
            outlet_stratification_samples=len(self._outlet_margins),
            outlet_temperature=outlet,
            last_cutoff=self.last_cutoff,
            heating_peak=self._heating_peak,
            temperature_ceiling=self.temperature_ceiling(params),
            profile=self.profile(params) if equivalent is not None else None,
            full_temperature=self.full_temperature(params),
            probe_offset=self.probe_offset(params),
            usable_curve=self.usable_curve(params) if stratified else (),
            usable_factor_now=k_now if equivalent is not None else None,
            hot_liters=hot_liters,
            accuracy_error_liters=accuracy["error_l"] if accuracy else None,
            accuracy_error_percent=accuracy["error_percent"] if accuracy else None,
            accuracy_bias_liters=accuracy["bias_l"] if accuracy else None,
            accuracy_samples=accuracy["samples"] if accuracy else 0,
            purge_liters=self.purge_liters,
            discarded_shortages=len(self._discarded_shortages),
            thermocline_liters=layers[1] if layers is not None else None,
            hot_layer_temperature=layers[0] if layers is not None else None,
            reconcile_source=self.reconcile_source if layers is not None else None,
            lower_layer_temperature=layers[2] if layers is not None else None,
            usable_curve_measured=(
                self.usable_curve(params, measured=True)
                if stratified and layers is not None
                else ()
            ),
            hot_measured_hours=self._hot_measured_hours(),
        )


def _same_cutoff(
    first: tuple[datetime | None, float], second: tuple[datetime | None, float]
) -> bool:
    """Whether two cut-off samples are the same one.

    By time when both have one (a history import recomputes the value of a
    cut-off it finds again: the first one, the imported, wins); by value
    alone (within CUTOFF_SAME_MARGIN) when one was saved without its time.
    """
    if first[0] is None or second[0] is None:
        return abs(first[1] - second[1]) <= CUTOFF_SAME_MARGIN
    return abs((first[0] - second[0]).total_seconds()) <= CUTOFF_SAME_SECONDS


def _union_cutoffs(
    first: list[tuple[datetime | None, float]],
    second: list[tuple[datetime | None, float]],
) -> list[tuple[datetime | None, float]]:
    """Both lists of cut-off samples without duplicates, oldest first.

    Samples without a time are older than any with one (saved before 0.12.3).
    """
    result = list(first)
    for sample in second:
        if not any(_same_cutoff(sample, kept) for kept in result):
            result.append(sample)
    oldest = datetime.min.replace(tzinfo=UTC)
    return sorted(
        result, key=lambda sample: (sample[0] is not None, sample[0] or oldest)
    )


def _aligned(samples: list, times: list) -> list:
    """The time of each sample, oldest first (None: not known).

    The times may be longer (samples cleared since) or shorter (samples
    saved before their times were): the newest times go with the newest
    samples.
    """
    count = len(samples)
    times = list(times)[-count:] if count else []
    return [None] * (count - len(times)) + times


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _optional(value: Any) -> float | None:
    return None if value is None else float(value)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _from_iso(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value is not None else None
