<p align="center">
  <img src="images/banner.png" alt="TankWise" width="100%">
</p>

# TankWise

[![Validate](https://github.com/horizonteroot/ha-tankwise/actions/workflows/validate.yml/badge.svg)](https://github.com/horizonteroot/ha-tankwise/actions/workflows/validate.yml)
[![Tests](https://github.com/horizonteroot/ha-tankwise/actions/workflows/tests.yml/badge.svg)](https://github.com/horizonteroot/ha-tankwise/actions/workflows/tests.yml)

TankWise is a Home Assistant integration that takes full control of an
electric storage water heater driven by a power regulator (for example a
FreeDS PWM diverter). It decides **when and how much to heat** so there is
always hot water when the household needs it, at the lowest cost (PVPC
purchase price plus the value of the solar surplus).

## Project status

TankWise is in daily use. It learns the tank and the household's usage,
computes the heating plan and, in the auto, eco, comfort and holiday modes,
controls the water heater with its safeties. It starts in **shadow mode**: it
publishes the plan without acting. The [migration guide](docs/migration.md)
explains how to move from your automations to auto.

> **Coming from 0.33.x or earlier?** 0.34.0 is **not** installed as a normal
> update. The internal identifier of TankWise changed from `tankwise` to
> `tankwise_heater`: the old TankWise has to be deleted, uninstalled and
> installed again. Update to 0.33.5 first and follow
> [Moving to TankWise 0.34.0](docs/domain-change.md): deleting TankWise from
> 0.33.4 or earlier loses the settings and everything learned. The entity IDs
> (`sensor.tankwise_*`…) and the card (`custom:tankwise-card`) do not change;
> the actions are now `tankwise_heater.*` and the events `tankwise_heater_*`.

## Installation

<!-- ha-marketplace:exclude-start -->

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=horizonteroot&repository=ha-tankwise&category=integration)

The button opens TankWise in the
[Marketplace](https://www.home-assistant.io/integrations/marketplace/), which
is built into Home Assistant since 2026.11. TankWise is not in the Marketplace
catalog yet: until it is, it is added from its link, and that needs a GitHub
account connected to the Marketplace. By hand:

1. Go to **Settings → Marketplace** and select **Add from link** (top right).
2. Enter `https://github.com/horizonteroot/ha-tankwise` and select **Add**. The
   Marketplace asks you to connect a GitHub account if you have not done it yet.
3. Open **TankWise** in the list, select **Install** and restart Home Assistant
   if it asks you to.
4. Go to **Settings → Devices & services → Add integration → TankWise**, or
   use this button:

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=tankwise_heater)

On Home Assistant earlier than 2026.11, add the same address in HACS as a
custom repository of type **Integration**.

<!-- ha-marketplace:exclude-end -->

The [Lovelace card](#lovelace-card) comes with the integration: there is
nothing else to install and no resource to add.

## Configuration

Everything is configured from the UI; nothing goes into `configuration.yaml`
and no entity ID is fixed in the code.

**Required inputs**

- Tank temperature probe (°C or °F). Say where it is in **Options → Parameters → Probe position**: at the top of the tank (it sees the water leaving), or in the thermostat's sheath, low in the tank next to the element (common in DIY installations: a thermocouple slid into the sheath). In the sheath the probe stays hot during the first litres of a draw and then falls quickly when the cold front reaches it, long before the hot water at the top runs out. It still bounds the model: the mean is never taken below the *Volume below the probe* (30 %) at the mains temperature and the rest at the probe's.
- Water heater power (W or kW).
- Electricity purchase price (e.g. PVPC).
- **What switches the water heater** (regulator by default), and its entities:

  | Actuator | Entities | What TankWise does |
  |----------|----------|--------------------|
  | Regulator (solar diverter) with manual mode | *Regulator manual mode* (the switch that makes it heat at full power, e.g. the FreeDS manual mode) and *Water heater power switch* (it must always stay on), both required | Manual mode on to heat from the grid, automatic for the surplus; the power switch is only opened as a last resort (see [Control and safeties](#control-and-safeties)) |
  | On/off plug or relay | *Water heater plug or relay*, required. The power switch is optional: leave it empty unless a separate switch feeds the plug | Plug on to heat, off when done, with the same safeties. No solar surplus is expected: without a regulator nothing sends it to the element |
  | None (watch only) | None | Sends no orders in any mode and a boost is refused: it watches, learns and plans only |

  The actuator is chosen when TankWise is added and changed later in
  **Options → What switches the water heater**; the regulator entities are
  changed with **Reconfigure**. Installations from before 0.21 are regulators
  and keep working as they did.

**Recommended and optional inputs**

- Water heater energy (kWh or Wh, `total_increasing` or `total`).
  Recommended; without it the power is integrated.
- Regulator output (%), e.g. the FreeDS PWM output.
- Entity that tells whether the regulator is master of the water heater.
- Home occupied: while it is off the home is away (see
  [Home away](#home-away)).
- Grid injection price, grid import and export energy, current export power.
- Solar production forecast: one or more Forecast.Solar, Solcast or
  Open-Meteo Solar Forecast entries (summed).
- Solar production power (W or kW): the real power of the panels now. With
  it the forecast of the rest of the day follows what the panels really give
  (see [Solar forecast correction and grid
  allowance](#solar-forecast-correction-and-grid-allowance)).
- Regulator grid target: the number with the grid power the regulator aims at
  in automatic mode (W, positive when importing; a diverter usually has it
  at 0 or a few watts of export). With it a planned grid heating in hours
  with sun runs on a grid allowance, not in manual mode at full power.
- Reserved surplus (SolarSplit): the surplus that loads ahead of the water
  heater take, so the plan does not count on sun the heater will not get (see
  [Coordination with other loads](#solar-surplus-and-anti-legionella)).
- Regulator output switch (e.g. FreeDS "PWM enabled"), to sell the surplus.
- Regulator health: its mode (with the modes that heat, Auto and Manual by
  default), its uptime and its last restart reason. A power drop while the
  regulator is unavailable, restarting, in another mode or at 0 % is then not
  taken as a thermostat cut-off.
- Ambient temperature where the tank is.
- Workday sensor (Workday integration): holidays are learned apart and
  appointments can be set for workdays or holidays.
- Hot water meter at the outlet of the tank: cumulative volume (L or m³;
  `total_increasing`, `total` or no state class, as pulse counters publish
  it) and, optionally, its flow rate. With it the draws are measured in
  litres instead of estimated from the probe (see below).
- Hot water outlet temperature (with the meter). A probe on the brass of the
  outlet reads less than the water (it loses heat to the room): it is
  calibrated first, after each thermostat cut-off, with the first long draw
  (10 L or more, no heating since the cut-off), as
  `reading − T_room = gain · (T_water − T_room)`. Until two such draws agree
  it is not used (the draws, the stratification, k_use and the shortages
  work as without it); then every reading is corrected. The gain is in the
  attributes of the estimated outlet temperature and in the diagnostics.
  When the probe is moved or replaced, press *Reset outlet probe
  calibration* (or call `tankwise_heater.reset_outlet_calibration`); an immersion
  probe can be declared there, calibrated at once with a gain of 1.0.
  A probe on the hot water
  pipe at the tank outlet, e.g. a DS18B20 read every 5 s. Every reading is
  used, not only the minute samples:
  - the energy of each litre is `litres · 0.001163 · (T_outlet − T_mains)`,
    at the reading of that moment; the first 15 s of a draw (the water
    standing in the pipe) are skipped;
  - `k_use` is learned from the shower litres each draw served above the
    useful threshold, against the useful litres the model held when it
    started: a shortage gives the exact value, a draw that did not run out a
    lower bound (draws of 1-2 L and draws while heating teach nothing);
  - a shortage is real: the outlet below the comfort temperature (by 0.5 °C,
    three readings) while the water flows; the cooling pipe after a draw
    does not count;
  - the outlet temperature published is the measured one during draws, and
    the hot layer of the model takes the measured value instead of assuming
    the last full charge.
- Cold water inlet temperature sensor: a sensor in the cistern or on the cold
  water inlet pipe of the tank (for example a DS18B20 strapped to the pipe
  just before the connection). It replaces the regional table (the mains
  water number, set by hand, still wins). Say where it is in *Cold water
  sensor location*:
  - **In the cistern**: its readings are averaged slowly (1 h).
  - **On the inlet pipe**: at rest the pipe does not read the mains water,
    it takes the temperature of the room and of the heat rising from the
    tank (17–21 °C on a December night with the mains at 12–13 °C). So the
    sensor is read **only during hot water draws**, seen with the flow rate
    of the hot water meter (above 1 L/min), which this location requires.
    Outside the draws its value is ignored.
    - A draw counts only once it has purged the pipe: at least the *minimum
      draw volume* (5 L by default; the meter's litres, or the flow rate
      integrated when there is no volume sensor) and a steady reading (less
      than 0.2 °C of change in 30 s). A tap closed before that is discarded:
      a basin tap at 9.3 L/min for 26 s took the sensor from 21.2 to
      17.1 °C, still falling.
    - Each valid draw gives its lowest steady reading, and the mains
      temperature is the mean of the last 5 valid draws, so a single odd
      draw does not move it at once. It is kept across restarts.
    - Readings outside 2–30 °C, unknown or unavailable are dropped, and
      nothing is learned during a maintenance window.
    - Without a valid draw in the last *days a draw stays valid* (7 by
      default) the regional table is used again. The source is in the
      `source` attribute of the *Mains water temperature* sensor (`sensor`
      or `table`), and the draws kept are in the diagnostics.

  | Input option | Default |
  |--------------|---------|
  | Cold water sensor location | In the cistern |
  | Inlet pipe: minimum draw volume | 5 L |
  | Inlet pipe: days a draw stays valid | 7 |

**Mains water region**

Asked when TankWise is set up, right after the required inputs, with no
default: the monthly table of the cold water temperature (mainland Spain, the
Balearic Islands or the Canary Islands) the model starts from. It can be
changed later in **Options → Parameters**. A cold water sensor, or the *Mains
water temperature* number set by hand, replaces it. Installations set up
before 0.17 keep the region they had.

**Options**

The options menu has four parts: installation parameters, inputs, what
switches the water heater and hot water appointments. The parameters show only the tank volume and the mains
water region; everything TankWise learns by itself is folded under
**Advanced options**:

| Parameter | Default |
|-----------|---------|
| Volume | 100 L |
| Mains water region | None: chosen at setup |
| What switches the water heater (its own step of the options): regulator, on/off plug or relay, or none | Regulator |
| Water heater plug or relay (only with an on/off plug or relay) | None |
| Cooperative mode with SolarSplit (see [Cooperative mode](#cooperative-mode-with-solarsplit)) | Off |
| Safety automations (see [Conflicting automations](#conflicting-automations)) | None |
| Anti-legionella with the home empty: *Off* (no cycles while away), *Sun only* or *As usual* (see [Home away](#home-away)) | Off |
| Anti-legionella cycle on return (a cycle before the water is used when somebody is back after more than 7 days without one) | On |
| Heat with the sun with the home empty (off: the sun does not heat the water for the absence. Alone, the regulator output is switched off, which needs the *Regulator output switch*; in a cooperative session SolarSplit keeps the surplus for other loads; see [Home away](#home-away)) | On |
| Use grid allowance during solar hours (a planned grid heating with expected surplus runs with the regulator in automatic and its grid target raised to the allowed import; it needs the *Regulator grid target*; in a cooperative session SolarSplit must accept it; see [Grid allowance](#solar-forecast-correction-and-grid-allowance)) | On |
| Guardian: check before each appointment (see [Guardian](#guardian)); 0 = off | 45 min |
| Notifications: which notices are sent (plan at risk, guardian activated, confirmed hot water shortage, unusual demand, return cycle done, tank probe problem, appointment without the tank probe; see [Notifications](#notifications)) | None |
| Notification targets: notify entities or notify actions; empty = a persistent notification | None |
| Plan at risk: notify after (the plan must stay at risk this long) | 10 min |
| Tank probe: notify after (minutes without data before the probe is a problem; see [Tank probe health](#tank-probe-health)) | 5 min |
| Tank probe: restarts in 24 hours (this many restarts of the probe's device or more are a problem; 0 = never) | 3 |
| Heat for appointments without the tank probe (the backup: while the probe gives no data, heat for the next active appointment from an estimate; the only temperature limit is then the thermostat of the water heater itself; see [Backup without the tank probe](#backup-without-the-tank-probe)) | Off |
| Maximum time without the probe (how long the backup may heat, counted from the last reading of the probe; 1 to 12 hours) | 6 h |
| Appointment margin only at a good price (the litres of an appointment above what the guardian checks are bought only when the price is worth the risk of needing them; see [Margin only at a good price](#margin-only-at-a-good-price)) | Off |
| Maximum cost of a recalibration (when the model needs a heating to the thermostat cut-off, TankWise plans one by itself if it costs no more than this over the plan, 0 to 2 €; 0 = never; see [Recalibration](#recalibration)) | 0 € |
| *Advanced:* heating power (initial value, then learned) | 1500 W |
| *Advanced:* ambient temperature without sensor | 20 °C |
| *Advanced:* thermostat cut-off temperature (initial value, then learned) | 68 °C |
| *Advanced:* thermostat cut-off power threshold | 50 W |
| *Advanced:* days between thermostat cut-off calibrations (without a cut-off seen in these days, the next planned full charge, grid included, goes on until the thermostat cuts; 0 = never) | 7 |
| *Advanced:* reference thermostat, temperature (the plain thermostat the saving is measured against; see [Savings against a plain thermostat](#savings-against-a-plain-thermostat)) | 60 °C |
| *Advanced:* reference thermostat, hysteresis (how far below that temperature it switches on) | 5 °C |
| *Advanced:* group days of the usage profile | Workdays and weekends/holidays |
| *Advanced:* days of each type in the usage profile | 16 |
| *Advanced:* rescue margin (shower litres a rescue recharge adds over the draws it covers) | 5 L |
| *Advanced:* minutes before cutting the heater switch (see [Control and safeties](#control-and-safeties)) | 2 min |
| *Advanced:* safety cut entity (see [The heater switch](#the-heater-switch)) | None |
| *Advanced:* outlet pipe purge (immersion outlet probe: litres drawn before the probe reads the water of the tank; 0 = detected in each draw) | 0 L |
| *Advanced:* shortage, minimum litres (litres below the comfort minimum for a draw to count as a shortage) | 3 L |
| *Advanced:* shortage, minimum missing energy (with an outlet probe, a shortage of fewer litres still counts from this energy missing) | 50 Wh |
| *Advanced:* model temperature error, minimum litres (draws of fewer litres are left out of the *Model temperature error* sensor; they are still kept, so the sensor is recalculated when this changes. Some 8 L counts showers only) | 3 L |
| *Advanced:* solar forecast, deviation for a new plan (with a *Solar production power* sensor: a new plan when the real production stays this far from what the plan counted on; 0 = off) | 30 % |
| *Advanced:* solar forecast, time of the deviation (how long it must stay beyond it, without a break) | 15 min |
| *Advanced:* guests, shower litres per extra person (what each extra person adds to the demand of a day while **Guests** is on; see [Guests and atypical days](#guests-and-atypical-days)) | 40 L |

**Settings (number entities)**

| Entity | Default |
|--------|---------|
| Shower temperature | 40 °C |
| Minimum comfort temperature | 38 °C |
| Mains water temperature | 0 = automatic (the cold water sensor if there is one and it has a value, otherwise the monthly table of the region, interpolated day by day) |
| Guests: extra people | 2 (used while **Guests** is on; see [Guests and atypical days](#guests-and-atypical-days)) |

Entities that come from a 0.2 installation are migrated automatically and
keep what was learned. A repair issue asks you to complete the new required
inputs with **Reconfigure**.

## Hot water appointments

An appointment says "hot water ready by this time, with at least this much
water for the block that follows": name, start time, block duration (1 hour
by default, e.g. 3 hours for the evening showers), days of the week (or
workdays/holidays with the Workday sensor), minimum litres at the shower
temperature and active or not. The minimum litres must be available when the
block starts and cover the whole block without reheating. Up to
six, none by default. They are added in **Options → Hot water appointments**.

Each appointment gets entities to adjust it from a dashboard (changes are
saved in the options): `time.<name>_<appointment>_time`,
`number.<name>_<appointment>_liters` and `switch.<name>_<appointment>_enabled`.
The litres an appointment asks for, the sensor that suggests them and the
temperature they need are explained below.

### The litres of an appointment

The plan, the suggestion, the required temperature and *Insufficient
capacity* all read one calculation, made from one sample: the days of the
same type as the day the appointment falls on (the 16 days of the usage
profile for that type, with or without a hot water meter, weighted by
recency), and the energy drawn in the block on each of them.

- The block asks for the larger of the appointment minimum (raised while
  **Guests** is on) and the usage of the block at the quantile of the mode
  (P90 in Auto, P50 in Eco, P90 × 1.2 in Comfort), plus the margin after
  recent shortages.
- `sensor.<name>_<appointment>_suggested_liters` is the P90 of the block the
  next time the appointment is due, always without the factor of the mode,
  to help choosing the minimum. Attributes: `next` (that block), `day_type`,
  `p50`, `days` and `metered_days` (how many of them had a hot water
  meter), `p90_day` (the day that sets the P90), `hot_liters_p50` and
  `hot_liters_p90` (litres that really left the tank, with a meter),
  `source` (`meter` or `probe`) and `by_day_type`, the same figures for each
  type of day the appointment applies to.
- `sensor.<name>_<appointment>_required_temperature` is the tank temperature
  that gives those litres when the block starts. Its attributes are the
  breakdown: `liters` and `liters_source` (what sets them: `minimum`,
  `usage` or `guests`), `minimum_liters`, `guests_liters`, `p50_liters`,
  `p90_liters`, `usage_liters` (the usage at the quantile of the mode),
  `shortage_margin_liters`, `p90_day`, `days`, `metered_days`,
  `guardian_liters`, `in_progress`, `cutoff_temperature` and `feasible`. The
  same breakdown is in every block of the **Heating plan** sensor and of
  **Insufficient capacity**. If the temperature is above the learned
  thermostat cut-off, `binary_sensor.tankwise_plan_at_risk` turns on: even a
  full tank does not cover the block.
- The [guardian](#guardian), the
  [backup without the tank probe](#backup-without-the-tank-probe) and the
  degraded rule keep their own litres, `guardian_liters`: the minimum or the
  P90 of the block over every day of the last four weeks the appointment
  applies to, raised by the guests. They do not follow the day type.

### Margin only at a good price

With the option **Appointment margin only at a good price** (off by default)
the litres of a block are split in two in the Auto and Comfort modes:

- The **firm part** is what the plan must have when the block starts:
  `min(base, max(guardian_liters + reserve, P50))` plus the margin after
  shortages, where `base` is what the block asks without that margin. It is
  never less than what the guardian checks, so the guardian does not have to
  make up for it.
- The **margin**, from the firm part up to `base`, is bought only when it is
  worth it: leaving a kWh of it out costs the plan the mean purchase price
  of the block times the probability of needing it (the share of the past
  days of that type that used more than the firm part). A cheap hour or
  surplus before the block buys it; a dear one does not.
- When a day does use more, the rescue recharge covers it inside the block
  as always. In a block in progress the plan must hold the rest of the firm
  part (what was drawn already counts), never less than the P50 of what is
  left, plus the rescue margin.

Margin left out does not turn **Plan at risk** on. Each block of the plan and
the required temperature say what was done: `firm_liters`,
`optional_liters`, `optional_probability`, `firm_temperature`,
`optional_left_liters` and `optional_left_reason` (`price`: not worth it at
those prices; `capacity`: it does not fit in the tank). With the option on,
`capacity_short_liters` and *Insufficient capacity* count the firm part.
With the option off the plan is the one of 0.32. Eco has no margin: it
already asks for the P50.

## Guests and atypical days

The usage profile learns what a usual day needs. A weekend with guests is not
one: left alone, it would raise the P90 of every weekend for weeks, and while
the guests are there the plan would still count on a usual day.

**Guests.** Switch **Guests** on (`switch.<name>_guests`) when there are more
people at home:

- The demand forecast of each day rises by *Guests: extra people*
  (`number.<name>_guests_extra_people`, 0 to 10, 2 by default) times the
  advanced option *Guests: shower litres per extra person* (40 L at the
  shower temperature by default), spread over the day as the usual day of
  that type (evenly from 07:00 to 23:00 while there is no profile yet). The
  plan, the rescue recharge and *Plan at risk* work with the raised demand.
- The appointments that start before *Guests until* rise in the same
  proportion as the day does (`1 + extra / usual day (P50)`, at most three
  times), never beyond what a full tank gives. The guardian and *Plan at
  risk* check each appointment against the same litres. An appointment after
  the end (the shower of the Monday morning when the guests leave on Sunday
  night) keeps its own litres, and so do the slots of the forecast from the
  end on. The litres you set are not changed: the entities keep showing them.
- It switches itself off at **Guests until** (`datetime.<name>_guests_until`).
  Switched on with no end set (or one in the past), that is 23:59 of the
  next day.
- Every day with Guests on at any moment is marked as atypical.

The attributes of the switch give `until`, `extra_people`,
`extra_kwh_per_day` and `appointment_factor`. Nothing changes in the tank
model, the boost or the safeties.

**Atypical days.** A day marked as atypical is left out of the usage
profile, of the litres suggested for the appointments and of the margin
that shortages add to the forecast. The tank model still learns from it
(heat losses, cut-off, probe correction, `k_use`) and it still counts for
*Model accuracy*. Mark a day with the button **Today is an atypical day**
(`button.<name>_mark_today_atypical`) or with the service
`tankwise_heater.mark_atypical_day` (`date`, today by default);
`tankwise_heater.unmark_atypical_day` takes the mark back. Both work on past days
and the profile is computed again at once: the day itself is kept, so
nothing is lost by marking or unmarking. The marks are the attribute
`atypical_days` of *Hot water demand today*, are kept across restarts and
expire with the history the profile keeps (120 days).

For example, after a weekend with guests on 19 and 20/12:

```yaml
action: tankwise_heater.mark_atypical_day
data:
  date: "2026-12-19"
```

and the same for `2026-12-20`. On the next weekend day `profile_liters_p50`
and `profile_liters_p90` of *Hot water demand today* are those of the usual
weekends again.

**Unusual demand.** Before 20:00, with Guests off and the day not marked,
when what was drawn today is more than 20 % over the P90 of the whole usual
day, the event `tankwise_heater_unusual_demand` is fired once that day (`entry_id`,
`name`, `date`, `observed_kwh`, `p90_kwh`, `observed_liters`, `p90_liters`).
With the notice *Unusual demand* chosen in [Notifications](#notifications)
(off by default) it also asks whether there are guests.

## Entities

Entity IDs are generated in English from the name of the instance (for
example `sensor.<name>_available_liters`) whatever the language; visible names
are translated.

| Entity | Description |
|--------|-------------|
| Stored energy | kWh stored above the mains water temperature |
| Useful energy | kWh stored above the minimum comfort temperature |
| Charge | Useful energy as a percentage of a full tank |
| Hot water available | Useful litres **at the shower temperature** (hot water mixed with cold at the tap) before the water runs below the comfort temperature; in a stratified tank, `k_use` times the layers of its profile at least 2 °C above the shower temperature. The litres of hot water as they are stored, before mixing, are the `hot_liters` attribute (never more than the volume of the tank). Other attributes: theoretical litres, `usable_factor`, `usable_factor_now` (the factor in force, which depends on how hot the top is), `stratified`, `useful_floor_temperature`, `top_temperature`, `shortage_margin_liters`, `shortage_margin_temperature` |
| Maintenance in progress (binary) | On during a maintenance window (see [Maintenance window](#maintenance-window)); attributes `source`, `until` and `devices` |
| Tank probe problem (binary, diagnostic) | On while the tank probe has given no data for the minutes of the options, or its device has restarted as many times in 24 hours as the options say (see [Tank probe health](#tank-probe-health)). It stays available with the probe down, and its counters are kept across restarts of Home Assistant. Attributes: `reason` (`no_data`, `restarts` or none), `last_reading`, `uptime_sensor` (the uptime sensor that tells the restarts; without one the three restart attributes are unknown), `restarts_24h`, `restarts_7d`, `last_restart`, `last_outage_minutes`, `minutes_without_data_24h`, `minutes_not_learned_24h`, `draws_not_learned_7d` and `shortages_ignored_7d` |
| Plan at risk (binary) | On when hot water cannot be guaranteed: an appointment needs more than a full tank gives, the usual demand is not covered, or the regulator or the probe is unavailable before an appointment; also while the plan counts on SolarSplit's priority (`solar_priority`, see [Coordination with other loads](#solar-surplus-and-anti-legionella)). `reasons` attribute |
| Modelled temperature | Equivalent (mixed) tank temperature tracked by the model: the stored energy as a temperature. Its attributes give the **temperature profile in layers** the model counts the useful litres on (not recorded): `layers` (from the bottom up, each with `volume_l` and `temperature`; one layer per 10 L of the tank, so 5 for 50 L and 15 for 150 L), `tank_volume_l`, `uniform` (true for a mixed tank: every layer at the mean), `comfort_temperature`, `liters_above_comfort`, `comfort_boundary_height` (height of the comfort boundary from the bottom, 0 to 1: 0 when everything is above it, 1 when everything is below), `outlet_temperature` and `inlet_temperature`. The energy of the layers is the stored energy. With the probe in the sheath and a hot water meter the tank is kept in [two layers](#how-the-tank-model-works): `thermocline_liters` (litres of cold water below the hot layer), `hot_layer_temperature`, `lower_layer_temperature` (the water below the thermocline, which a heating warms first; the same as the hot layer when the tank is one layer) and `reconcile_source` (what last set the hot layer: `outlet`, `sheath`, or `none` when it is the model alone); they are empty otherwise |
| Target temperature | What the tank is being heated to, or will be next. Attributes: `source` (`boost`: the boost target; `plan`: the temperature the plan reaches with the heating in progress or its next grid heating; `anti_legionella`: the target of the cycle when that heating is the cycle's; `idle`: nothing scheduled from the grid, so the surplus the plan expects next, or the thermostat cut-off when none is expected), `start` (expected start, empty once started), `end`, `heating` (the element draws power now), `origin` (`grid`, `solar`, `rescue` or `boost`), `energy_kwh`, `minimum` and `maximum` (the safety maximum) |
| Anti-legionella status | What the anti-legionella protection is doing: `weekly` (the weekly cycle), `away_off`, `away_solar_only` or `away_normal` (the home is away, with the policy of the option), `return_pending` (the return cycle is planned and not done yet) or `disabled` (the switch is off). Attributes: `away`, `away_since`, `away_policy`, `return_cycle_pending`, `return_cycle_since` and `solar_heating_blocked` (see [Home away](#home-away)) |
| Actuator | What switches the element and what it is doing: `automatic` or `manual` (regulator), `on` or `off` (plug), `none`. Attributes: `type` (`regulator`, `switch`, `none`), `mode`, `regulator_mode` (the regulator's own mode entity), `percent` (regulator output, 0 to 100; a sensor in W is compared with the learned power), `on`, `heating`, `power_w`, `entity_id` (the entity TankWise switches) and `pending_mode` (the state TankWise has just ordered and the actuator has not confirmed yet, for a few seconds at most; empty otherwise). It follows the entities of the actuator as they change, without waiting for the next sample |
| Estimated outlet temperature | Temperature of the hot layer at the outlet. With the probe at the top, what it sees: the modelled temperature plus the expected stratification. With the probe in the thermostat's sheath, the temperature of the last full charge less the losses (draws do not lower it while hot water remains) |
| Model status | `calibrated`, `learning` or `uncertain`; attributes `reason`, `missing` (what is needed to calibrate), the `samples` of each learned parameter, the rest windows not used for the heat losses by reason (`loss_rejections`, `last_loss_rejection`), the intervals between cut-offs not used for the energy balance (`loss_balance_rejections`), the time constant of the mixing of the hot layer at rest (`mixing_tau_hours`, 6 h until learned), and the [recalibration](#recalibration): `recalibration` (`off`, `not_needed`, `waiting`, `planned`, `running`, `too_expensive` or `given_up`), `recalibration_reason`, `recalibration_time`, `recalibration_source`, `recalibration_estimated_cost`, `recalibration_max_cost`, `recalibration_failures`, `recalibration_running` and `last_recalibration` |
| Last draw | Start of the last hot water draw, with its energy, litres (with a hot water meter), minimum temperature and whether there was a shortage. With an immersion outlet probe also what was measured: `energy_measured_kwh` (energy delivered after the purge of the pipe), `outlet_stable_temperature`, `purge_liters` and `inlet_temperature` (the inlet during this draw, when the inlet probe found it steady) |
| Hot water shortages (7 days) | Draws that took the water at least 1.5 °C below the minimum comfort temperature (with the outlet probe: below comfort while it flowed). Attribute `events`: each shortage of the last 7 days with its `start`, `end`, `liters` drawn, `short_liters` (litres that came out below comfort, with the outlet probe), `missing_kwh` (what they lacked to reach the shower temperature), `min_temperature`, and the appointment `block` it fell in or the `near_block` within 2 hours |
| Insufficient capacity | Shower litres the most demanding appointment block of the plan cannot fit in a full tank (0: every block fits). Attribute `blocks`: each block with `required_liters`, `full_tank_liters`, `short_liters`, the `rescue_kwh` planned inside it and [where its litres come from](#the-litres-of-an-appointment). Explains the reheating between showers |
| Model accuracy (diagnostic) | Mean error, in litres, between the useful litres the model promised when each of the last 10 draws started and what the immersion outlet probe then measured. Attributes: `error_percent`, `bias_liters` (positive: the model promised more), `samples`, `probe_offset` (how much the tank probe reads above the water delivered), `purge_liters` and `discarded_shortages`. A draw that did not run out is compared with the litres served plus those the model holds afterwards, so it is only a sample while a probe can still vouch for what is left: not once the cold water has reached a probe in the sheath. Unknown without an immersion outlet probe and a hot water meter |
| Model temperature error (diagnostic) | Mean absolute difference, in °C, between the temperature the model gave the hot layer when each of the last 20 draws started (before that draw anchors the model to the outlet) and the steady temperature the immersion outlet probe then measured. Draws while the element heats count too. Not a sample: a draw that did not purge the pipe, a hot water shortage, litres counted across a gap of the meter, a maintenance window, and a draw that started in the first 10 minutes after a start of the integration. Draws under the *minimum litres* of the advanced options (3 L) are kept but left out. Attributes: `samples`, `bias` (mean of model minus outlet: negative, the water was hotter than the model said), `max_abs_error`, `last_error`, `last_model_temperature`, `last_outlet_temperature`, `last_draw_start`, `minimum_liters` and `draws` (the last 10: `start`, `liters`, `model`, `outlet`, `while_heating`). Kept across restarts; the first start fills it from the recorded history of *Last draw*. Unknown without an immersion outlet probe and a hot water meter |
| Guardian active (binary) | On while the [guardian](#guardian) heats for an appointment that was not covered. Attributes: `enabled` and the last intervention (`appointment`, `due`, `started`, `available_liters`, `needed_liters`, `ended`, `end_reason`, `end_liters`) |
| Guardian (switch) | Enables or disables the guardian. On by default |
| Hot water demand today | What was drawn today plus what a strong rest of the day needs (P90); attributes: the usual day (P50), what was drawn (`observed`, `observed_liters`), the rest of today and the whole day of the profile (`profile_p50`/`profile_p90`, and in litres with a meter); `atypical_days` (the days left out of the profile), `guests` and `guests_extra_kwh` (what the guests mode adds to a day). The profile attributes are always the usual day, without the guests |
| Hot water demand forecast | Demand of the next 36 hours (P90), with the 15-minute slots as an attribute |
| Guests (switch) | More people at home: raises the forecast and the appointments and marks the days as atypical, until *Guests until*. Attributes `until`, `extra_people`, `extra_kwh_per_day` and `appointment_factor` (see [Guests and atypical days](#guests-and-atypical-days)) |
| Guests: extra people (number) | How many more people than usual, 0 to 10 (2 by default) |
| Guests until (date and time) | When Guests switches itself off; unknown while it is off and no end was set |
| Today is an atypical day (button) | Leaves today out of the usage profile |
| Heat loss coefficient (diagnostic, disabled by default) | Learned UA, in W/K |
| Learned heating power (diagnostic, disabled by default) | Mean power of the heating element at full output |
| Thermostat cut-off temperature (diagnostic, disabled by default) | Median of the last 20 cut-offs (from 3; with 2 within 1 °C, their mean; before, the configured one), never above the highest cut-off observed + 1 °C. Attributes `reclose_margin` (how far below the cut-off the thermostat closes again: the median of the last 10 recloses observed, within 1.5 and 8 °C; 3 °C until the first one), `reclose_samples` and `last_reclose_rejection` (why the last reclose was not used: `draw`, `not_offered`, `maintenance`, `no_temperature`, `above_cutoff`) |
| Effective capacity factor (diagnostic, disabled by default) | Share of the heating energy seen by the probe |
| Mains water temperature (diagnostic) | Value in use and its source |
| Coordination (diagnostic) | State of the coordination with SolarSplit: `independent`, `proposed`, `cooperative` or `degraded`; attributes `agreed_version`, `last_heartbeat`, `last_message`, `peer`, `peer_cooperative`, `cooperative_enabled`, `data_received`, and what was asked of SolarSplit and what it answered in `grid_allowance` (`id`, `watts`, `until`, `status`, `reason`, `accepted_w`, `trimmed`) and `solar_opt_out` (`active`, `reason`, `status`, `answer`) (see [Cooperative mode](#cooperative-mode-with-solarsplit)) |

The diagnostics include the learned parameters, the history import result,
the observed days of the usage profile and the last 50 draws.

## Heating plan

Every 15 minutes, and whenever something relevant changes, TankWise computes
the cheapest heating plan for the next 36 hours: how much grid energy to put
in each slot and whether to take the solar surplus or let it go to the grid
(when the injection price pays more than heating at night costs). Every
appointment must start with enough useful litres for its whole block; the
rest of the demand is covered slot by slot plus a reserve. A small stray draw
(less than the reserve before a cheaper hour, such as a late tap at night)
does not make the plan heat at an expensive hour. Grid heating runs last two
hours at most: a longer one is split with a pause of 15 minutes before its
last two hours, so the part that does not fit moves earlier, not into a more
expensive hour (the top-up of a heavy evening stays before the peak hours).
When the plan is at risk, the `risks` attribute of
`sensor.tankwise_plan` says where (start, end), why (`appointment` or
`demand`) and how many litres are missing.

**Rescue recharge** (option, on by default): if an appointment block needs
more than a full tank (the **Insufficient capacity** sensor says by how many
litres), the tank arrives full and, inside the block, the plan reheats
between the showers only the energy missing plus a small margin (advanced
option *Rescue margin*, 5 L), in quarters of a 15-minute slot, never a full
tank. A rescue is the last resort: before buying an expensive hour the plan
compares it with heating earlier, in a cheaper hour or with surplus, losses
until the shower included, and takes the cheapest choice that still covers
every block. The slot right after a block can be prepared inside it too.
Rescues are logged and counted per month (kWh and €). The plan at risk turns
on only when not even the rescue covers the appointment. With the option off
(strict mode) nothing is heated inside a block.

**Shortages correct the demand.** With a hot water meter and the outlet
probe, each shortage records the litres that came out below comfort and the
energy they lacked to reach the shower temperature; the usage profile counts
that energy as demand (the household wanted it), so a shortage raises the
forecast of its block by what was missing, not only by a fixed uplift.

| Mode | Behaviour |
|------|-----------|
| Auto | Usual demand of a strong day (P90) |
| Eco | Usual demand of a normal day (P50): cheaper, more risk |
| Comfort | P90 plus 20 % |
| Holiday | No grid heating, solar surplus only: the home is away (see [Home away](#home-away)) |
| Shadow (default) | Publishes the plan without acting |
| Off | No plan, no action |

In shadow mode compare **Planned cost** with **Water heater cost** (real) and
look at the logbook: external orders on the regulator manual mode that
contradict the plan are logged there.

| Entity | Description |
|--------|-------------|
| Heating plan | Cost of the plan for the next 36 hours, with its grid heatings and appointment blocks (with `capacity_short_liters`) as attributes, `solar_priority` (the plan counts on SolarSplit's priority), `solar_forecast_factor` (the correction of the solar forecast the plan counts on, 1 without a production sensor), `expected_surplus` (kWh of surplus expected in each hour with some, already corrected) and, in each grid heating, `expected_surplus_kwh`. The slot by slot plan is too big for a state attribute: it is in the diagnostics and the `tankwise_heater.get_plan` service |
| Next heating | Start of the next grid heating, with its duration, energy and cost |
| `<appointment>` predicted temperature | Temperature the plan expects when the block starts |
| Water heater cost today / this month | Real cost: grid at the purchase price, surplus at its value |
| Planned cost today / this month | What the plan spends |
| Real minus planned cost this month | Real cost minus planned cost: how far the month is from the plan, not a saving. It was called *Estimated savings this month* before 0.33; the entity is the same |
| Cost with a plain thermostat today / this month | What the same water heater would have cost with a thermostat that heats whenever it asks (see [Savings against a plain thermostat](#savings-against-a-plain-thermostat)) |
| Savings against a plain thermostat today / this month / in total | That cost minus the real one over the same time: positive when TankWise spent less |
| Rescue recharges energy / cost this month | kWh and € of rescue recharges |
| Surplus compensation / energy term this period, compensation cap margin | Automatic compensation cap (see below) |
| Planned grid heating (binary) | The current slot of the plan heats from the grid |
| Mode (select), hot water reserve and surplus value (numbers), compensation cap reached (switch), replan (button) | Settings |

### Guardian

The plan heats for each appointment hours ahead, from what it expects. The
guardian is a last check with what the model measures then (reconciled with
the last draw and anchored on the probe): some minutes before each active
appointment (option *Guardian: check before each appointment*, 45 by
default), if the useful litres do not cover the appointment plus the reserve
and the margin after shortages, it heats from the grid until they do, the
tank is full or the appointment starts. From there on the plan and its
rescue recharge decide.

- It heats through the same order as a planned grid heating, so every safety
  applies, and it acts only in the modes that act (not in shadow, off or
  holiday, nor with the home unoccupied). Without a plan the degraded rule
  already heats before each appointment and the guardian stays out.
- With the cooperative mode, SolarSplit sees it as it sees a rescue: the
  urgency is `critical` until the appointment and the heating is in the grid
  heating plan published. The
  [backup without the tank probe](#backup-without-the-tank-probe) is told
  the same way, with the same messages.
- Each intervention is written to the logbook with its reason (litres
  available and needed) and how it ended, fires the event
  `tankwise_heater_guardian` (`event`: `started` or `ended`) and is kept across
  restarts. The **Guardian active** binary sensor shows the last one.
- The **Guardian** switch turns it off; so does 0 minutes in the option.

### Recalibration

The model is sure of what the tank holds only after a heating that reaches
the thermostat cut-off. After a long gap in the data it stays `uncertain`
(`data_gap`) until one happens, and the plan seldom fills the tank by
itself. With **Maximum cost of a recalibration** above 0 € (0, never, by
default) TankWise plans that heating:

- **When it is needed**: the model has been uncertain by a gap in the data
  for 12 hours, or no cut-off was seen for the days of *days between
  thermostat cut-off calibrations*. The tank probe must have read without a
  break for 30 minutes.
- **When it is done**: with an anti-legionella cycle or a full charge
  already in the plan, right after it. Otherwise the tank must be full at
  the end of an hour with expected surplus, or of the cheapest grid hour of
  the horizon outside the appointment blocks when no sunny hour comes; never
  at a time the element cannot fill the tank by.
- **A full charge is waited for a day at most**, counted from the moment
  the recalibration is needed and may be done. A plan can promise one for
  tomorrow every day and never make it: after 24 hours only a full charge
  that ends within 2 hours counts, and otherwise a time of its own is
  chosen. An anti-legionella cycle with a time in the plan is still waited
  for.
- **The chosen time holds.** It is checked every hour and when the prices
  change, but it only moves if it is no longer allowed, if it would cost
  more than the limit, or if new prices bring a better one before the
  heating that fills the tank for it has started. From then until an hour
  after the chosen time it does not move. If the tank was filled and the
  heating to the cut-off still did not start (the model was not within 5 °C
  of full, or something below blocked it), that fill is the attempt of the
  day (`missed`): it is not paid again the same day.
- **What it may cost**: the limit is for the whole extra cost of one
  attempt, which has two parts.
  - *The fill*: what the plan with the tank full at that time costs more
    than the plan without that target, both worked out from the same data,
    the surplus valued at what it is worth exported. It is an estimate, the
    one of the last plan before the heating that fills the tank starts: the
    energy of the fill cannot be metered apart from what the plan would
    have bought anyway. With an anti-legionella cycle or a full charge of
    the plan it is zero.
  - *The final stretch*, from full by the model to the thermostat cut-off:
    metered, all of it extra. Beforehand it is estimated with the energy the
    last attempts took or, with none known, the energy to heat the whole
    tank 5 °C, at the dearest purchase price of the hour after the chosen
    time.

  A time is chosen only if the sum is expected to stay within the limit
  (otherwise `too_expensive`, looked at again later), and the heating stops
  when the fill plus the metered stretch reach it. With the limit set to 0
  while one is running, it stops at the next update.
- **How it ends**: when the thermostat cuts, after two hours at most, at the
  cost limit, or when anything below stops it. Every safety applies, the
  safety maximum included.
- **One attempt a day.** After three attempts in a row without a cut-off it
  stops trying (`given_up`, with a logbook entry) until a cut-off is seen or
  the reason changes.
- **Never** with the home away or in Holiday, in Shadow or Off, in a
  maintenance window, in degraded mode, without the tank probe, with the
  backup without the probe acting, during a boost or while the guardian
  heats. A boost and the appointments come first.

It is written to the logbook when it is planned, when it starts and when it
ends (with the kWh of the final stretch and the whole cost over the plan),
it survives a restart of Home Assistant without a second attempt and with
what was already spent, and **Model status** shows it:
`recalibration_estimated_cost` is the sum expected, and
`recalibration_running` and `last_recalibration` carry `cost` (the final
stretch), `fill_cost` and `total_cost`.

### Savings against a plain thermostat

*Real minus planned cost* says how far the month is from the plan. What
TankWise saves is something else: the cost of the same water heater left to
a plain thermostat, minus what it really cost. TankWise simulates that
thermostat next to the real heater, minute by minute:

- The same tank: volume, learned heat losses and heating power, mains and
  room temperature. A column of 20 layers with the cold water coming in at
  the bottom and the thermostat in the lower third.
- The thermostat of the advanced options (60 °C with 5 °C of hysteresis by
  default): it heats whenever the water at its height falls below 55 °C,
  at any hour and at any price.
- The same hot water: every draw of the real heater is taken from the
  reference tank by the energy it delivered. Water the reference could not
  have given warm enough is not served and is counted (`unserved_kwh`).
- The same prices: the purchase price from the grid, and the value of the
  surplus only for the part the surplus of the house would have covered
  (what the house exports at that moment plus what the real heater takes
  from the sun). Without an export sensor all of it is bought.

The reference tank starts full and that first fill is not charged. The
comparison starts when 0.33 is installed: nothing is worked out for the
days before, and the first month counts from that moment. Both sides are
always counted from the same `since`. While the home is away both stand
still.

The minutes between two samples more than five minutes apart are counted in
`minutes_without_data`, and both sides are treated alike across them. If the
integration kept running (the samples stalled), the real side counts what
the meter says the heater took meanwhile and the reference tank is simulated
across the stretch too: its losses, its thermostat and the draws, valued at
the same prices as the real energy of the stretch. Across a restart nothing
is invented on either side: the reference tank is left as it was.

Attributes of the five sensors: `since`, `real_kwh`, `real_cost`,
`reference_kwh`, `reference_cost`, `percentage` (the saving over the
reference cost), `unserved_kwh`, `minutes_without_data`,
`reference_temperature` and `reference_hysteresis`.

It is a simulation and has the limits of one: it measures the whole system
(plan, surplus and prices together) against a thermostat that knows none of
them. It is not a comparison with a timer, and the thermostat it is compared
with is the one of the options, not the one the water heater had before.

Known limits:

- The reference tank loses heat with the losses TankWise has learned for the
  real one (*Heat loss coefficient*). If the real water heater loses more
  than that (pipes, fittings, a figure not learned yet), a thermostat that
  keeps it hot all day would lose more still, and the saving shown falls
  short of the real one.
- What the real heater takes while Home Assistant is off is never counted,
  here or in the cost sensors, while the reference tank reheats afterwards
  for its draws and its losses. A restart in the middle of a heating leaves
  the saving somewhat high.

### Notifications

Off by default. In **Options → Parameters**, *Notifications* chooses which
notices are sent and *Notification targets* where: notify entities
(`notify.send_message`) or notify actions such as `notify.mobile_app_phone`.
Without a target they are persistent notifications of Home Assistant. The
texts are in English or Spanish, after the language of Home Assistant.

| Notice | When |
|--------|------|
| Plan at risk | The plan has been at risk for the time set in *Plan at risk: notify after* (10 minutes); once per episode, with the reasons and the appointments affected |
| Guardian activated | The guardian starts heating for an appointment |
| Confirmed hot water shortage | A draw ends with a shortage that passed the filters below (litres missing and lowest temperature, when measured) |
| Unusual demand | Before 20:00, today's draws are more than 20 % over the P90 of the usual day, with Guests off and the day not marked: "More hot water than usual is being used today. Are there guests? Switch Guests on or mark the day as atypical." Once a day |
| Return cycle done | The anti-legionella cycle planned when somebody came back is done: "The water has been through the anti-legionella cycle: let the hot water run at every tap for a couple of minutes before the first shower." Once per return (see [Home away](#home-away)) |
| Tank probe problem | The tank probe has given no data for the time set in *Tank probe: notify after* (5 minutes): once per outage, with the time of its last reading and what it means ("The tank model is frozen and TankWise does not heat from the grid until it is back"; with the [backup](#backup-without-the-tank-probe) on, whether TankWise will heat with it and for which appointment, or why it does not act). When it is back, how long it lasted, only if the first notice was sent. And when its device has restarted as many times in 24 hours as *Tank probe: restarts in 24 hours* says (3): "Check its power supply and its cable", at most once every 24 hours. See [Tank probe health](#tank-probe-health) |
| Appointment without the tank probe | Two hours before an appointment with the probe still down, once per appointment: covered by the estimate, not covered yet and TankWise heats for it with the backup, or "it may not be covered and TankWise does not heat without the probe. Check the water heater". And when the backup stops for a limit, with the reason (this one is also sent with *Tank probe problem*). See [Backup without the tank probe](#backup-without-the-tank-probe) |

## Control and safeties

In the auto, eco, comfort and holiday modes TankWise puts the regulator in
manual mode (full power from the grid) during the planned minutes of each
slot and back to automatic (surplus only) afterwards. Every order is written
to the logbook with its reason. Orders are sent when the plan changes its
mind (and repeated if they do not take effect), so an external order is
respected until the next change; the safeties still apply to it.

| Situation | Action |
|-----------|--------|
| Tank above the safety maximum (number, 72 °C) for 1 minute in manual mode | Back to automatic; no grid heating until the tank cools 3 °C |
| No power for 3 minutes in manual mode | Thermostat cut-off: back to automatic, same pause |
| More than 2 hours in a row in manual mode | Back to automatic for 15 minutes |
| Probe unavailable or not updated for 10 minutes | Back to automatic, degraded mode, no grid heating. Only with the option *Heat for appointments without the tank probe* on and all its conditions met, TankWise heats for the next appointment (see [Backup without the tank probe](#backup-without-the-tank-probe)) |
| Regulator unavailable beyond a margin (2 minutes, advanced option) while TankWise has it in manual mode, or while the element heats outside the plan | The heater switch is opened as a last resort; when the regulator returns it is set to automatic and the heater switch is closed again, but only a cut that TankWise made itself and nothing touched since (see [The heater switch](#the-heater-switch)). A repair issue appears if this happens three times in a week |
| Heater switch off (not by TankWise) | No action, ever; repair issue |
| Safety cut entity (advanced option) on, unknown or unavailable | The heater switch is never closed and the manual mode is never switched on (back to automatic if TankWise had it in manual mode); a boost ends |
| Other enabled automations switch the regulator manual mode, its output or the heater switch | Repair issue listing them (they would fight the controller), except the [safety automations](#conflicting-automations) |
| Mode changed to shadow or off | The regulator is given back in automatic if TankWise had it in manual mode |

**Degraded mode** (binary sensor): without a plan (no prices, or the tank
model is not ready) TankWise follows a simple rule. Before each active
appointment it heats up to the temperature the appointment needs (limited to
the learned thermostat cut-off), starting as early as the learned power
requires. Only when there are no active appointments it uses two fixed
windows: up to 50 °C between 04:00 and 06:15 and up to the thermostat
cut-off between 15:00 and 16:00. The safeties are the same. Without the
probe the sensor is on too (`reason: probe`) and nothing is heated from the
grid, unless the backup below is on.

### Backup without the tank probe

Without the tank probe TankWise does not heat from the grid: it cannot see
the temperature. That is the safe choice, and it stays the default. But a
probe on its own device can be offline for hours while everything else
works (the regulator, the power of the element, the hot water meter, the
prices and the plan), and an appointment is then left without hot water.
The option *Heat for appointments without the tank probe* (off by default)
lets TankWise heat for **the next active appointment** from an estimate.
**With it, the only temperature limit while the probe is down is the
thermostat of the water heater itself.**

**The estimate** is kept in any case, with the option on or off. From the
last reliable reading it carries the tank on with the learned heat losses,
the energy the element really took and the water drawn: the litres of the
hot water meter (at the temperature of the outlet probe when there is one)
or, without a meter reading, the prudent demand (P90) of the usage profile.
Its uncertainty grows with the time (1.5 L an hour over a base of 2 L) and
with the litres drawn (10 % of them when metered, 30 % when taken from the
profile), and is always subtracted from the water available. It is never
published as a measurement: the temperature and litres sensors stay
unavailable, and the estimate is in the attribute `estimate` of **Tank
probe problem** (marked `estimated: true`) and in the diagnostics. Nothing
is learned from the outage: no losses, no usage profile, no factors and no
shortages.

**The backup** heats only when all of this holds at once:

- the option is on, and the mode heats for appointments (auto, eco or
  comfort; never shadow, off or holiday, nor with the home empty);
- the model was calibrated before the outage; or it is *uncertain* only
  because of an earlier gap in the data (`reason: data_gap` in **Model
  status**), it had been calibrated before that gap and the probe had given
  reliable readings for at least 30 minutes in a row before the new outage.
  Never calibrated, a new water heater, *learning* or any other reason
  still prevent the backup;
- the thermostat cut-off is learned with at least 3 samples, the last one
  seen less than 14 days ago;
- the last reading of the probe was below the safety maximum;
- the power of the element and the regulator are available, and the safety
  cut entity is off;
- an active appointment starts within *Maximum time without the probe*
  (6 hours by default, counted from the last reading), or up to an hour
  after it. The heating itself never goes past that time.

An *uncertain* model follows the tank with the probe, but its stored energy
has not been anchored to a heating to the cut-off since the gap, which it
only leaves when a heating reaches the thermostat cut-off. That can take
days, and until 0.32.1 the backup was not there for the next outage. When
the estimate starts from such a model it carries **10 more litres of
uncertainty**, fixed, on top of the ones above: more than the mean error of
a calibrated model measured against real draws (about 7 L in a 150 L tank).
Those litres are subtracted from the water available like the rest; the
heating is bounded as always by the learned cut-off and the limits below.
The 30 minutes survive a restart of Home Assistant and a reload when the
readings resume within 10 minutes; after a longer stop, or when the time was
never stored (the first start after updating from 0.32.0), they are counted
again from zero.

If any of them fails, TankWise behaves as without the option. With them
all, and once the probe has been silent for 10 minutes, it heats what the
estimate says the appointment still lacks (its litres, the reserve and the
margin after shortages, less the uncertainty): first in the slots in which
the plan already heated from the grid before the appointment, then in the
cheapest slots that end before it, and in a last check at the minutes of
the [guardian](#guardian). It does not run the anti-legionella cycle, the
cut-off calibration nor a rescue for the rest of the day.

| Limit | What happens |
|-------|--------------|
| Energy budget of the outage: what the appointment lacked when the backup took it (with the standing losses until then), a margin for the uncertainty and what was drawn since; never more than what takes the estimated tank to the learned cut-off | The backup stops and does not heat again in that outage |
| No power for 3 minutes in manual mode (the thermostat cut, as always) | Back to automatic; the tank is taken as full at the learned cut-off, the new starting point of the estimate |
| The estimate reached the cut-off and the element still draws power 0.5 kWh or 20 minutes later | The backup stops, back to automatic, and it does not heat again in that outage |
| The outlet probe, when it works, is above the safety maximum | The same |
| The tank probe is back, not trusted yet, and one reading is at the safety maximum or above | The same, at that reading |
| The power of the element or the regulator is lost, or the safety cut entity goes on | Back to automatic; nothing is heated while it lasts |
| More than 2 hours in a row in manual mode | Back to automatic for 15 minutes, as always |
| *Maximum time without the probe* has passed | Back to automatic; nothing more is heated without the probe |

The energy, the cost and the time of the backup in the outage survive a
restart of Home Assistant and a reload. A probe that comes back and is lost
again within 30 minutes is the same outage: its counters and its stops
stand, the backup does not wait another 10 minutes, and the probe must then
stay up 5 minutes before it is trusted. A new outage starts from zero only
after those 30 minutes, the same ones an uncertain model needs: a probe that
comes and goes gets no new budget that way. And if the model went uncertain
in the earlier outage, the one that follows within 30 minutes does not
inherit that it was calibrated.

**When the probe is back** it is trusted after three readings a minute
apart within 3 °C (with the option off, at its first reading, as before).
Until then its readings are not used, with one exception: a single reading
at the safety maximum or above stops the backup at once and for the rest of
the outage (`backup_stopped: probe_hot`, with its line in the logbook and
its notice). A low reading meanwhile neither allows a heating nor widens a
limit.
If the backup heated, the model takes the estimate as the state the probe
corrects (otherwise it resumes as after any gap). A new plan is computed at
once, and if that plan also heats now the heater is not switched off and
on. The diagnostics keep the difference between what was
estimated and what was measured (`probe_backup.last_outage`).

**What you see.** Every order of the backup is in the logbook with its
reason. While the probe is down, **Degraded mode** carries `backup_active`,
`backup_appointment`, `backup_due`, `backup_energy_kwh`,
`backup_max_energy_kwh`, `backup_deadline`, `backup_hold` (why it does not
act: `option_off`, `waiting`, `mode`, `away`, `not_calibrated`,
`probe_unstable`, `cutoff_not_learned`, `cutoff_old`, `too_hot`, `no_power`, `no_regulator`,
`safety_cut`, `no_estimate`, `stopped`, `expired` or `no_appointment`) and
`backup_stopped` (the limit that stopped it for good: `overrun`, `budget`,
`outlet_hot` or `probe_hot`). **Before an outage**, with the probe working,
**Tank probe problem** says whether the backup would act if the probe were
lost now: `backup_ready` (`true` or `false`) and `backup_not_ready_reason`
(empty when ready; otherwise `option_off`, `mode`, `away`,
`not_calibrated`, `probe_unstable`, `cutoff_not_learned`, `cutoff_old`,
`too_hot`, `safety_cut`, `no_regulator`, `no_power` or `stopped`, the same
reasons as `backup_hold`). What only an outage can tell is left out: the
estimate, the time without the probe and whether an appointment falls
within it. During an outage the two attributes say what the backup does.
No notice is sent for them. The card says *No probe* or *No probe: heating with the
backup* and leaves the figures empty. The energy and the cost of the backup
count in the cost sensors like any heating. In the
[cooperative mode](#cooperative-mode-with-solarsplit) SolarSplit sees the
backup as it sees the guardian.

### The heater switch

TankWise opens the heater switch in one case only: in a mode that acts (or
during a boost), when the regulator has been unavailable for the whole margin
and either TankWise had it in manual mode or the element is heating outside
the plan. It never does in shadow or off. The order is repeated every minute
while the switch stays on.

**TankWise never closes a switch that it did not open itself.** Something
else may have opened it for a reason TankWise cannot see, for example your
own safety automation that cuts the water heater's supply. When in doubt the
switch stays open and a repair issue says why: a cold tank with a notice is
better than switching a safety cut back on.

- The cut is TankWise's own only if the switch was on when TankWise ordered
  it off and then went off with the context of that order. A switch that was
  already off, or that something else switched off meanwhile, is not
  TankWise's: it is left alone and the *water heater switch is off* repair
  issue appears.
- After its own cut, anything else that touches the switch makes the cut
  somebody else's for good: a state change with another context (also the
  switch becoming unavailable), or an order to switch it on, off or toggle it
  from an automation, a script or the interface, even when the switch is
  already off and its state does not change. An order aimed at an area, a
  device, a label or every entity counts too.
- When the regulator comes back, TankWise sets it to automatic and closes
  the switch only if all of this holds: the cut is still its own, the last
  change of the switch is that cut, the switch is still off, the probe is
  available and below the safety maximum, and the safety cut entity is off.
  If the probe or the safety cut entity are not available it waits and
  closes the switch when they are back. Otherwise the switch stays open and
  the *water heater switch stays off* repair issue gives the reason, until
  you switch it on yourself.
- This also applies in shadow and off: TankWise gives back its own cut, as it
  gives back the manual mode, and nothing else.
- The cut and its context are saved at once, so they survive a reload of the
  integration. After a restart of Home Assistant the switch has a new state
  and TankWise cannot tell whether it was touched meanwhile: the switch stays
  open, with the repair issue.

**Safety cut entity** (advanced option, empty by default): a binary sensor, a
helper (`input_boolean`) or a switch that your safety automation switches on
when it cuts the water heater's supply, and that you switch off once the
problem is solved. While it is on, unknown or unavailable, TankWise never
closes the heater switch nor switches the regulator's manual mode on, and a
boost ends. When it goes on, a cut made by TankWise stops being its own and is
not closed either. Configure it if you have such an automation: it tells
TankWise about a cut even when the automation does nothing TankWise can see.

### Conflicting automations

While TankWise controls the water heater (auto, eco, comfort and holiday
modes), the **Conflicting automations** repair issue lists the enabled
automations that switch the regulator manual mode, its output or the heater
switch, because they would fight the controller. Disable them, or switch
TankWise to shadow mode. To start a boost from a push button, use the
[blueprint](#push-buttons) instead.

Some automations are there for safety and only switch things off. For
example, an automation that opens the heater switch when the regulator
output keeps conducting with the regulator off (a triac stuck conducting).
Add them to **Safety automations** in **Settings → Devices & services →
TankWise → Configure → Installation parameters** and they are no longer
reported; the repair issue is updated at once and disappears when every
remaining automation is listed there. Only add automations that switch the
water heater or the manual mode off: an automation that switches the water
heater on still fights the controller, listed or not. An automation that was
removed or renamed after being listed is simply ignored. The diagnostics
show the conflicting automations and the safety automations side by side.

When the plan turns at risk for a new reason TankWise fires the
`tankwise_heater_plan_at_risk` event (`reasons`, `new_reasons`, `appointments`), for
example to send a notification when the regulator is unavailable before an
appointment that depends on a planned heating.


### Maintenance window

Firmware updates of ESPHome devices (or any restart) leave the probe, the
power meter or the regulator without data for a few minutes, or with values
that do not describe the tank. During a **maintenance window** TankWise keeps
its plan and its safeties, but:

- learns nothing: heater power, heat losses, capacity factor, usable factor,
  stratification, thermostat cut-offs and the demand profile (the window is
  not covered time, and the draws detected in it are not learned);
- counts nothing against the plan: no replan for a deviation or a draw (so no
  rescue recharge), no external order or deviation from a regulator that
  restarts, no hot water shortage, and a safety cut does not count towards
  the repeated cuts repair issue;
- does not enter degraded mode, nor puts the plan at risk, just because the
  probe or the regulator are missing; it still does when the plan is really
  at risk (an appointment or the demand it cannot cover, or an appointment
  within the hour).

A window opens while the **maintenance entity** (inputs options: a script,
input boolean, binary sensor or switch; a script is on while it runs, e.g.
the one that updates every ESPHome device) is on, and lasts the **margin
after maintenance** (10 minutes by default) once it goes off, because devices
reboot after their update. Without an entity it also opens automatically
when a device of the inputs (probe, power, energy, switches, regulator, hot
water meter) becomes unavailable, while it is unavailable up to 15 minutes
and for the margin after it returns, or restarts (its uptime sensor, found on
the same device, goes back: time since boot that falls, or a boot time
that moves later), for the margin after. The uptime sensor is a sensor of
that device whose entity ID ends in `_uptime` (also with the number Home
Assistant adds, as in `_uptime_2`) or whose name is or ends with "Uptime"
("Tank probe Uptime"), with the device class duration or timestamp, or
none. Its unit may be seconds, minutes, hours, days or milliseconds (`s`,
`sec`, `seconds`, `min`, `minutes`, `h`, `hours`, `d`, `day`, `days`, `ms`,
in any case); with any other unit the value is not used and the log says so
once. An outage longer than 15 minutes is
a real outage: the usual rules for unavailable inputs apply. The binary
sensor **Maintenance in progress** shows the window (`source`: `entity`,
`unavailable` or `restart`; `until`; `devices`), and the heating plan sensor
its cause (`maintenance` attribute).

**A window of the tank probe alone does not lose the draws.** When the only
device that keeps the window open is the one of the tank probe, that device
gives TankWise no other input, and the hot water meter and a calibrated
outlet probe have a value, the draws are measured by devices that did not
restart: they are still learned as demand, and a shortage measured at the
outlet is still a shortage (it is notified and raises the margin of the
plan; a shortage that a whole window takes back does neither). What needs the tank probe is still not learned in that window:
thermostat cut-offs, heat losses, heater power, capacity factor,
stratification and the usable factor. The whole window applies, as before,
when another device restarted or is unavailable too, during the maintenance
entity and its margin (a firmware update), when the board of the probe also
carries another input, and without a hot water meter or a calibrated outlet
probe.

### Tank probe health

The tank probe usually sits on its own device. When that device loses its
supply for a moment it restarts in seconds, and Home Assistant shows the
probe unavailable for a fraction of a second; a longer cut leaves the model
frozen and, past 15 minutes, TankWise in degraded mode. The binary sensor
**Tank probe problem** (diagnostic) and the optional notice *Tank probe
problem* (see [Notifications](#notifications)) say so:

- **No data**: the probe is unavailable or unknown for *Tank probe: notify
  after* (5 minutes by default), or stays available but has not reported for
  10 minutes (the limit the controller uses). One notice per outage, also
  during the maintenance window the device itself opens, and one more when
  the probe is back, with how long it lasted.
- **Repeated restarts**: the uptime sensor of the probe's device (found on
  the same device, as for the maintenance window) goes back *Tank probe:
  restarts in 24 hours* times or more (3 by default; 0: never). One notice
  every 24 hours at most. A device without an uptime sensor that can be
  used (see [Maintenance window](#maintenance-window)) cannot be followed
  this way: the attribute `uptime_sensor` of the sensor is then empty, and
  `restarts_24h`, `restarts_7d` and `last_restart` are unknown instead of 0.

Nothing is counted nor notified while the maintenance entity is on or in its
margin (a firmware update restarts the device), nor in the first 5 minutes
after a start of Home Assistant or a reload of the integration; an outage
that goes on after that starts counting then. The attributes of the sensor
say what the outages cost: `minutes_without_data_24h`,
`minutes_not_learned_24h` (without data, or in a maintenance window the
probe's device kept open), `draws_not_learned_7d` and `shortages_ignored_7d`
(draws left out of the usage profile, and shortages not counted, because
they fell in one of those windows), with `restarts_24h`, `restarts_7d`,
`last_restart`, `last_reading` and `last_outage_minutes`. The same data is
in the diagnostics. While the probe gives no data the sensor also carries
`estimate`, the tank as estimated without it (never a measurement), and
what the [backup](#backup-without-the-tank-probe) does. At all times it
carries `backup_ready` and `backup_not_ready_reason`: whether the backup
would act if the probe were lost now, and why not.

## Boost

A boost means "I want hot water now", whatever the reason: guests, a bath,
a heavy day. The regulator goes to manual mode at once, whatever the plan or
the price, in every mode except off (also shadow and holiday). It ends at the
**boost target** (number, 60 °C), at the thermostat cut-off, after the
optional **maximum duration** (number, 90 minutes, 0 for no limit), when a
safety stops the heating, or when it is cancelled. The safeties are never
skipped. Afterwards the plan is computed again with the energy already
stored.

**A boost that is not needed does not start.** If the tank is already at the
boost target, or within 0.5 °C of it (the probe, or the mean temperature the
entities show, whichever is hotter), nothing is switched: the boost switch
stays off with `end_reason: skipped_already_hot`, the
`tankwise_heater_boost_skipped` event fires with the `temperature` and the `target`,
the logbook says so, and a persistent notification explains it ("The water
heater is already at 60.9 °C, above the boost target (60 °C). The boost was
not started."), also sent to the notification targets of the options when
there are any.

While a boost runs, changing the **boost target** number moves the target of
that boost (its start, maximum end and energy stay): the dial of the
[card](#lovelace-card) works this way. The target is never above the
**safety maximum** number.

| Entity / service | Description |
|------------------|-------------|
| Boost (switch, `switch.tankwise_boost`) | **The control for a dashboard.** On starts a boost, off cancels it, and its state is the boost's own: on exactly while a boost runs, off the moment it ends, whatever the reason. Same attributes as *Boost active* |
| Boost active (binary) | On while a boost runs. Attributes: `target_temperature`, `start`, `expected_end`, `deadline` (the maximum end), `minutes_left`, `energy_kwh`, `cost` and, once it has ended, `end`, `end_temperature` and `end_reason` (`reached_target`, `thermostat_cutoff`, `deadline`, `safety`, `cancelled` or `skipped_already_hot`). The last boost stays in the attributes until the next one starts |
| Boost (button) | Starts a boost; pressed while it runs, cancels it (one push button does both). Kept for automations and push buttons |
| Cancel boost (button) | Cancels the boost |
| Boost target, boost maximum duration (numbers) | Defaults of the switch and the button |
| `tankwise_heater.boost` | Optional `temperature` or `liters` (litres at the shower temperature that must be available) and `duration` (minutes) |
| `tankwise_heater.cancel_boost` | Cancels the boost |

Events `tankwise_heater_boost_started`, `tankwise_heater_boost_finished` (with `reason`:
`target`, `thermostat`, `duration`, `safety` or `cancelled`, energy and cost)
and `tankwise_heater_boost_skipped` (`temperature`, `target`) can drive
notifications or dashboards.

**On a dashboard, use the switch** (a tile or an entity row of
`switch.tankwise_boost`), or the Boost button of the
[card](#lovelace-card), rather than the two buttons. A button entity has no
state of its own: Home Assistant shows when it was last pressed, which says
nothing about whether a boost is running. The switch is on while the boost
runs and shows how the last one ended.

By default a boost does not change the usage profile, because its reason can
be anything; the draws after it are learned as usual. The option **Count a
boost as a hot water shortage** raises the forecast around the time of each
boost, like after a shortage.

### Push buttons

Any device can start a boost with an automation that presses
`button.tankwise_boost` or calls `tankwise_heater.boost`. The
[`boost_from_button.yaml`](blueprints/automation/tankwise/boost_from_button.yaml)
blueprint does it without writing YAML: choose the trigger (a device trigger
of a ZHA, Zigbee2MQTT, Z-Wave or Shelly button, an event...), the action
(toggle, start only or cancel only) and optionally a temperature and a
duration. Import it from **Settings → Automations & scenes → Blueprints →
Import blueprint** with its GitHub URL.

## Lovelace card

![TankWise card: hot tank at rest](images/card/card-hot-dark.png)

`tankwise-card` draws the tank as the model sees it: the water in layers with
their temperatures, the comfort boundary, what is available for a shower, the
target temperature on a dial, the next appointment, the heating and the
actuator. It comes with the integration: TankWise serves it and adds it to
the dashboard resources by itself, so it is in the card picker as **TankWise**
as soon as the integration is set up.

| Tepid, stratified, plug | Heating with surplus | Manual boost |
|---|---|---|
| ![Tepid tank](images/card/card-tepid-dark.png) | ![Solar heating](images/card/card-solar-dark.png) | ![Boost](images/card/card-boost-dark.png) |

| Light theme | Phone (360 px) |
|---|---|
| ![Light theme](images/card/card-tepid-light.png) | ![Phone](images/card/card-tepid-mobile.png) |

```yaml
type: custom:tankwise-card
entry_id: 01JABCDEFGHJKMNPQRSTVWXYZ0   # chosen in the visual editor
```

Choosing the TankWise entry is all it needs: every entity is found from the
entry, also after renaming them.

While the tank probe gives no data the header says *No probe*, or *No
probe: heating with the backup* when the
[backup](#backup-without-the-tank-probe) heats; the tank and the figures
stay empty, because an estimate is never shown as data.

| Option | Default | Description |
|--------|---------|-------------|
| `entry_id` | first entry | The TankWise entry (water heater) to show |
| `title` | "Water heater" / «Termo» | Title of the card |
| `theme` | `glass` | `glass`: the dark design, whatever the theme; `auto`: the colours of the Home Assistant theme (light or dark) |
| `size` | `full` | `full` or `compact` (smaller tank, no tiles, one line per row) |
| `language` | `auto` | `auto` (the language of the user), `en` or `es` |
| `show_dial` | `true` | The target temperature dial |
| `show_appointment` | `true` | The next appointment row |
| `show_heating` | `true` | The heating row |
| `show_boost_button` | `true` | The **Boost** / **Cancel boost** button of the heating row (never shown with `dial_readonly`) |
| `show_actuator` | `true` | The actuator row (never shown without an actuator) |
| `show_footer` | `true` | Cost of today and hot water shortages of the last 7 days |
| `dial_readonly` | `false` | The dial only shows the target: no boost from the card |
| `animations` | `true` | Sheen on the water, bubbles and glow; always off when the browser asks for reduced motion |
| `entities` | none | Replaces any entity the card found, by key: `tank_temperature`, `available_liters`, `charge`, `target_temperature`, `actuator`, `mode`, `plan`, `plan_at_risk`, `boost_active`, `boost_switch`, `boost_target`, `boost_duration`, `max_temperature`, `boost`, `cancel_boost`, `cost_today`, `water_shortages_7d` |

The card works in sections and masonry dashboards, in English and Spanish
(the language of the user), and tapping a block opens the details of its
entity. Tapping a layer of the tank shows its temperature and litres.

**The tank.** The layers are the profile of the *Modelled temperature*
sensor, coloured from blue (10 °C) through teal (38 °C) and amber to red
(66 °C and above). The dashed line is the comfort temperature, and its
label says so (*Comfort 38 °C*, in two lines where the tank is too narrow for one): it is a
threshold, not the temperature of the water. The water under the line,
hatched, is too cold to use. Both connections are under the tank,
as in a vertical electric water heater seen from the front: the hot water
outlet on the left, which takes the water from the top through its dip tube,
and the cold water inlet on the right. The pill under the outlet is the
outlet temperature, in the colour of the top layer, and the blue one under
the inlet is the mains water; tapping either opens its entity. The element
glows while it heats. The shape follows the volume: a 50 L tank is squatter than a
150 L one.

**The dial and the boost.** The dial shows the *Target temperature* sensor,
from 30 °C to the safety maximum: the arc is filled up to the temperature of
the tank now, and the stretch from there to the target is red while the
element heats. Above the figure it says whose target it is, *Plan*, *Boost*
or plain *Target*, and under the dial who decides and when: *TankWise ·
idle*, *Plan target · 04:10–04:55* (the slot of the plan the target applies
to), *TankWise · heating*, or *Manual boost*. Drag the knob, press **−** /
**+** or use the arrow keys to ask for a boost to that temperature: after a
3 second countdown, which can be cancelled, the card writes the *Boost
target* number and turns the *Boost* switch on, so the boost is the same as
from that switch: it ends at the target, at the thermostat cut-off, after
the *Boost maximum duration*, on a safety or when cancelled, and never goes
above the safety maximum. While a boost runs, moving the dial changes its
target, and tapping the centre offers **Cancel boost**. With
`dial_readonly: true` the dial only shows.

**While a boost runs** the dial says *Boost* with the target of the boost
itself, not the plan's, and the heating row reads *Boost until 60 °C* with
the time left and the real power under it (*~12 min left · 1,500 W*; all on
one line in the compact card).

**The Boost button.** The heating row has one button for the boost, on the
*Boost* switch: outlined **Boost** when there is none, filled **Cancel
boost** while one runs. After a press it is disabled until TankWise answers
(5 seconds at most), so pressing again does nothing. If the tank was already
at the boost target, the card says so for a few seconds (*Already at
60.9 °C · boost not started*).

## Solar surplus and anti-legionella

**Solar forecast.** Choose one or more forecast entries in the inputs
(Forecast.Solar, Solcast or Open-Meteo Solar Forecast: the same hourly
forecast the Energy dashboard uses; several entries, e.g. one per roof
plane, are summed). The plan counts on the expected surplus: the forecast
minus what the house uses at each hour. That part is learned for each hour
of the day from the grid export and from what the water heater took from
the surplus, so it also corrects the bias of the forecast. Until an hour is
learned, 0.25 kWh of house consumption is assumed.

**Automatic compensation cap.** With simplified compensation (Spain, PVPC)
the surplus of a billing period is paid at the injection price of each hour,
but never more than the energy term of that period's bill. With the grid
import and export energy sensors and the injection price among the inputs,
TankWise adds up, hour by hour, the compensation (export × injection price)
and the energy term (import × purchase price) of the billing period, and
projects both to its end with the hourly rate of the last 14 days. When the
projected compensation exceeds the projected energy term, that excess would
be exported for nothing: the plan takes that much surplus for free (the
first slots with expected surplus, value 0, until it covers the excess at
their injection price) and values the rest at the injection price as usual.
The past hours of the period come from the recorder statistics at every
start. The **Surplus compensation this period**, **Energy term this period**
and **Compensation cap margin** sensors (projected energy term minus
projected compensation; negative: over the cap) show it, with the projection,
the margin so far and the surplus over the cap as attributes. The period
starts on the **Billing period start day** (advanced parameter, 1: the
calendar month). The **Surplus compensation cap reached** switch still
forces the cap by hand (all the surplus free).

The energy term is estimated with the purchase price sensor as it is. The
PVPC (REE indicator 1001) includes the access tolls and charges of the
energy term, which cannot be separated from it. If your bill caps the
compensation at the energy term without them, set the advanced parameter
**Energy term factor for the compensation cap** (1.0 by default), which
multiplies the computed energy term. To calibrate it with a bill:

1. Take the energy term of a bill (the amount the compensation is limited
   to), and its billing period.
2. Over that same period, read the **Energy term without the factor**
   attribute of the **Energy term this period** sensor (on its last day; or
   with the factor at 1.0, the sensor itself).
3. Factor = energy term of the bill ÷ that value. For example 38.20 € ÷
   54.60 € = 0.70.

**Selling the surplus.** With the regulator output switch (FreeDS "PWM
enabled") among the inputs, when the injection price pays more than heating
later costs (by at least 0.03 €/kWh, for the uncertainty of the forecast)
the plan lets the surplus go to the grid: the output is switched off, and
switched on again afterwards and before any heating. Logged in the logbook.

**Coordination with other loads (SolarSplit).** The **Requested power**
sensor (W) says what TankWise asks for now. While TankWise holds the
actuator on (a boost, the guardian, a heating of the plan) it is the power
of the element, from the grid; otherwise it is the surplus the plan wants.
Attributes: `source` (`boost`, `guardian`, `grid`, `surplus` or `none`),
`surplus_w` (the surplus wanted, 0 during a grid heating) and its
`priority`: `high` when the plan needs that surplus for hot water (without
it, it would heat more from the grid before the next appointment), `low`
when it only fills the tank. The `tankwise_heater_power_request` event carries the
surplus wanted and its priority, and fires when either changes, so a
surplus manager can share the surplus between loads; a boost does not
change it.

With SolarSplit, choose its **Reserved surplus** sensor as the *Reserved
surplus* input: SolarSplit reserves part of the surplus for loads ahead of the
water heater (the pool pump, until its daily minimum), and the plan subtracts
it hour by hour from the expected surplus. It reads the attribute
`hours_if_not_urgent` (the reserve as if the water heater were not urgent;
`hours` with older versions). SolarSplit gives the water heater priority 1
while **Plan at risk** is on, so when the plan with the reserve is at risk
and the whole surplus would cover it, TankWise counts on the whole surplus
(no grid bought for sun that will come) and keeps **Plan at risk** on with
the reason `solar_priority`, so the priority holds; it drops when the plan
no longer needs it.

### Solar forecast correction and grid allowance

**The forecast follows the real production.** With the *Solar production
power* input (the power of the panels now), TankWise compares what the
panels gave in the last hour with what the forecast said for that time and
multiplies the forecast of **the rest of today** by that ratio, smoothed
over some ten minutes and kept between 0.5 and 2. A clear day with a
cautious forecast then stops buying energy the sun is about to give, and a
covered one stops counting on sun that is not coming. The factor starts at
1 every day, needs a quarter of an hour of production to move, and goes
back to 1 when the sensor is lost. Without the sensor nothing is corrected.

The plan is made again every 15 minutes with the factor of that moment.
Between two plans, a new one is made when the real production stays more
than 30 % away from what the plan in force counted on for 15 minutes
without a break (advanced options *Solar forecast: deviation for a new
plan* and *time of the deviation*; 0 % switches it off), at most once every
30 minutes for this reason. A production that goes in and out of the
threshold asks for nothing. The **Heating plan** sensor shows the factor
the plan counts on (`solar_forecast_factor`), the surplus expected hour by
hour, already corrected (`expected_surplus`), and the surplus expected
during each grid heating (`expected_surplus_kwh`).

The house consumption of each hour is still learned against the forecast
as it comes, as before.

**Grid allowance.** A planned grid heating in manual mode runs the element
at full power whatever the sun does. With the *Regulator grid target* input
(the number with the grid power a diverter aims at in automatic, e.g.
−50 W) and *Use grid allowance during solar hours* on (the default), a
planned grid heating in a slot with expected surplus runs differently: the
regulator **stays in automatic** and its grid target is raised to the
import the plan allows, the heater power less the expected surplus
(already corrected). With a 1600 W element and 870 W of surplus expected,
730 W:

| | Manual mode at full power | Grid allowance of 730 W |
|---|---|---|
| The sun there was expected (870 W of surplus) | 1600 W to the tank, 730 W imported | The same |
| More sun (1210 W of surplus) | 1600 W to the tank, 390 W imported | The same |
| Another load comes on (1900 W) | 1600 W to the tank, 2290 W imported | 40 W to the tank, 730 W imported |
| A cloud | 1600 W to the tank, more imported | Less to the tank, 730 W imported |

The allowance limits the import **at the cost of giving the tank less
energy than planned** when there is less sun than expected or another load
takes it. The next plans see a colder tank and plan again, and the
[guardian](#guardian) still heats at full power before an appointment that
is not covered.

- When the heating ends or is cancelled the original target is put back,
  and the order is repeated every minute until the regulator shows it. The
  original value is saved at once: after a restart, or when the integration
  is unloaded in the middle of a heating, it is put back at start-up or on
  unload. A raised target never outlives its heating.
- The target follows the plan: it is sent again when a new plan moves the
  allowance by 50 W or more.
- **Manual mode at full power, as always**, when: there is no *Regulator
  grid target* or the option is off; the slot expects less than 100 W of
  surplus; the heating is a rescue recharge, a boost, the guardian or the
  degraded rule; the regulator is not available, does not take the value
  (out of the limits of the number, or not shown 30 seconds after the
  order; manual mode then for the rest of that heating).
- In a **cooperative session with SolarSplit** the allowance is agreed with
  it first, because SolarSplit would take the import for a lack of surplus
  and switch other loads off, and its limit of the regulator would hold the
  import back. TankWise sends `grid_allowance` (the watts, the end of the
  heating run and its id) when the heating starts and again every minute.
  While it is in force SolarSplit does not count that import against the
  loads behind the water heater, does not hand out the power the heater
  leaves free and raises the limit of the regulator by the allowance.
  SolarSplit may accept less than asked because of the power limit of the
  house: TankWise then uses what was accepted. When the heating ends
  TankWise releases the allowance. **Manual mode at full power** when
  SolarSplit says no (the power limit of the house, shadow mode, paused,
  the water heater not managed), ends the allowance, does not answer in 30
  seconds, or is older than 0.14.0 and does not know the message. While the
  answer is awaited the regulator stays in automatic with its own target.
- Away there is no grid heating, so there is nothing to allow.
- The **Requested power** sensor asks for the allowance, not for the full
  power, while it lasts.

### Cooperative mode with SolarSplit

TankWise works on its own. When SolarSplit is installed too and manages the
same water heater (they share an entity of the regulator, such as its mode
select, or entities of the same regulator device), the two integrations can
work in **cooperative mode**: TankWise keeps hot water covered at the lowest
cost and SolarSplit runs the house's loads on the surplus, without stepping
on each other. The contract between them is
[docs/coordination-protocol.md](docs/coordination-protocol.md).

- Cooperative mode is **off by default** (*Options → Parameters → Cooperative
  mode with SolarSplit*). When SolarSplit is found on the same water heater,
  a repair notice says it can be enabled; TankWise never enables it by itself.
  It must be enabled in both integrations.
- They talk through `energy_coordination` events on the Home Assistant bus: a
  hello with the protocol version, and a heartbeat every 60 s. Without a
  heartbeat for 5 minutes the mode is `degraded` and TankWise goes on alone;
  when SolarSplit comes back (a reload, a restart) they greet each other
  again and the mode is restored without any action.
- No version of the protocol in common: each one works on its own and a
  repair issue asks to update them.
- In a cooperative session the two exchange data messages. TankWise sends
  the water heater's need (energy and target before the next appointment),
  its capacity now (0 W when the tank is full; whether the tank takes heat
  now, and the learned power of its element), its urgency (`critical` while
  the plan puts hot water at risk, `soon` while it needs the sun), the value
  of the sun per hour and its planned grid heating. SolarSplit sends the solar
  state, the power margin, the sun allocated to the heater and the expected
  and reserved surplus per hour.
- TankWise also asks two things of SolarSplit (0.14.0 or later), each
  answered with a `request_result`: the **grid allowance** of a planned
  grid heating in hours with sun (see [Grid
  allowance](#solar-forecast-correction-and-grid-allowance)) and **no sun
  for an empty home** when *Heat with the sun with the home empty* is off
  (see [Home away](#home-away)). The **Coordination** sensor shows both
  and the answers in its attributes `grid_allowance` and `solar_opt_out`.
- TankWise then plans with the reserve SolarSplit sends instead of reading
  the *Reserved surplus* input, and SolarSplit takes the heater's urgency from
  TankWise's message instead of *Plan at risk*. TankWise still writes the
  regulator's mode and manual switch as in independent mode.
- SolarSplit (0.9.1 or later) also takes from TankWise whether the tank takes
  heat: while the thermostat is open the loads behind the heater (an EV
  charger that follows the surplus, for example) get the surplus at once, and
  when it closes again the heater gets its place back even if another load is
  using the whole surplus. TankWise does not see the thermostat: after a
  cut-off it says the tank takes heat again when the element draws power, or
  when the tank is the reclose margin below its cut-off temperature. That
  margin is 3 °C at first and is then learned from the recloses observed
  while heat was on offer and no hot water was drawn (attribute
  `reclose_margin` of the *Thermostat cut-off temperature* sensor).
- Outside a cooperative session (SolarSplit not installed, cooperative mode
  off, or `degraded`) none of this is used: the *Reserved surplus* input and
  *Plan at risk* work as described above. The **Coordination** diagnostic
  sensor shows the state and, in `data_received`, when each message last
  arrived.

**Anti-legionella** (switch, on by default). A cycle is any period of 60 °C
or more for an hour, read by the tank probe itself (not the model), whatever
heated it: the sun, a grid heating or a boost. The last cycle is the end of
that period (a sunny afternoon above 60 °C from 12:00 to 17:00 counts from
17:00), and a restart does not break a period. The **Last anti-legionella
cycle** sensor shows it, with the deadline (7 days later), the
`last_period` (start, end, peak), the `current_period`, and
`temperature_source: probe` with the `probe_entity`. Two days before the
deadline, the plan adds a target of 61.5 °C (limited below the thermostat
cut-off) after an hour with expected surplus before the deadline (the one
whose surplus is worth least exported). Only when no sun is expected before
the deadline is it heated from the grid, at the cheapest hour, and not while
the deadline is still beyond the 36-hour horizon (the sun may yet come).
When the tank reaches 60 °C for an hour by itself (e.g. on sunny days),
nothing extra is heated. With the home away the weekly cycle follows the
option *Anti-legionella with the home empty*: see [Home away](#home-away).

### Home away

The home is **away** while the *Home occupied* entity is off, or while the
mode is **Holiday**. Both behave alike. An occupancy entity that is unknown
or unavailable is an occupied home.

- **No grid.** While away the plan has no demand, no appointments, no
  reserve, and it buys nothing from the grid: not for the tank, not for the
  anti-legionella cycle. Keeping at 60 °C a water nobody will use is money
  and wear for nothing. A boost still heats, and so do the safeties.
- **Anti-legionella with the home empty** (Options → Parameters):

  | Value | While away |
  |-------|------------|
  | Off (default) | No cycle is planned. The tracker keeps watching the probe: if the sun takes the tank to 60 °C or more for an hour, it counts as a cycle |
  | Sun only | The cycle is planned only at the end of an hour with enough expected surplus (70 % of the heater power in each of its slots), before the deadline or, once the deadline is past, in the next such hour. Without sun it is not done and it never moves to the grid |
  | As usual | The weekly cycle is planned as with the home occupied, but only the sun can do it: the plan has no grid while away |

  One logbook entry says which policy applies when the home is left; nothing
  is repeated while the absence lasts.
- **Return cycle** (*Anti-legionella cycle on return*, on by default). What
  protects is a cycle right before the water is used again. When the home
  is occupied again (or the Holiday mode ends) and the last cycle is more
  than 7 days old, the next plan takes the tank to the cycle's target
  (61.5 °C, limited below the thermostat cut-off) with the grid allowed: as
  soon as possible and so that the hour at 60 °C or more is over before the
  first appointment, in the cheapest or sunniest hours of that margin
  (within 6 hours when no appointment is in sight). With no time before the
  first appointment it is done as soon as possible; the appointment is
  kept. Until the probe has done the hour, the **Anti-legionella status**
  sensor says `return_pending`; then the logbook says so and the notice
  *Return cycle done* (choose it in [Notifications](#notifications)) asks
  to let the hot water run at every tap for a couple of minutes before the
  first shower. If the home is left again first, the cycle is dropped and
  the next return decides.

  **Switch the occupancy entity on before you arrive** (some hours ahead,
  from the phone or with an automation on the way home) to find the water
  already treated.
- **Heat with the sun with the home empty** (on by default: it is free).
  Off, TankWise switches the *Regulator output switch* off for the whole
  absence, in the modes that act, and on again on return; only an output
  that was on is switched, so one that was already off stays off. The plan
  then counts on no surplus, so *Sun only* plans nothing. Without that
  switch the option does nothing. A boost always switches the output
  on and heats.

  In a **cooperative session with SolarSplit** (0.14.0 or later) TankWise
  does not touch the output: it tells SolarSplit that the water heater
  wants no sun (`solar_opt_out`, sent again every minute). SolarSplit then
  closes the power limit of the regulator, reserves nothing for the water
  heater and gives the surplus to its next loads or to the grid; no
  *Regulator output switch* is needed. The refusal never holds a heating
  from the grid back: TankWise withdraws it before a boost, the guardian,
  a rescue or the anti-legionella cycle of the return, and when somebody is
  back. If SolarSplit cannot do it (shadow mode, paused, the water heater
  not managed) or does not answer in 30 seconds, TankWise switches the
  output off itself as it does alone, and hands over when SolarSplit
  accepts. With an older SolarSplit the option does nothing in a
  cooperative session, as before. In `degraded` TankWise is alone and
  switches the output off.

Days away are still not learned from, as before.

## Services

| Service | Description |
|---------|-------------|
| `tankwise_heater.replan` | Computes the heating plan now. Optional `config_entry_id`. |
| `tankwise_heater.get_plan` | Returns the whole heating plan, slot by slot (response only). Optional `config_entry_id`. |
| `tankwise_heater.boost` / `tankwise_heater.cancel_boost` | Starts or cancels a boost (see Boost). |
| `tankwise_heater.reimport_history` | Imports the recorder history of the last days again and merges it with what was learned (also the "Import history again" button). Optional `config_entry_id`. |
| `tankwise_heater.reset_learning` | Forgets the heat losses (`part: losses`), the usage profile (`part: demand`), the water heater (`part: tank`) or everything (`part: all`, default). Optional `config_entry_id`. **Administrators only**: another user gets an authorisation error and nothing changes. Automations and scripts can call it. See *Replacing the water heater*. |
| `tankwise_heater.discard_last_cutoff_sample` | Forgets the last learned thermostat cut-off temperature and computes the cut-off again. Optional `config_entry_id`; returns the sample removed and those left. |
| `tankwise_heater.discard_cutoff_sample` | Same for one sample, given by `value` (°C, the closest within 0.5 °C) or `index` (0 = oldest, −1 = newest). The samples are the `samples` attribute of the cut-off temperature sensor. |
| `tankwise_heater.reset_usable_factor` | Forgets the learned useful litres factor (`k_use`). Until it is learned again: the *Default useful litres factor* parameter (0.85) with the probe in the thermostat's sheath, 1.0 with the probe at the top. Returns the samples removed and the factor in use. |
| `tankwise_heater.reset_outlet_calibration` | The outlet probe was moved or replaced: forgets its gain and calibration samples. The probe is not used until it has two samples again (also the diagnostic button *Reset outlet probe calibration*); its readings before the reset are never used again, not even by a history import. With `immersion: true` (a probe in direct contact with the water) it is calibrated at once with a gain of 1.0 and keeps learning: the diagnostics warn (`immersion_mismatch`) when the samples stray from 1.0 by more than 5 %. Optional `config_entry_id`; returns the samples removed and the gain in use. |
| `tankwise_heater.reset_cutoff_calibration` | The tank probe was replaced (for example a thermocouple by another sensor): forgets the learned thermostat cut-off and what was measured with that probe (its offset over the water delivered). Heat losses, heater power, usage profile, usable factor and mains water temperature are kept. Also the diagnostic button *Reset cut-off calibration*. Optional `config_entry_id`; returns the samples removed. See *Replacing the tank probe*. |
| `tankwise_heater.mark_atypical_day` / `tankwise_heater.unmark_atypical_day` | Leaves a day out of the usage profile and of the litres suggested for the appointments, or uses it again (see [Guests and atypical days](#guests-and-atypical-days)). Optional `date` (today by default) and `config_entry_id`; returns whether anything changed and the days marked. |
| `tankwise_heater.invalidate_flow_data` | Marks the hot water meter data between `start` and `end` as not valid (e.g. a loose wire of its pulse module). In that interval the draws are estimated from the probe, as without a meter, and nothing is learned: the draws are left out of the usage profile, the days touched are forgotten, and the stratification (probe and outlet), useful litres and heat loss samples taken in it are removed. A history import respects it. Times without a zone are local. Optional `config_entry_id`; returns what was removed. |

### A failing hot water meter

TankWise checks the meter against the probes. With the probe in the thermostat's sheath, after a full charge the probe drops clearly only when about *probe volume below* × volume litres have been drawn; with an outlet probe, the outlet above 40 °C and steady for 4 minutes or more (never more than 0.5 °C below its highest reading, so the pipe cooling after a shower does not count) means at least 2 L/min. When the meter counts less than 40 % of that twice within 24 hours, it is taken as failing: a repair issue is raised and the draws are estimated from the probe until a check where the meter counts at least 70 % (it then clears by itself) or until the data are invalidated with `tankwise_heater.invalidate_flow_data`. The check with the probe in the sheath needs a full charge that is still intact: a reheating after it (a rescue recharge, the surplus) leaves that charge unchecked, since the litres counted would no longer be those drawn from a full tank; and the litres counted since the full charge are kept across restarts of Home Assistant.

### Replacing the water heater

Call `tankwise_heater.reset_learning` (as an administrator) with `part: tank` right
after installing the
new one, with its `volume` (L), `rated_power` (W) and initial
`cutoff_temperature` (°C) if they change (they replace the ones in the
options; power and cut-off are then learned). It forgets everything that
depends on the tank: heater power, heat losses, capacity and usable factors,
cut-offs (also the discarded ones), stratification and the hot layer. It
keeps the usage profile (litres and kWh), the past draws, the solar model,
the compensation cap, the prices and the appointments. The stored energy is
taken again from the probe, and the model status is `learning` (reason
`tank_reset`) until a heating reaches the new thermostat cut-off. A later
history import learns the tank only from the replacement on, and the usage
profile from the whole history. Open a maintenance window while you swap it,
so the hours without the tank are not learned.

### Replacing the tank probe

Call `tankwise_heater.reset_cutoff_calibration` (or press *Reset cut-off
calibration*) right after replacing the probe of the tank, for example a
thermocouple in the thermostat's sheath by a more accurate sensor. Another
probe reads the same thermostat cut-off at a different temperature, so the
cut-off samples and the offset of the probe over the water delivered are
forgotten. Everything else is kept: heat losses, heater power, capacity,
usable factor, stratification, mixing, the usage profile, the draws and the
mains water temperature. The model status is `learning` until a heating
reaches the thermostat cut-off again (the cut-off calibration does it by
itself within the days set).

## How the tank model works

- **Energy and litres.** `C = V · 0.001163` kWh/K. Stored energy
  `E = C · (T − T_mains)`. The incoming cold water mixes with the hot water,
  so only the heat above the comfort temperature is usable: useful litres at
  the shower temperature `L = k_use · V · (T − T_comfort) / (T_shower − T_mains)`,
  with `k_use` learned from real shortages. Once the tank is known to be
  stratified the water leaves hot while cold water fills the bottom. Its
  profile is estimated from the mean (the energy), the water at the top (the
  outlet probe, or the last charge less the losses and the slow mixing at
  rest, learned from the outlet) and the mains water: linear from the top
  down. Only the layers at least 2 °C above the shower temperature are
  useful (advanced option *Useful water margin over the shower
  temperature*), each litre giving `(T_layer − T_mains) / (T_shower − T_mains)`
  litres at the shower temperature, times `k_use`. A tank above that counts
  all its energy above the mains water, as before; a tepid one, only its
  warm top or nothing. Shortages are still the outlet below the comfort
  temperature. The same count is used for the appointments, the plan
  and its risk; after shortages the plan adds a margin of 10 L and 2 °C on the
  useful layers (up to 30 L and 6 °C), which goes back down after three
  draws in a row without one.
  How it is known (attribute `stratification_basis` of the estimated outlet
  temperature):
  - **With an outlet probe** (`outlet`): at the end of each draw of at least
    10 % of the volume (not while heating), the outlet still at least 2 °C
    above the modelled mean temperature; the median of 3 or more draws
    decides (`outlet_stratification_margin`). A mixed tank delivers its mean.
  - **With an outlet probe and the probe in the thermostat's sheath**, until
    those 3 draws (`sheath_ratio`): the probe, low by the cold water inlet,
    falling at least 1.25 times what a mixed tank's would.
  - **Otherwise** (`probe_ratio`, as before): at least 3 metered draws with
    the probe falling at most 80 % of a mixed tank.
- **Losses.** `P = UA · (T − T_ambient)`. UA is learned by recursive least
  squares from the slope of the probe over rest windows of at least two hours
  (no heating, no draws), within 0.3–3 W/K.
- **Effective capacity.** The probe is at the top of the tank, so it does not
  see all the energy. The factor `k_cap` (initially 0.9) is learned by
  comparing the heating energy with the probe rise in heatings without draws.
- **Heating power and thermostat.** The full heater power is learned from the
  power sensor. A thermostat cut-off is detected when the regulator asks for
  power (manual mode on, or PWM output above 10 %) and the power stays below
  50 W for 3 minutes; that instant is captured from state changes, so an
  automation that switches the manual mode off afterwards does not hide it.
  Its mode, output and manual mode are checked only up to the drop: from one
  minute before it they must show it was asking for power (an output falling
  to 10 % or by 30 points just before means the regulator stopped it). After
  the drop, only the regulator becoming unavailable or restarting (up to
  three minutes: its entities take about two minutes to be reported
  unavailable after a power cut) discards it; a mode or output change after
  it is a consequence of the cut-off. One exception: an output stop reported
  within a minute of the drop is the regulator's own stop arriving late,
  unless it first asked for more power (output up to 95 %, or 10 points more,
  or the manual mode on; or, already at 95 % or in manual mode at the drop,
  held there for 5 s), which is what a regulator does when the thermostat
  cuts off. The sample is the probe's temperature, and the model is set full
  at it. Until a cut-off is learned it must be within 12 °C below the
  configured one; afterwards, within 4 °C of the known cut-off. The model
  never goes beyond the highest cut-off observed, or the highest probe
  reading with the element still drawing power if higher, + 1 °C (the
  configured cut-off until one is observed), and the plan never beyond the
  cut-off. The sample is the highest probe reading from the power drop to
  the confirmation (the lower of two consecutive readings): the probe in the
  sheath keeps rising a little after the cut. The cut-off is learned also in
  an interval where the hot water meter was not valid.
- **Draws.** Every minute the observed change of the filtered probe is
  compared with the predicted one. A draw starts when the residual
  accumulated over 10 minutes falls below −1 °C and ends when it stays close to
  zero for 5 minutes. Its energy is `C · ΔT_residual / k_cap`.
- **Hot water meter.** With a meter at the outlet the draws are measured,
  not estimated: a draw starts with the first litre and ends after 3 minutes
  without another one (single pulses are grouped; while the flow rate is
  above zero it goes on). Its energy is
  `litres · 1.163 Wh/(L·K) · (T_out − T_mains)`, with `T_out` the tank
  temperature when it started: in a stratified tank the water leaves hot
  nearly the whole draw, so the drop of the probe does not lower it. The
  litres are counted even while the probe is unavailable. The model learns
  the stratification from the pair "metered energy / probe drop" (draws that
  would lower a mixed tank at least 4 °C, without heating): how much of the
  drop reaches the probe, by temperature. With it the model keeps the energy
  that left although the probe at the top hardly falls, and a heating to the
  cut-off mixes the tank again. The probe only corrects the model beyond 1 °C
  (resolution and noise of a thermocouple). Measured draws are never scaled
  by the energy reconciliation, so `k_use` is learned from exact energies.
  Without a meter nothing changes.
- **Usage profile.** Each complete day (at least 20 h observed, home
  occupied) is stored as the energy drawn in its 96 slots of 15 minutes (and
  the litres, when a hot water meter measured the whole day). The
  forecast uses the last 16 days of the same type, recent ones weighing more
  (half-life of three weeks). Percentiles are taken on the cumulative curve
  of each day, not slot by slot: the P90 of a day is a "strong" day, and
  showers that move by 15 to 30 minutes do not count twice. A draw that left
  the water below the comfort temperature raises the forecast of its time of
  day by 20 % for two weeks. With the home unoccupied the forecast is zero.
- **Energy reconciliation.** The upper probe sees a shower late and too
  small while the cold water stays at the bottom, and too large when the cold
  front reaches it. After each heating the tank is mixed, so the energy
  balance between two settled heatings gives the energy really drawn and the
  draws in between are scaled to it (only the estimated ones). A drop of more than 1 °C beyond the
  losses over an hour at rest is recorded as a slow draw.
- **Hot water shortage.** A draw that took the probe at least 1.5 °C below
  the minimum comfort temperature; with an outlet probe, the outlet below
  comfort while the water flowed. A small draw is not a shortage: it counts
  only with at least the *minimum litres* below comfort (3 L by default) or,
  with an outlet probe, the *minimum missing energy* (50 Wh). With an
  immersion outlet probe the readings before the purge of the pipe never
  count (2 L at 25.9 °C right after a recharge is the water that was resting
  in the pipe, not the tank). The candidates not counted are kept in the
  diagnostics with their reason (`not_purged`, `below_minimum`), and they do
  not raise the margin after shortages.
- **Immersion outlet probe: measured draws.** A probe in the water of the
  outlet (declared with `tankwise_heater.reset_outlet_calibration` and `immersion`)
  reads the tank only while water flows and once the pipe is purged; at rest
  it drifts to the room. So in each metered draw:
  - the purge ends when the reading is steady at a temperature that can be
    hot water (or after the litres of the advanced option *Outlet pipe
    purge*; never steady: after 8 L, or 1.25 times the longest purge measured);
  - the energy delivered is measured from there on,
    `Σ litres · 1.163 Wh/(L·K) · (T_out − T_in)`, with `T_in` the inlet of
    this same draw when the inlet probe found it steady, else the learned
    mains temperature. It is published in the *Last draw* sensor;
  - the model is reconciled: the hottest water of the draw was the top of
    the tank, so the mean before it was at most that, and the mean now at
    most that less what the draw took out;
  - the useful litres the model promised when the draw started are compared
    with what was served (*Model accuracy* sensor).
  Its calibration samples (the first long draw after a thermostat cut-off)
  need a cut-off seen with heat on offer, less than 12 h before, no more than
  10 L drawn since and a draw of at least 10 L without reheating, so they are
  few: one every few days. With the tank probe in the thermostat's sheath
  they measure how much that probe reads above the water (4.8 °C on a
  thermocouple: 64.6 °C expected, 59.8 °C delivered). The mean of a full tank
  is the cut-off less that offset.
- **The probe in the sheath as an anchor.** A probe in the thermostat's
  sheath is a point of the profile, at the share of the volume below it. It
  holds the model from below all the time, and at rest (30 minutes without
  draws or heating) its deficit under the mean fades as the tank mixes: a
  quiet night gives the time constant of the mixing without waiting for two
  draws.
- **Realistic useful litres.** `k_use` is never above 0.95 (some hot water
  always mixes with the cold water entering) and a lower bound cannot raise
  it above the default until an exact sample exists. A tepid tank gives a
  smaller share of its profile than a hot one: with the probe in the sheath,
  half of `k_use` with the top up to 8 °C above the shower temperature and
  all of it from 18 °C, until samples near that temperature are learned (a
  tank at 43.9 °C with the top at 48 °C promised 74 L and ran cold after
  30 L). The mean of the model never exceeds the learned cut-off (less the
  probe offset) by more than 0.5 °C. A full 100 L tank at 60 °C with the mains at 16 °C
  gives about `100 · (60 − 16) / (40 − 16) · 0.85 ≈ 156` shower litres.
- **Two layers after a draw** (probe in the sheath and a hot water meter).
  The cold water that comes in stays at the bottom and the water above it
  stays as hot as it was, so the tank is kept as a cold layer under a hot
  one, not as a slope:
  - the *cold layer* is the litres drawn since the tank was last mixed (a
    heating that brings the bottom up to the top, a thermostat cut-off, or
    the mixing of some hours at rest). Its temperature is what the energy
    leaves for it; with less energy than those litres explain, the
    thermocline is higher than counted;
  - the *hot layer* is set by the outlet: the last steady reading of each
    draw long enough to purge the pipe. A reading above the model always
    counts (the probe never reads more than the water); one below it only
    once the draw has run 3 L and the outlet has settled: readings of
    flowing water for at least 30 seconds, and no more than 0.5 °C of rise
    over the last 30. Before that the pipe and the fitting are still warming
    up, however steady two readings in a row look (a 2 L draw read 51.6 °C
    nine minutes before 19 L came out at 57.2 °C; another read 58.7 °C, still
    rising, from a tank just heated to 62 °C). A reading within 1 °C of the
    hot layer needs only the 3 L. The same goes for the stored energy: a
    draw corrects it down to what its hottest reading allows only if the
    outlet settled, so a short draw takes out its own litres and nothing
    else. A falling reading is settled (the hot water is running out);
  - *heating goes into the lower layer first.* The element is at the bottom
    and the water it heats rises only as far as water as warm as itself: the
    energy warms the layer below the thermocline, and the hot layer above it
    keeps its temperature (less its losses) until the lower one comes within
    0.5 °C of it. Then they are one layer and the whole tank heats up to the
    thermostat's cut-off;
  - the probe in the sheath is slow, so it is heard once it has moved less
    than 0.5 °C in 10 minutes, with no draw in the last 30 minutes. It sits
    low in the tank, by the cold water inlet, and its offset was learned on
    a uniform tank. So it corrects the *hot layer* only while the tank is
    still uniform: after a thermostat cut-off, or after a heating that
    merged the layers, and with no draw of 3 L or more since. Then a hot
    layer the model holds hotter than the probe reads (less its offset) is
    brought down to it, and the energy with it. A few litres drawn let
    mains water in next to the probe (9 L took it from 57.8 to 49.4 °C with
    the outlet still at 53 °C): from then on the hot layer is the outlet's
    business. With two layers the probe corrects only the *lower* one, once
    the litres drawn reach the volume below it (less 5 L), and a cold probe
    says where the thermocline is;
  - while the element heats and the probe rises with it, the thermostat
    next to the probe has not opened: the water around it is not above what
    the probe reads (less its offset), and the model is held there instead
    of running up to a full tank on the energy counted. That water is the
    lower layer while there are two, and the whole tank once it is uniform.
    Otherwise the plan would stop the heating at a "full" tank the
    thermostat never confirmed, and no cut-off would come to correct the
    model;
  - the litres available are those of the hot layer above the useful
    temperature, times `k_use`. While a probe has measured the top in the
    last 3 hours, and it is at least 8 °C above the shower temperature, the
    share for a tepid tank is not applied: that share stands for a top the
    model only assumes.

  A real case: a 32 L shower from a tank whose outlet gave 51 °C leaves 68 L
  at 51 °C over 32 L of cold water, a mean of 40 °C. As a slope that is
  25 L of hot water available; as two layers,
  `68 · (51 − 16) / (40 − 16) · 0.85 ≈ 84` litres. *Modelled temperature*
  shows the layers in `thermocline_liters`, `hot_layer_temperature`,
  `lower_layer_temperature` and `reconcile_source`.

  The plan counts the same litres. It starts from the two layers and
  follows them along its horizon: at rest the hot layer cools and mixes with
  the water below, a heating warms the cold layer until it meets the hot one
  (and then the whole tank), and a draw takes the hot water out while mains
  water comes in below. Inside an appointment the water left is the energy
  above the mains water that `k_use` lets out, not the energy above a 25 °C
  mean: a full 100 L tank at 60.8 °C gives it 159 shower litres, as *Hot
  water available* says, where *Insufficient capacity* used to count 127 L.
- **The energy of a draw.** *Last draw* gives two figures: `energy_kwh` is
  what left the tank (every litre, the purge included, at the steady
  temperature) and `energy_measured_kwh` what reached the outlet probe
  after the purge (against the inlet of the same draw). The second is
  smaller by the litres of the purge: 3 L of 32 is 9 %. That heat left the
  tank and stayed in the pipe, so the model keeps the first one; there is
  no factor to learn between them.
- **History import.** On the first start the last 10 days of the recorder are
  replayed through the models, so losses, cut-offs, draws and the usage
  profile are known from day one. Adding a hot water meter imports them again:
  the draws of those days are measured with its history. The diagnostic
  sensor `sensor.tankwise_history_import` shows the result of the last import
  (`done`, `failed` with its `error`, ...) or `waiting`/`running` while one is
  in progress; pressing "Import history again" then says it is already
  running.
- **Safe mode.** Without the probe or the power, the model freezes and the
  tank sensors become unavailable; nothing is invented. After an outage longer
  than 30 minutes the state is uncertain until the next full tank. A drop of
  the probe across the outage that the losses do not explain is recorded as
  an estimated draw (`estimated` in `sensor.tankwise_last_draw`). The regulator
  being unavailable is not an outage of the tank model.

## Documentation

- [Migration from automations](docs/migration.md): shadow mode, comparison,
  switching to auto and cleaning up.
- [Moving to 0.34.0](docs/domain-change.md): from 0.33.x, which has another
  domain and is not updated the normal way; the steps, what is kept and the
  new names of the actions and the events.
- [Architecture](docs/architecture.md): how the tank model, the demand
  forecast, the optimiser and the controller work.
- [Coordination protocol](docs/coordination-protocol.md): the contract with
  SolarSplit (detection, hello, heartbeat, mode states and the messages of the
  next phases).

## Development

```bash
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python -r requirements_test.txt
.venv/bin/pytest
```

The models in `custom_components/tankwise_heater/model/` are pure Python and do not
import Home Assistant.

The card is built from the TypeScript sources in `frontend/` into
`custom_components/tankwise_heater/frontend/tankwise-card.js`, which is committed
(Home Assistant serves that file; nobody builds on install):

```bash
cd frontend
npm ci
npm run check    # types
npm run build    # the bundle
npm run syntax   # the bundle parses as ES2019
npm run smoke    # the card in a headless Chrome, over the demo page
npm run demo     # the demo page, to look at the card
```

The **Frontend** workflow runs them and fails when the committed bundle is
not the one the sources build.

### Exporting history for the simulation bench

`tools/export_history.py` downloads the history of the inputs through the Home
Assistant REST API into `tests/fixtures/` (ignored by git). The URL and a
long-lived access token are read from the `HA_URL` and `HA_TOKEN` environment
variables or from a `.env` file (also ignored by git):

```bash
export HA_URL=http://homeassistant.local:8123
export HA_TOKEN=...
python tools/export_history.py --start 2026-11-07 --end 2026-11-20 \
  --entity temperature=sensor.my_tank_temperature \
  --entity power=sensor.my_tank_power
```

Run `python tools/export_history.py --help` for all the roles.

## License

[MIT](LICENSE)
