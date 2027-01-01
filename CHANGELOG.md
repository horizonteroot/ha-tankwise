# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.34.0] - 2027-01-01

> **This version is NOT installed as a normal update.** The domain of
> TankWise changes from `tankwise` to `tankwise_heater`, because another
> integration of the Marketplace already uses `tankwise`. The old TankWise
> has to be deleted and uninstalled, and this one installed and added again.
> **Update to 0.33.5 first**: it is the version that keeps a copy of
> everything when TankWise is deleted, and this one recovers it. Deleting
> TankWise from 0.33.4 or earlier loses the settings and everything learned.
> The steps are in [Moving to TankWise 0.34.0](docs/domain-change.md).
>
> The display ([esphome-tankwise-dial](https://github.com/horizonteroot/esphome-tankwise-dial))
> in versions earlier than 0.3.1 calls the old actions: with this version it
> can neither give orders nor read the plan. Update it to 0.3.1 or later.
> SolarSplit must be 0.16.5 or later.

The control of the water heater, the model, the planning and the safeties do
not change.

### Added

- **Recovering the copy of 0.33.5.** When TankWise is added and there is a
  copy in `.storage/tankwise.transfer` of a water heater that is not
  configured, the first step offers to **recover the data of the copy**
  (with its name and date; with several copies, you choose one) or to
  **start from scratch**, which leaves the copy where it is. Recovering
  brings back the settings, the appointments, the mode, everything learned
  and the entities with the entity IDs they had (also the ones you renamed),
  their names, icons, areas, labels, aliases and whether they were disabled
  or hidden, and the device with its name and area. The history and the
  statistics stay under the same entity IDs.
- The last step of the recovery says **the mode TankWise starts in**, which
  is the one it had, also Shadow and Off. A regulator that TankWise had left
  in manual mode is kept that way only if the plan asks for heat now, and is
  given back in automatic otherwise.
- If a main entity of the copy no longer exists, the recovery asks for the
  main entities again with the values of the copy; everything else is
  recovered as it was.
- The copy is deleted only when the recovered TankWise has loaded well. If
  the load fails or Home Assistant restarts before it, the recovery is
  repeated, with no duplicate entities.
- An entity ID that something else took in the meantime is left to its
  owner: TankWise's entity gets another ID and a warning in the log names
  both.
- A card or an action that carries the ID of the deleted TankWise entry
  (`entry_id` of the card, `config_entry_id` of an action) reaches the
  recovered one.
- Adding TankWise while the TankWise of versions up to 0.33.5 is still
  configured stops with an explanation: it has to be deleted first. An entry
  of the other integration whose domain is `tankwise` stops nothing.

### Changed

- **The domain is `tankwise_heater`.** The name is still TankWise.
- **The actions** are `tankwise_heater.*` (`tankwise_heater.boost`,
  `tankwise_heater.replan`, `tankwise_heater.get_plan` and the rest) and
  **the events** are `tankwise_heater_*` (`tankwise_heater_boost_started`,
  `tankwise_heater_plan_at_risk` and the rest). Fields and data are the
  same. The table with every old and new name is in
  [the guide](docs/domain-change.md#new-names).
- **What does not change**: the entity IDs (`sensor.tankwise_*`,
  `select.tankwise_mode`…), the card type `custom:tankwise-card`, the
  address of the push button blueprint and the name of the repository.
- The card bundle is served at `/tankwise_heater/tankwise-card.js` and its
  WebSocket commands are `tankwise_heater/entries` and
  `tankwise_heater/config`. TankWise registers the card by itself, as before.
- The push button blueprint calls the new actions: import it again.
- In the coordination with SolarSplit, TankWise presents itself as
  `tankwise_heater`. The protocol is still version 1; SolarSplit 0.16.5 or
  later knows both domains.
- Deleting TankWise no longer writes a transfer copy: that was the job of
  0.33.5. The repair notice about this version is gone.
- The learned data is stored in `.storage/tankwise_heater.<entry ID>`.

### When updating

Do not update from the Marketplace as usual. Follow
[Moving to TankWise 0.34.0](docs/domain-change.md), in this order:

1. Back up Home Assistant. Update SolarSplit to 0.16.5 or later if you use
   it, and TankWise to 0.33.5.
2. Wait until the water heater is not heating (or set the mode to Shadow;
   the mode is recovered as it was, so choose your usual mode again at the
   end).
3. Delete TankWise in **Settings → Devices & services**, uninstall it in the
   Marketplace, install 0.34.0 and restart Home Assistant.
4. Add TankWise and choose **Recover the data of the copy**.
5. Change `tankwise.*` to `tankwise_heater.*` in the actions of your own
   automations and scripts, and `tankwise_*` to `tankwise_heater_*` in the
   events they listen to; import the push button blueprint again; select the
   TankWise device again in automations that use the device instead of its
   entities; update the display to 0.3.1 or later; reload the browser.

Nothing learned is lost and no entity ID changes. There are no new options.

## [0.33.5] - 2027-01-01

The next version, 0.34.0, changes the domain of TankWise from `tankwise` to
`tankwise_heater`, because another integration of the Marketplace already
uses `tankwise`. Home Assistant cannot install that as a normal update:
TankWise has to be deleted, uninstalled and installed again. This version is
the bridge: deleting TankWise now keeps a copy of everything, which 0.34.0
recovers. The steps are in [Moving to TankWise 0.34.0](docs/domain-change.md).
The domain is still `tankwise` here, and the control of the water heater does
not change.

### Added

- **A copy of everything when TankWise is deleted.** Deleting the entry used
  to delete its stored data, and with it the settings and everything learned.
  Before that, TankWise now writes a transfer copy to
  `.storage/tankwise.transfer`: the config entry (inputs, options,
  appointments), the whole learned state, and what you changed in its
  entities and its device (entity IDs, names, icons, areas, labels, aliases,
  disabled and hidden entities). There is one record per water heater;
  deleting the same one again replaces its record. If the copy cannot be
  written, the stored data is **not** deleted and an error goes to the log.
  The format is in [the architecture](docs/architecture.md#the-copy-written-by-0335).
- **A notice in Repairs**: the next version changes the internal identifier,
  is not installed as a normal update and has a guide. It only informs: it
  can be ignored, and it goes away when TankWise is deleted.
- **The guide** [Moving to TankWise 0.34.0](docs/domain-change.md): the
  steps in order, what is kept and what has to be changed by hand.

### Changed

- **`tankwise.reset_learning` is for administrators only.** Any signed-in
  user could call it: it forgets what was learned and, with `part: tank`,
  writes the volume, the power and the cut-off temperature of the options. A
  user who is not an administrator now gets an authorisation error and
  nothing changes. Automations and scripts, which call it with no user, work
  as before, and so do the other services.

### When updating

Nothing to do and nothing to configure: no option or entity changes, there
is no migration and nothing learned is lost. A notice appears in
**Settings → Repairs**; you can ignore it until 0.34.0 is published.

**Do not delete TankWise to prepare for 0.34.0 before you are on 0.33.5**:
deleting it from 0.33.4 or earlier loses the settings and everything learned.
If you call `tankwise.reset_learning` from a dashboard button as a user who
is not an administrator, it stops working for that user.

## [0.33.4] - 2027-01-01

TankWise gets ready for Home Assistant 2027.1 and for the catalog of the
Marketplace. Nothing changes in what the integration does.

### Changed

- **Categories for the Marketplace.** The manifest declares the categories
  `climate.water_heaters` and `energy`, which is where the Marketplace lists
  TankWise. No connectivity is declared: TankWise computes from the entities
  of other integrations and talks to no device.
- **`hacs.json` without `render_readme`.** The key is not used any more; the
  file keeps its name, which is the one the Marketplace reads, with the name
  and the minimum Home Assistant version (2026.3.0, as before).
- **README.** The installation section opens with the button that opens
  TankWise in the Marketplace and has a button to start the configuration.
  Until TankWise is in the catalog it is added from its link, with a GitHub
  account connected. The installation steps are marked so that the
  Marketplace does not show them below its own install button, and the
  project status no longer names an old version.
- **Tests with the official package.** The tests use `pytest-homeassistant`
  instead of `pytest-homeassistant-custom-component`, which stopped at Home
  Assistant 2026.10: the tests were not running against 2026.11 or 2026.12.
  The pin of `habluetooth` is gone with it. The Tests workflow also runs
  every week, has a time limit, and on the weekly and manual runs a second
  job tests against the latest Home Assistant beta without blocking.
- The job of the Validate workflow that runs the Marketplace action is
  called Marketplace.

### Fixed

- **A deprecation warning with Home Assistant 2027.1.** The config flow
  imported `ATTR_STATE_CLASS` from the sensor platform. Home Assistant 2027.1
  logs a warning that names TankWise for it, and the constant is removed in
  2028.2. The flow reads the `state_class` attribute by its name, which works
  in every version supported.
- **Two tests.** The reconfigure test created an entry that was not migrated,
  and Home Assistant 2027.1 refuses to reconfigure those; in a real
  installation the entry is migrated at start. The tests that wait for the
  update entity could hang: with the clock frozen, a timer due exactly at
  the new time of the loop was never run. The tests of the number and time
  entities no longer use deprecated constants.

### When updating

Nothing to do and nothing to configure. There are no new options or
entities, no migration, and nothing learned is lost: the config entry, the
store and the unique IDs are the same as in 0.33.3.

## [0.33.3] - 2026-12-31

A short draw made the model colder than the tank, and the label of the
comfort line of the card looked like the temperature of the water. This
version concerns installations with an immersion outlet probe and a hot
water meter; the label changes for everyone.

### Fixed

- **A short draw cooled the model.** With an immersion outlet probe, the
  end of a draw limits the stored energy to what its hottest outlet reading
  allows: the water at the top of the tank cannot have been hotter. In a
  short draw that reading is not the top of the tank: the pipe and the
  fitting of the probe are still warming up. Right after a thermostat
  cut-off, with the tank in one layer at 62 °C, a tap ran for 80 seconds and
  the meter counted 2 L; the outlet had reached 58.7 °C and was still rising
  1.7 °C every 30 seconds, and the purge of the pipe was taken as finished
  because two readings 5 seconds apart were within 0.5 °C. The mean went
  from 61.1 to 57.8 °C, the hot layer stayed at 62 °C, and the difference
  became cold water: a cold layer of 9 L instead of 2 L, and 11 L less of
  available water. An outlet reading now lowers the model, the mean at the
  end of the draw and the hot layer during it, only once the outlet has
  settled: readings of flowing water for at least 30 seconds, and at most
  0.5 °C of rise over the last 30. The same draw now leaves 61.2 °C and 2 L.
  What does not change: the litres and their energy are always taken out; a
  reading above the model counts at once; a falling outlet counts as
  settled (the hot water is running out); a long, steady draw still corrects
  a model that was too hot; and the hot layer still needs a draw of 3 L.
  Those 3 L alone were not enough: at rest, a 3 L draw read 53.5 °C and a
  2 L one, 8 minutes later, 54.9 °C. A reading within 1 °C of the hot layer
  can still set it without waiting for the outlet to settle.

### Changed

- **The label of the comfort line says what it is.** In the drawing of the
  tank the dashed line carried only "38 °C", which read as the temperature
  of the water. It now says *Comfort 38 °C* (*Confort 38 °C* in Spanish).
  Its width follows the text; it stays inside the tank, clear of the outlet
  tube and of the round corners, and where the tank is too narrow for one
  line it takes two (a 100 L tank and larger).
- **`last_draw_reconciliation` says whether the outlet settled.** The
  diagnostics field gains `outlet_settled` and, when the mean was left
  alone because it had not, `skipped_reason: outlet_not_settled`. A record
  saved by an earlier version is read as it is.

### When updating

Nothing to do and nothing to configure: no new option or entity, and
nothing learned is lost. The store and the config entry keep their
versions. A cold layer already exaggerated by a short draw is not
recalculated at once: it is corrected at the next thermostat cut-off, which
leaves the tank in one layer again. Reload the dashboard once (or clear the
cache of the app) if the card still shows the old label.

## [0.33.2] - 2026-12-29

Home Assistant 2026.11 replaces HACS with the built-in Marketplace, which
takes over the update entity of TankWise. TankWise works the same with
either.

### Fixed

- **The first import of the *Model temperature error* history did not wait
  for the Marketplace.** After a start it waited up to 5 minutes for the
  update entity of the repository only when HACS was loaded. With the
  Marketplace that entity can also come late, or be unavailable for a while,
  and the import then went on without it: it took the draws since the first
  start of the last 7 days, which, updating straight from a version before
  0.25.1, could be draws measured by the older model. It now waits the same
  way when HACS or the Marketplace is loaded. Only the first import is
  concerned: where the history was already imported nothing changes.

### Changed

- **The README explains the installation from the Marketplace**, and how to
  install with HACS on a Home Assistant before 2026.11.

### When updating

Nothing to do and nothing to configure: no option, entity or stored data
changes, and nothing learned is lost. TankWise still runs on Home Assistant
2026.3.0 or later, with HACS or with the Marketplace.

## [0.33.1] - 2026-12-28

With *Maximum cost of a recalibration* above 0 the recalibration of 0.33.0
often did not start, and the limit did not cover all that was spent. With
the option at 0, the default, nothing changes.

### Fixed

- **The grid hour was not found half of the time.** When the plan started
  at minute 30 or 45 of the hour, no grid hour was found for the
  recalibration and it stayed in `waiting`, forgetting a time already
  chosen. Whether the deadline is inside the horizon is now decided by
  comparing the two instants. The weekly anti-legionella cycle uses the
  same rule: with its deadline at the end of the horizon or beyond, the
  grid is still not taken.
- **The chosen time ran away.** Working the time out again inside the
  chosen hour could not choose it again and moved it, as far as the next
  day; and a new plan at the very minute of the time moved it before the
  controller saw it. A time of its own now holds: it is only moved if it is
  no longer allowed, costs more than the limit, or new prices bring a better
  one before the heating that fills the tank has started; from then until an
  hour after the time it does not move, and neither a short block (the
  guardian heating) nor a change of the reason drops it. A tank filled for
  it without the heating to the cut-off starting is now the attempt of the
  day (`missed` in `last_recalibration`, with its logbook entry), so the
  fill is not paid again the same day.
- **A time the tank could not be filled by** was accepted when it looked
  cheap: the fill was paid and the heating to the cut-off did not start.
  Such a time is no longer taken.
- **A full charge promised for tomorrow was waited for ever.** It is waited
  for 24 hours at most from the moment the recalibration is needed and may
  be done (kept across restarts); after that only a full charge that ends
  within 2 hours counts, and otherwise a time of its own is chosen. An
  anti-legionella cycle with a time in the plan is still waited for.
- **The limit now covers the whole extra cost.** It was compared with the
  estimated cost of filling the tank and then again, from zero, with the
  real cost from full to the cut-off: an attempt could cost about twice the
  limit. The estimate now includes the final stretch (the energy of the
  last attempts or, with none known, the whole tank 5 °C, at the dearest
  price of the hour that follows), with an anti-legionella cycle or a full
  charge too, and the attempt stops when the fill plus the metered stretch
  reach the limit. `recalibration_running` and `last_recalibration` gain
  `fill_cost` and `total_cost`; `recalibration_estimated_cost` is the sum.
- **The limit set to 0 with an attempt in progress** did not stop it: it
  went on to the cut-off or the two hours. It now stops at the next update
  (`interrupted`, not counted as a failure).

### When updating

- Nothing to do and nothing to migrate: the store only gains fields, and
  with *Maximum cost of a recalibration* at 0 TankWise behaves as 0.33.0.
- With a limit set, the same amount now buys less: it has to cover the
  final stretch too (some 0.10 € for a 100 L tank at 0.20 €/kWh until an
  attempt has measured it). If *Model status* shows `too_expensive` with a
  `recalibration_estimated_cost` just above your limit, raise the limit to
  what you accept for the whole attempt.
- No new SolarSplit version is needed.

## [0.33.0] - 2026-12-28

Three things that did not add up. An evening appointment showed one figure
as "suggested litres" and the plan heated for another, because one looked
at every day together and the other at the days of that type. A model left
uncertain by a gap in the data stayed so for days, waiting for a heating to
the cut-off that the plan had no reason to make. And "estimated savings"
was the real cost minus the planned one, which says nothing about what
TankWise saves.

### Added

- **Appointment margin only at a good price** (Options → Parameters, off by
  default). In Auto and Comfort the litres of an appointment are split: a
  firm part the plan must have when the block starts
  (`min(base, max(guardian_liters + reserve, P50))` plus the margin after
  shortages) and a margin up to what the block asked before, bought only
  when its price is worth the probability of needing it. A day that does
  use more is covered by the rescue recharge, as always. Margin left out
  does not turn *Plan at risk* on, and each block says what was done:
  `firm_liters`, `optional_liters`, `optional_probability`,
  `firm_temperature`, `optional_left_liters` and `optional_left_reason`
  (`price` or `capacity`). With the option on, `capacity_short_liters` and
  *Insufficient capacity* count the firm part.
- **Where the litres of an appointment come from**, in every block of
  *Heating plan* and *Insufficient capacity* and in the attributes of
  `<appointment> required temperature`: `liters`, `liters_source`
  (`minimum`, `usage` or `guests`), `minimum_liters`, `guests_liters`,
  `p50_liters`, `p90_liters`, `usage_liters`, `shortage_margin_liters`,
  `p90_day` (the day that sets the P90), `days`, `metered_days`,
  `guardian_liters` and `in_progress`.
- **Recalibration within a cost limit**: option *Maximum cost of a
  recalibration* (Options → Parameters, 0 to 2 € in steps of 0.05; 0, the
  default, never). When the model has been uncertain by a gap in the data
  for 12 hours, or no thermostat cut-off was seen for the calibration days
  of the options, and the probe has read without a break for 30 minutes,
  TankWise plans a heating to the cut-off: with an anti-legionella cycle or
  a full charge already planned, else at the end of a sunny hour, else of
  the cheapest grid hour outside the appointments. It is done only if it
  costs no more than the limit over the plan without it (the surplus at
  its exported value), and it stops at the cut-off, after two hours, at the
  limit, or when the home is left, a boost starts, a maintenance window
  opens or the probe is lost. One attempt a day; after three in a row
  without a cut-off, no more until a cut-off is seen or the reason changes.
  Never in Shadow, Off, Holiday, away, maintenance, degraded mode, without
  the probe or with the backup acting. *Model status* shows it
  (`recalibration`: `off`, `not_needed`, `waiting`, `planned`, `running`,
  `too_expensive` or `given_up`; `recalibration_reason`,
  `recalibration_time`, `recalibration_source`,
  `recalibration_estimated_cost`, `recalibration_max_cost`,
  `recalibration_failures`, `recalibration_running`, `last_recalibration`)
  and the logbook says when it is planned, started and ended, with its kWh
  and cost.
- **Savings against a plain thermostat**: the same water heater (volume,
  learned losses and power, mains and room temperature, the same draws)
  simulated with a thermostat that heats whenever it asks, valued with the
  same prices. New sensors *Cost with a plain thermostat* (today, this
  month) and *Savings against a plain thermostat* (today, this month, in
  total), positive when TankWise spent less, with `since`, `real_kwh`,
  `real_cost`, `reference_kwh`, `reference_cost`, `percentage`,
  `unserved_kwh`, `minutes_without_data`, `reference_temperature` and
  `reference_hysteresis`. Advanced options *Reference thermostat:
  temperature* (60 °C) and *hysteresis* (5 °C). Both sides stand still
  while the home is away and are treated alike when samples are missing
  (both counted across a stall, neither across a restart), and the README
  says what the figure is and is not, with its known limits.

### Changed

- **One calculation for the litres of an appointment.** The plan, the
  suggested litres, the required temperature and *Insufficient capacity*
  now read the same figures from the same sample: the days of the same
  type as the day the appointment falls on (the 16 days of the usage
  profile, with or without a hot water meter). Quantiles and weights are
  the ones the plan already used, so the plan does not change.
- **Suggested litres** is the P90 of the block the next time the
  appointment is due (without the factor of the mode and without the
  margin after shortages), with `next`, `day_type`, `p50`, `days`,
  `metered_days`, `p90_day`, `hot_liters_p50`, `hot_liters_p90`, `source`
  and `by_day_type` (the figures for each type of day it applies to). The
  attributes `shower_liters_p50` and `shower_liters_p90` are gone: the
  state and `p50` are those litres.
- **Required temperature** follows the litres of the plan, with the
  quantile of the mode (P50 in Eco, P90 × 1.2 in Comfort); before it was
  always the four-week P90.
- The guardian, the backup without the tank probe and the degraded rule
  ask for exactly what they asked in 0.32 (the minimum or the P90 of the
  last four weeks over every day, raised by the guests), now visible as
  `guardian_liters`.
- *Estimated savings this month* is now called **Real minus planned cost
  this month**, which is what it always was. Same entity, same value.

### Fixed

- The suggested litres and the required temperature of an appointment
  could disagree with what the plan heated for when workdays and weekends
  differ.

### When updating

- Nothing to migrate: the config entry and the store keep their versions
  and everything learned (a test loads the entry and the store of 0.32.1).
  The four new options take their defaults and, with them, the control is
  the one of 0.32.1: the margin stays firm and no recalibration is planned.
- **The value of `<appointment> suggested litres` and of `<appointment>
  required temperature` can change** on updating, for appointments whose
  days are not all of one type: they now follow the days of the type of
  the next block. Automations or cards that read `shower_liters_p50` /
  `shower_liters_p90` should read the state and `p50` instead.
- The saving against a plain thermostat starts counting when 0.33 is
  installed; the first month covers from that moment (`since`). Five new
  sensors appear, enabled.
- To let TankWise recalibrate by itself, set *Maximum cost of a
  recalibration* (for example 0.30 €). To try the margin at a good price,
  switch the option on and watch `optional_left_liters` in the plan.

## [0.32.1] - 2026-12-25

A tank probe was offline for 233 minutes. When it came back the model was
"uncertain" (`data_gap`), and more than two days later it still was: it
only leaves that status when a heating reaches the thermostat cut-off. The
probe had been stable for over 24 hours, with 31 calibrations and 20
samples of the cut-off, but the backup of 0.32.0 asks for a calibrated
model, so it was not available for the next outage, which is when it is
needed most.

### Added

- **Tank probe problem** says, with the probe working, whether the backup
  would act if the probe were lost now: `backup_ready` (`true` or `false`)
  and `backup_not_ready_reason` (empty when ready; `option_off`, `mode`,
  `away`, `not_calibrated`, `probe_unstable`, `cutoff_not_learned`,
  `cutoff_old`, `too_hot`, `safety_cut`, `no_regulator`, `no_power` or
  `stopped`, the reasons of `backup_hold`). The estimate, the time without
  the probe and the appointment are left out: only an outage can tell them.
  During an outage the two attributes say what the backup does. No notice
  is sent for them. They are in the diagnostics too, with
  `probe_reliable_minutes`.

### Changed

- **The backup accepts a model left uncertain by an earlier outage.** Apart
  from a calibrated model, it now acts when the model is uncertain only by
  a gap in the data (`data_gap`), it had been calibrated before that gap
  (and its heat losses are learned), and the probe had given reliable
  readings for at least 30 minutes in a row before the new outage. Never
  calibrated, a new water heater, "learning" and any other reason prevent
  it as before, and with less than 30 minutes it does not act and says why
  (`backup_hold: probe_unstable`, also in the notice). When the model
  becomes uncertain and when it is calibrated again do not change, and
  every other condition and limit of the backup is the same.
- **10 more litres of uncertainty** when the estimate starts from an
  uncertain model, fixed, on top of the ones that grow with the time and
  the litres drawn. They are subtracted from the water available, and the
  heating stays bounded by the learned cut-off and the limits of the
  backup.
- The 30 minutes survive a restart of Home Assistant and a reload when the
  readings resume within 10 minutes. After a longer stop, or when the time
  was never stored, they are counted again from zero.
- A probe lost again within 30 minutes of coming back is still the same
  outage, with its energy, its budget and its stops, so the new way gives
  it no new start. And when the model went uncertain in the earlier outage,
  the one that follows within 30 minutes no longer inherits that it was
  calibrated: the stable time is asked.

### Fixed

- **A hot reading while the returning probe is confirmed did not stop the
  backup.** A probe that is back is trusted after three readings a minute
  apart, and until then the backup went on from its estimate. Now a single
  reading at the safety maximum or above stops it at once and for the rest
  of the outage (`backup_stopped: probe_hot`), with its line in the logbook
  and its notice. A low reading meanwhile neither allows a heating nor
  widens a limit.

### When updating

Nothing to do, and nothing learned is lost: the config entry does not
change and the store only gains fields in `probe_backup`. The option *Heat
for appointments without the tank probe* stays off by default, and with it
off TankWise behaves exactly as 0.32.0. With it on, the 30 stable minutes
start to count at the first update after the restart, so `backup_ready` is
`false` with `probe_unstable` for half an hour on an installation whose
model is uncertain by an earlier outage. No new SolarSplit version is
needed.

## [0.32.0] - 2026-12-23

A tank probe on its own device was offline from 01:57 to 05:50. The
regulator, the power of the element, the prices and the plan were all
there, but without the probe TankWise heats nothing from the grid: the
heatings planned for the 6:30 appointment were skipped, and when the probe
came back the guardian had 40 minutes left. This version keeps an estimate
of the tank while the probe is down and, as an option, heats for the next
appointment from it.

### Added

- **Estimate without the probe.** While the tank probe gives no data the
  tank is carried on from its last reliable reading with the learned
  losses, the energy the element really took and the water drawn (the hot
  water meter, with the outlet probe when it works; without a meter
  reading, the P90 of the usage profile). Its uncertainty grows with the
  time and the litres drawn and is always subtracted from the water
  available. It is never published as a measurement: the temperature and
  litres sensors stay unavailable, and the estimate is in the attribute
  `estimate` of **Tank probe problem** (`estimated: true`) and in the
  diagnostics (`probe_backup`).
- **Backup without the tank probe** (**Options → Parameters**, *Heat for
  appointments without the tank probe*, off by default; *Maximum time
  without the probe*, 6 hours, 1 to 12, counted from the last reading).
  With it on, the only temperature limit while the probe is down is the
  thermostat of the water heater itself, so it heats only for the next
  active appointment, only what the estimate says it lacks, and only when
  the model was calibrated before the outage, the thermostat cut-off is
  learned (3 samples or more, the last one seen less than 14 days ago), the
  last reading was below the safety maximum, the power of the element and
  the regulator are available and the safety cut entity is off. It uses the
  slots in which the plan already heated, then the cheapest ones that
  arrive in time, and a last check at the minutes of the guardian. No
  anti-legionella cycle, no cut-off calibration, no rescue for the rest of
  the day; nothing with the home empty or in holiday, shadow or off.
- **Limits of the backup**: an energy budget per outage, the thermostat
  cut-off (the tank is then taken as full at the learned cut-off), a stop
  for good if the estimate reached the cut-off and the element still draws
  power 0.5 kWh or 20 minutes later, a stop if the outlet probe is above
  the safety maximum or the power or the regulator is lost, and the 2 hours
  in manual mode of always. Its counters survive a restart and a reload.
  See [Backup without the tank probe](README.md#backup-without-the-tank-probe).
- **Notice *Appointment without the tank probe*** (off by default, like the
  others): two hours before an appointment with the probe still down, once
  per appointment, it says whether the estimate covers it, whether the
  backup heats for it or that the water heater must be checked; and when
  the backup stops for a limit, with the reason.
- **Degraded mode** carries the backup while the probe is down:
  `backup_active`, `backup_appointment`, `backup_due`, `backup_energy_kwh`,
  `backup_max_energy_kwh`, `backup_deadline`, `backup_hold` and
  `backup_stopped`. Every order of the backup is in the logbook with its
  reason.
- **Card**: *No probe*, or *No probe: heating with the backup*, in the
  header while the probe gives no data. The figures stay empty.

### Changed

- The notice *Tank probe problem* says, with the backup on, whether
  TankWise will heat with it and for which appointment, or why it does not
  act. With the backup on it waits for that decision: at most until 10
  minutes after the last reading.
- With the backup on, a probe that is back is trusted after three readings
  a minute apart within 3 °C, and nothing is learned from the outage (no
  losses, no usage profile, no factors, no shortages). The diagnostics keep
  what was estimated against what was measured (`probe_backup.last_outage`).
- In the cooperative mode the backup is told to SolarSplit as the guardian
  is, with the same messages: the urgency is `critical` until the
  appointment and the heating is in the grid heating plan. The protocol
  does not change.

### When updating

Nothing to do, and nothing learned is lost: the config entry does not
change and the store only gains a section (`probe_backup`). With the probe
working, and for whoever leaves the new option off, TankWise controls the
heater exactly as 0.31.1; the estimate is then only shown, in the
attributes of **Tank probe problem**. To use the backup, switch on *Heat
for appointments without the tank probe* in **Options → Parameters** and,
for its notices, add *Appointment without the tank probe* to
*Notifications*. No new SolarSplit version is needed.

## [0.31.1] - 2026-12-22

The restarts of the tank probe of 0.31.0 were never counted on a real
installation: its uptime sensor was not recognised, and its unit was not
understood.

### Fixed

- **Uptime sensors with a numbered entity ID or the device's name in
  front** (`sensor.termo_sensor_uptime_2`, "Termo Sensor Uptime") were not
  taken as uptime sensors: the entity ID had to end exactly in `_uptime` or
  the name be exactly "Uptime". Now the entity ID may carry the number Home
  Assistant adds and the name may end with "Uptime" (or "Tiempo de
  actividad", "Tiempo encendido"). Sensors of another device class, and
  names that only contain the word, are still left out.
- **Uptime in days was read as seconds**: only `s`, `min`, `h` and `d` were
  known and anything else counted as seconds, so a restart (1.7688 days to
  0.0000418) was a fall under the 5 second tolerance and never a restart:
  no maintenance window and no count. Now `s`, `sec`, `seconds`, `min`,
  `minutes`, `h`, `hours`, `d`, `day`, `days` and `ms` are understood, in
  any case. With an unknown unit the value is not used, and the log says so
  once per sensor. This also fixes the maintenance window of every other
  device with such an uptime sensor (the hot water meter's, in days). The
  regulator's own uptime sensor was not affected: any fall of its value is
  a restart, whatever the unit.
- **A shortage inside a whole maintenance window raised the margin of the
  plan** although the window then took the shortage back: the margin was
  counted when the draw closed, before the draw was flagged. Now it is left
  out, and a clean draw in the window does not lower the margin either. A
  shortage measured during a restart of the tank probe alone still counts,
  as in 0.31.0.

### Added

- Attribute **`uptime_sensor`** of the *Tank probe problem* sensor, also in
  the diagnostics: the uptime sensor used to count the restarts of the
  probe's device, or none. Without one, `restarts_24h`, `restarts_7d` and
  `last_restart` are unknown instead of 0, which looked as if all was well.

### When updating

Nothing to do: no new option, no migration, nothing learned is lost. Check
that `uptime_sensor` of *Tank probe problem* names the uptime sensor of the
probe's device. Restarts that 0.31.0 did not see are not recovered: the
counters start from this update. A device that restarts now also opens its
maintenance window, as it always should have.

## [0.31.0] - 2026-12-22

The tank probe on a device that loses its supply now and then. Its restarts
(a minute or less) and a longer cut went unnoticed: no notice spoke of the
probe, a short cut only opened a maintenance window, and the plan was at
risk for it only near an appointment. And every restart cost the draws of
the next 10 minutes, although the hot water meter and the outlet probe, on
other devices, had measured them.

### Added

- **Notice *Tank probe problem*** (`probe_problem`, in *Options → Parameters
  → Notifications*, off by default like the others), to the notification
  targets already set:
  - The probe unavailable, unknown or silent for *Tank probe: notify after*
    (new option, 5 minutes): one notice per outage, with the time of the
    last reading and what it means (the model is frozen and, in a mode that
    acts, nothing is heated from the grid). It goes out even while the
    maintenance window of that same device is open.
  - When the probe is back, how long the outage lasted; only if the first
    notice was sent.
  - The device of the probe restarting *Tank probe: restarts in 24 hours*
    times or more (new option, 3; 0: never): a notice that asks to check the
    power supply and the cable, at most once every 24 hours. A restart is
    the uptime sensor of the device going back, the same signal the
    maintenance window uses: after a quick restart the probe is unavailable
    only for tenths of a second.
  - Nothing is counted nor notified while the maintenance entity is on or in
    its margin (firmware updates), nor in the first 5 minutes after a start
    of Home Assistant or a reload of the integration.
- **Binary sensor *Tank probe problem*** (diagnostic, device class
  `problem`): on without data for those minutes or with that many restarts.
  Attributes `reason`, `last_reading`, `restarts_24h`, `restarts_7d`,
  `last_restart`, `last_outage_minutes`, `minutes_without_data_24h`,
  `minutes_not_learned_24h`, `draws_not_learned_7d` and
  `shortages_ignored_7d`. It stays available with the probe down and keeps
  its counters across restarts of Home Assistant. The same data is in the
  diagnostics (`probe_health`).

### Changed

- **A restart of the tank probe alone no longer loses showers nor
  shortages.** The maintenance window was one for every device: with only
  the probe's device restarting, the draws of those 10 minutes were not
  learned as demand and their shortages were taken back. Now, when the only
  device that keeps the window open is the one of the tank probe, that
  device gives no other input, and the hot water meter and a calibrated
  outlet probe have a value, the draws count as ever: demand, measured
  shortages, their notice and the margin of the plan. What needs the tank
  probe is still not learned in the window (cut-offs, losses, heater power,
  capacity factor, stratification, usable factor). Nothing changes when
  another device restarts or is unavailable too, during the maintenance
  entity and its margin, when the same board carries another input, or
  without a hot water meter and a calibrated outlet probe.

### When updating

Nothing to do: no migration, and nothing learned is lost. The two new
options take their defaults (5 minutes, 3 restarts) and the new sensor
appears by itself. To receive the notices, tick *Tank probe problem* in
*Options → Parameters → Notifications*. The restarts are counted only if the
device of the probe has an uptime sensor. The safeties, the degraded mode
and the coordination with SolarSplit are unchanged.

## [0.30.0] - 2026-12-21

Two things TankWise now asks of SolarSplit in a cooperative session, for a
water heater behind a diverter. Until now both were left out there: the grid
allowance of 0.29.0 was manual mode at full power, and *Heat with the sun
with the home empty* did nothing. Both are new messages of the
[coordination protocol](docs/coordination-protocol.md), each one its own
capability.

### Added

- **Grid allowance agreed with SolarSplit** (`grid_allowance`, SolarSplit
  0.14.0 or later). In a cooperative session a planned grid heating in a
  slot with expected surplus asks SolarSplit for its allowance: the watts,
  the end of the heating run and its id, sent when the heating starts and
  again every minute. SolarSplit then does not take that import for a lack
  of surplus (the loads behind the water heater stay on), does not hand out
  the power the heater leaves free and raises its limit of the regulator by
  the allowance.
  - TankWise uses the allowance only once SolarSplit accepts it, and then
    the watts accepted: fewer than asked when the power limit of the house
    leaves no room for more.
  - Manual mode at full power, as in 0.29.0, when SolarSplit rejects it or
    ends it (the power limit of the house, shadow mode, paused, the water
    heater not managed), does not answer in 30 seconds, or is an older
    version that does not know the message. While the answer is awaited the
    regulator stays in automatic with its own grid target.
  - The allowance is released when the heating ends or goes on in manual
    mode (a boost, the guardian, the end of the sun), and asked again after
    a restart of either side in the middle of a heating. The original grid
    target of the regulator is kept and put back as before.
- **No sun for an empty home, through SolarSplit** (`solar_opt_out`,
  SolarSplit 0.14.0 or later). With *Heat with the sun with the home empty*
  off and the home away, in a cooperative session TankWise tells SolarSplit
  that the water heater wants no sun, again every minute. SolarSplit closes
  its limit of the regulator, reserves nothing for the water heater and
  gives the surplus to its next loads or to the grid. No *Regulator output
  switch* is needed for it, and the plan counts on no sun.
  - It never holds a heating from the grid back: TankWise withdraws it
    before a boost, the guardian, a rescue, a planned grid heating and the
    anti-legionella cycle of the return, and when somebody is back.
  - When SolarSplit cannot do it (shadow mode, paused, the water heater not
    managed) or does not answer in 30 seconds, TankWise switches the
    regulator output off itself, as it does alone, and switches it on again
    when SolarSplit takes over.
- The **Coordination** sensor shows what was asked and what SolarSplit
  answered in the attributes `grid_allowance` (`id`, `watts`, `until`,
  `status`, `reason`, `accepted_w`, `trimmed`) and `solar_opt_out`
  (`active`, `reason`, `status`, `answer`); both are in the diagnostics too.

### Changed

- The help of **Cooperative mode with SolarSplit** said that the two
  integrations only checked that the other one was there. It now says what
  changes in a cooperative session: the urgency, the capacity, the reserve
  of surplus, the grid allowance and the solar opt-out. The help of *Heat
  with the sun with the home empty* and of *Use grid allowance during solar
  hours*, and the README, say what each does in a cooperative session.
- TankWise announces three more capabilities in its hello: `grid_allowance`,
  `solar_opt_out` and `request_result`.

### When updating

- **Update both: TankWise 0.30.0 and SolarSplit 0.14.0.** Each one works
  with an older version of the other, but then neither request is used and
  everything is as in 0.29.0: manual mode at full power for a planned grid
  heating in a cooperative session, and nothing done about the sun of an
  empty home there.
- No new option, no migration and nothing learned is lost.
- For the grid allowance: the *Regulator grid target* of the optional
  inputs and *Use grid allowance during solar hours* (on by default), as in
  0.29.0. In SolarSplit, the contracted power must be configured for the
  power limit of the house to trim it.
- For an empty home without sun: switch *Heat with the sun with the home
  empty* off. SolarSplit must be acting on the water heater (shadow mode
  off, its master switch on, the heater's **Manage** on); otherwise
  TankWise does it itself, which needs the *Regulator output switch*.
- Outside a cooperative session nothing changes.

## [0.29.0] - 2026-12-21

A planned grid heating with the sun out. On 21 December the plan bought the
hour of 14:00 (1.53 kWh) counting on almost no surplus, with a forecast of
960 to 1540 W; the panels gave 2780 W. The regulator, in manual mode at
full power, imported some 400 W: more sun than forecast only lowered the
import, but the plan had not seen that sun coming, and any other load
switched on in that hour would have been imported whole.

### Added

- **Solar forecast corrected with the real production.** New optional
  input *Solar production power* (the power of the panels now, W or kW).
  The forecast of the rest of the day is multiplied by the ratio of the
  real to the forecast production of the last hour, smoothed and kept
  between 0.5 and 2. It starts at 1 every day and goes back to 1 without
  the sensor. Without the sensor nothing changes.
- **A new plan when the production leaves the plan**: when the real
  production stays more than 30 % away from what the plan counted on for
  15 minutes without a break (advanced options *Solar forecast: deviation
  for a new plan*, 30 %, 0 = off, and *Solar forecast: time of the
  deviation*, 15 min), at most once every 30 minutes for this reason. A
  production that goes in and out of the threshold asks for nothing.
- **Grid allowance.** New optional input *Regulator grid target* (the
  number with the grid power a diverter aims at in automatic mode, in W)
  and option *Use grid allowance during solar hours* (Options → Parameters,
  on by default; it only acts with that input). A planned grid heating in
  a slot with expected surplus runs with the regulator in automatic and
  its grid target raised to the import the plan allows (the heater power
  less the expected surplus), not in manual mode at full power: another
  load or a cloud no longer adds to the import, at the cost of giving the
  tank less energy than planned in that slot. The original target is put
  back when the heating ends or is cancelled, and after a restart or an
  unload in the middle of one (it is saved in the store at once).
- **Heating plan** sensor: attributes `solar_forecast_factor` (the factor
  the plan counts on), `expected_surplus` (kWh expected per hour, already
  corrected) and `expected_surplus_kwh` in each grid heating. The same
  figures, with the real production and the deviation, are in the
  diagnostics.
- Logbook entries for a heating with a grid allowance, its end, the target
  put back at start-up and a regulator that does not take the target.

### Changed

- The **Requested power** sensor asks for the allowance, not for the full
  power of the element, during a heating with a grid allowance.
- Manual mode at full power is kept, as before, without the *Regulator
  grid target* or with the option off, in a slot with less than 100 W of
  expected surplus, in a rescue recharge, a boost, a heating of the
  guardian or of the degraded rule, when the regulator is unavailable or
  does not take the value, and in a cooperative session with SolarSplit
  (the coordination protocol has no message for an import the plan
  allows; it is not changed in this version).

### Fixed

- A grid heating planned for an hour in which the panels were giving far
  more than the forecast was kept as planned until the tank itself showed
  the difference: with the production sensor the plan now sees it within
  a quarter of an hour.

### When updating

- No migration and nothing learned is lost. Without the two new inputs
  everything works as in 0.28.0.
- To correct the forecast: Options → Inputs → *Solar production power*.
- To use the grid allowance: Options → Inputs → *Regulator grid target*
  (the option is already on). It does not act in a cooperative session
  with SolarSplit.
- The SolarSplit version that goes with it does not change.

## [0.28.0] - 2026-12-21

The home away. With the occupancy entity off (a holiday, a weekend out),
TankWise could still buy grid energy for the weekly anti-legionella cycle:
money and wear to keep at 60 °C a water nobody was going to use. What
protects is a cycle right before the water is used again.

### Added

- **Anti-legionella with the home empty** (Options → Parameters, *Off* by
  default): what the weekly cycle does while the home is away. *Off*: no
  cycle is planned, and one the sun does still counts. *Sun only*: planned
  only in hours with enough expected surplus, never moved to the grid. *As
  usual*: planned as with the home occupied, with the sun alone.
- **Return cycle** (*Anti-legionella cycle on return*, on by default). When
  the home is occupied again, or the Holiday mode ends, and the last cycle
  is more than 7 days old, the next plan does a cycle with the grid
  allowed: as soon as possible and over before the first appointment, in
  the cheapest or sunniest hours of that margin; as soon as possible when
  there is no time, without cancelling the appointment. The occupancy
  entity can be switched on before arriving to find the water treated.
- **Notice *Return cycle done*** (`return_flush`, to choose in
  *Notifications*), once per return: "The water has been through the
  anti-legionella cycle: let the hot water run at every tap for a couple of
  minutes before the first shower."
- **Sensor *Anti-legionella status***
  (`sensor.tankwise_anti_legionella_status`): `weekly`, `away_off`,
  `away_solar_only`, `away_normal`, `return_pending` or `disabled`, with the
  attributes `away`, `away_since`, `away_policy`, `return_cycle_pending`,
  `return_cycle_since` and `solar_heating_blocked`. *Last anti-legionella
  cycle* gains the attributes `status` and `return_cycle_pending`.
- **Heat with the sun with the home empty** (on by default). Off, the
  *Regulator output switch* is switched off for the absence and on again on
  return, only if it was on. It needs that switch, and it does nothing in a
  cooperative session with SolarSplit (the protocol has no message for it).
  A boost always heats.

### Changed

- **With the home away the plan never uses the grid.** An occupancy entity
  that is off now behaves exactly as the Holiday mode: until now it removed
  the demand, the appointments and the reserve but left the grid allowed.
  A boost and the safeties are as they were.
- One logbook entry when the home is left says which anti-legionella policy
  applies; nothing is repeated while the absence lasts.
- "Away" is defined in one place (`model/planning.py`, `is_away`) for the
  plan, the controller and the coordinator.

### Fixed

- With the home empty and no sun expected, an overdue anti-legionella cycle
  was planned from the grid "as soon as possible", every week.

### When updating

Nothing to do. No migration: the three new options take their defaults (no
cycles while away, return cycle on, solar heating while away on), and
nothing learned is lost. The store gains the state of the absence, which an
older version ignores. With the home occupied nothing changes. To get the
notice of the return cycle, tick *Return cycle done* in Options → Parameters
→ Notifications. The coordination protocol and SolarSplit are untouched.

## [0.27.0] - 2026-12-21

Heating by layers, and a probe in the sheath that corrects only what it can
see. For tanks with the probe in the thermostat's sheath, a hot water meter
and an immersion probe at the outlet; nothing changes for the others.

On Sunday 20/12, a day of heavy use, two draws found the water at the top
some 7 °C hotter than the model said (50.1 °C against 57.2 °C at 16:47, and
45.0 °C against 52.6 °C at 22:26). The safe side, but the plan heats and
rescues more than it needs on exactly those days.

### Added

- **Attribute `lower_layer_temperature`** of *Modelled temperature*
  (`sensor.tankwise_tank_temperature`), next to `hot_layer_temperature` and
  `thermocline_liters`: the temperature of the water below the thermocline,
  the one a heating warms first. The same as the hot layer when the tank is
  one layer; empty when the layers are not followed.

### Changed

- **Heating goes into the lower layer.** The element is at the bottom and
  the water it heats rises only as far as water as warm as itself. While
  there is a colder layer below, the energy warms that layer and the hot
  layer above it keeps its temperature, less its losses (it no longer mixes
  into the mean while the element heats). When the lower layer comes within
  0.5 °C of the hot one they are one layer, and from there the whole tank
  heats up to the thermostat's cut-off.
- **The probe in the sheath follows the lower layer while there are two.**
  Once the litres drawn reach the volume below the probe (less 5 L) the
  probe is in the lower layer: while the element heats and the probe rises,
  and at rest once it is steady, a lower layer the model holds warmer than
  the probe reads (less its offset) is brought down to it. The hot layer is
  not touched until the layers merge.
- **The probe in the sheath corrects the hot layer only in a uniform tank**:
  after a thermostat cut-off, or after a heating that merged the layers, and
  with no draw of 3 L or more since. Its offset was learned on a uniform
  tank, and it sits low, by the cold water inlet: a few litres drawn cool it
  far more than they cool the tank. Sips of a litre or two do not change
  this.
- **An outlet reading lowers the hot layer only once the draw has run
  3 L.** A reading above the model still counts at once (the probe never
  reads more than the water), and every draw that purges the pipe with 3 L
  or more sets the hot layer as before.
- The plan, the guardian, the boost, Guests, the atypical days and
  everything learned (cut-off, losses, probe offset, `k_use`) are untouched.
  The plan gets the layers as before, now from a model that is closer to the
  water.

### Fixed

- **A 2 L draw left the hot layer 7 °C low** (20/12, 16:47). At 16:38, while
  the element heated the 42 L that a shower had let in, a 2 L draw read
  51.6 °C at the outlet, steady enough to count as purged but with the
  fitting still warming up, and the hot layer went from 57.5 to 50.1 °C.
  Nine minutes later 19 L came out at 57.2 °C. The heating itself did not
  lower the hot layer: it was already kept apart from the mean.
- **The model lost 4 °C in an hour at rest** (20/12, 20:00 to 21:00, where
  the losses explain 0.3 °C). The heating had left the tank uniform at
  54 °C at 19:01, as the outlet confirmed at 19:20 (53.9 °C). The 9 L of
  that draw and the next took the probe in the sheath from 57.8 to 49.4 °C,
  and at rest the model was brought down to "probe less 4.8 °C" as if the
  whole tank had cooled: 45.0 °C by 22:26, when 18 L came out at 52.6 °C.
  It was not the losses. Now the model loses 0.25 °C in that hour.
- Replayed over the real 18-20/12, the 18 draws of 8 L or more behind
  *Model temperature error*: 1.24 °C of mean error with 0.26.2 (the sensor
  itself read 1.34 °C, bias -0.82 °C) and 0.75 °C with 0.27.0 (bias
  +0.64 °C); the worst draw goes from 6.8 to 1.6 °C, and the two draws above
  to +1.3 and -0.6 °C.

### When updating

- Nothing to configure: no new option or entity, no migration, and nothing
  learned is lost. One new attribute. The store gains one value (whether the
  tank is uniform); an older version ignores it.
- At the first start the tank counts as uniform unless a draw had already
  left 3 L or more of cold water below the hot layer.
- *Model temperature error* keeps its samples: the two draws of 20/12 stay
  in it until 20 newer ones push them out. Expect it to come down over the
  following days, and expect fewer rescue recharges after an afternoon of
  heavy use.
- After a draw of 3 L or more, *Modelled temperature* shows
  `reconcile_source: outlet` (or `none`) until the next heating merges the
  layers or the thermostat cuts off; `sheath` appears only in a uniform
  tank.

## [0.26.2] - 2026-12-20

Documentation only: the coordination protocol document is the one
SolarSplit 0.13.0 publishes.

### Changed

- [docs/coordination-protocol.md](docs/coordination-protocol.md) is now the
  *SolarSplit coordination protocol*, a standard any integration can follow:
  SolarSplit is the coordinator and each integration that manages one of its
  loads is a participant with its own session. It adds the profile of relay
  loads (`switched`, used by PoolWise on the filtration pump), its messages,
  the arbitration between participants and a checklist to integrate a new
  one. The document is byte for byte the same in SolarSplit, TankWise and
  PoolWise.
- Nothing changes for TankWise: it is the participant of the `regulable`
  profile, with the same messages, fields and meaning, and the protocol
  stays at version 1. No code changed in this version.

### When updating

- Nothing to do. No option, entity or stored data changes, and nothing
  learned is lost.
- TankWise works with SolarSplit 0.13.0 and with the earlier versions it
  already worked with. With SolarSplit 0.13.0, hot water at risk (the
  `critical` urgency of TankWise) goes first even over the requests of
  another participant, such as PoolWise.

## [0.26.1] - 2026-12-19

### Fixed

- **Guests raised the appointments after their end.** With Guests on until
  Sunday 20/12 at 23:59 (three extra people, appointments raised by 1.62),
  the plan asked for 89 L for the shower of Monday 21/12 at 06:30, whose
  appointment is 55 L: the litres of each appointment were raised as a
  whole, so every block of the horizon was, whenever it started. Now only
  the blocks that start before *Guests until* are raised: the afternoons of
  Saturday and Sunday still ask for a full tank (160 L for the 150 L set)
  and Monday morning for its 55 L. The guardian, *Plan at risk* and the
  litres and required temperature of each appointment follow the same rule,
  with the next start of the appointment.
- Guests on with no end set counts, for this too, with the end it gets when
  switched on: 23:59 of the next day.

The extra demand of the forecast already stopped at *Guests until*, slot by
slot; a test now checks it over the same 48 hours.

### When updating

- Nothing to do: no migration, no new options or entities, and nothing
  learned is lost. With Guests on, the plan is computed again at the first
  update with the appointments after its end at their own litres.

## [0.26.0] - 2026-12-19

Guests and atypical days. A weekend with guests used far more hot water than
any usual weekend (98 L by 17:40 on a Saturday whose usual day is 109 L, and
143 L on a strong one): while it lasts the plan must count on more water,
and afterwards the usage profile must not learn it as the new normal.

### Added

- **Guests mode.** Switch *Guests* (`switch.tankwise_guests`), number
  *Guests: extra people* (`number.tankwise_guests_extra_people`, 0 to 10,
  default 2) and date and time *Guests until*
  (`datetime.tankwise_guests_until`). While it is on:
  - the demand forecast of each day rises by the extra people times the new
    advanced option *Guests: shower litres per extra person* (default 40 L
    at the shower temperature), spread over the day as the usual day of that
    type; the plan, the rescue recharge and *Plan at risk* use it;
  - the appointments rise in the same proportion as the day does
    (`1 + extra / usual day (P50)`, at most three times), never beyond what
    a full tank gives; the guardian checks the raised litres. The litres set
    in each appointment are not changed;
  - every day with Guests on at any moment is marked as atypical.
  It switches itself off at *Guests until*; switched on with no end (or one
  in the past), at 23:59 of the next day. The switch has the attributes
  `until`, `extra_people`, `extra_kwh_per_day` and `appointment_factor`, and
  the mode is kept across restarts.
- **Atypical days.** Services `tankwise.mark_atypical_day` and
  `tankwise.unmark_atypical_day` (optional `date`, today by default, and
  `config_entry_id`; they return whether anything changed and the days
  marked) and button *Today is an atypical day*
  (`button.tankwise_mark_today_atypical`). An atypical day is left out of
  the usage profile, of the litres suggested for the appointments and of the
  margin shortages add to the forecast. The tank model (heat losses,
  cut-off, probe correction, `k_use`) and *Model accuracy* still learn from
  it. Marking is retroactive and reversible: the day is kept, and the
  profile is computed again without it at once.
- **Attributes of *Hot water demand today***: `atypical_days` (the days
  marked, kept across restarts; they expire with the 120 days of history the
  profile keeps), `guests` and `guests_extra_kwh`.
- **Unusual demand.** Before 20:00, with Guests off and the day not marked,
  when today's draws are more than 20 % over the P90 of the whole usual day,
  the event `tankwise_unusual_demand` is fired once that day (`entry_id`,
  `name`, `date`, `observed_kwh`, `p90_kwh`, `observed_liters`,
  `p90_liters`). New notice *Unusual demand* in *Notifications* (off by
  default): "More hot water than usual is being used today. Are there
  guests? Switch Guests on or mark the day as atypical."
- The diagnostics include the atypical days and the guests mode.

### Changed

- The observed days the diagnostics list and the `observed_days` attribute
  count only the days the profile uses: atypical days are not among them.
- The card is not changed: it has no row of controls to put the switch in
  (its only control is the boost button of the heating row). The switch, the
  number and the date are ordinary entities for any dashboard.

### When updating

- Nothing to configure, no migration and nothing learned is lost. Four new
  entities, two services, one advanced option (default 40 L) and one notice
  (off). The store gains a section for the guests mode and, once a day is
  marked, the list of atypical days; an older version ignores both.
- To leave a past day with guests out of the profile, call
  `tankwise.mark_atypical_day` with its `date` (once per day). The profile
  attributes of *Hot water demand today* (`profile_p50`, `profile_p90`,
  `profile_liters_p50`, `profile_liters_p90`) show the usual day of today's
  type, so the effect on the weekend profile is seen on a weekend day.
- The unusual demand notice compares with the whole usual day, so it comes
  late in a day like the one above (98 L at 17:40 is still below 1.2 times
  the 143 L of a strong weekend day). It is a reminder, not a detector:
  switch Guests on when the guests arrive.

## [0.25.2] - 2026-12-19

How well the model follows the water, also for the draws made while the
element heats. For installations with an immersion outlet probe and a hot
water meter; nothing changes for the others.

### Added

- **Sensor *Model temperature error*** (`sensor.tankwise_model_temperature_error`,
  diagnostic, °C). The mean absolute difference over the last 20 draws
  between the temperature the model gave the hot layer when the draw started
  (before that draw anchors the model to the outlet) and the steady
  temperature the outlet then measured. Draws while the element heats count:
  with solar surplus most large draws do, and *Model accuracy* cannot use
  them. On 18 and 19/12 the ten draws of 8 L or more were 0.7 °C off on
  average (bias -0.2 °C, the largest 2.8 °C), nine of them while heating.
  Attributes: `samples`, `bias` (model minus outlet), `max_abs_error`,
  `last_error`, `last_model_temperature`, `last_outlet_temperature`,
  `last_draw_start`, `minimum_liters` and `draws` (the last 10 with `start`,
  `liters`, `model`, `outlet` and `while_heating`). Kept across restarts.
- **Not a sample**: a draw that did not purge the pipe (no steady outlet
  temperature), a hot water shortage, litres counted across a gap of the
  meter, a maintenance window, and a draw that started in the first 10
  minutes after a start of the integration.
- **Advanced option *Model temperature error: minimum litres*** (3 L by
  default, as for everything else learned from the outlet). Draws of fewer
  litres are left out of the sensor but kept, so the sensor is recalculated
  when the option changes; some 8 L counts showers only. Small draws tell
  less of the tank and more of the pipe, and they are also where the model
  is furthest: over the same two days the six draws of 2 to 6 L were over 2 °C
  off, and two of 3 L after hours at rest found the water 3.3 and 5.1 °C
  hotter than the model.
- **The sensor is filled from the history at the first start.** The samples
  are rebuilt from the recorded *Last draw* sensor (`start_temperature`,
  `outlet_stable_temperature`, `liters`, `shortage`, `estimated`,
  `while_heating`) with the same rules: the last 7 days at most, and only
  the draws made since the integration started with 0.25.1 or later (from
  the update entity of HACS; without it, from the first start after 0.25.1
  was published). A line in the log says how many were imported.
- Diagnostics: `temperature_error` with the samples kept.

### Changed

- Nothing in the tank model, the plan, the guardian, the boost or what is
  learned. *Model accuracy* is as it was, in litres and with the same
  samples: see below.

### Fixed

- **Nothing told how close the model was while the element heated.** *Model
  accuracy* had one sample since 18/12 because it leaves out the draws made
  while heating. It still does: its sample is the litres served plus those
  the model holds after the draw, and while the element heats the mean is
  moved by the energy counted, by the draw and by the probe in the sheath,
  with no reconciliation against the outlet at the end. Taking the energy
  that came in back out would compare the model with itself. The new sensor
  compares temperatures at the start of the draw instead, where the heating
  does not enter.

### When updating

- Nothing to configure, no migration and nothing learned is lost. One new
  sensor, one new advanced option (default 3 L) and a new section in the
  store; an older version ignores it.
- A minute or so after the first start the sensor shows the draws recorded
  since 0.25.1 was installed (look for "Model temperature error: N sample(s)
  imported" in the log). With HACS it waits for the update entity, up to
  5 minutes. The import runs once.
- The two temperatures are compared as measured: the water standing in the
  pipe is left out by the purge, and no other loss of the pipe is modelled.

## [0.25.1] - 2026-12-18

The plan counts the hot water as the sensor does, and the model no longer
runs above the water between thermostat cut-offs. For tanks with the probe
in the thermostat's sheath and a hot water meter; nothing changes for the
others.

### Changed

- **The plan uses the two layers.** It gets the cold layer and the hot one
  from the model and turns energy into litres as *Hot water available* does,
  also along its horizon: at rest the hot layer cools and mixes, a heating
  warms the cold layer until it meets the hot one, a draw takes hot water
  out and lets mains water in below. How it decides is unchanged; only the
  litres it believes are there.
- **Inside an appointment the water left is counted on the layers**, not on
  the energy above a 25 °C mean. A full 100 L tank at 60.8 °C gives an
  appointment 159 shower litres, as the sensor says, where *Insufficient
  capacity* counted 127 L. *Insufficient capacity* and the rescue recharges planned for long
  appointments go down accordingly.
- **The probe in the sheath holds the model while the element heats.** The
  thermostat shares the sheath: while the element draws power and the probe
  rises with it, the water is not above what the probe reads, less its
  offset. The model follows it within minutes instead of running up to a
  full tank on the energy counted. With the thermocline below the probe
  only, as at rest.
- **At rest the probe is heard as soon as it is steady** (less than 0.5 °C
  in 10 minutes, no draw in the last 30 minutes), no longer only 30 minutes
  after a heating.

### Fixed

- **A rescue recharge planned with the water still in the tank.** After a
  32 L shower the tank held 68 L at 51 °C (84 L available) and the plan,
  inside the evening appointment, counted the energy above a 25 °C mean:
  62 L, and some 1.5 kWh of rescue at the peak price. With 60 L left to
  serve it now plans none; with more left than the tank holds it still
  rescues the difference.
- **The model sat 8 °C above the water for a day and a half** (60.6 °C
  against 52.7 °C at the outlet). With the meter the probe never corrected
  the model downwards; a 57 L draw and its reheat left it some 3 °C high;
  the tank cools faster at rest than the model; and every heating took the
  model back to its ceiling, where the plan saw a full tank and stopped the
  heating 1.5 to 6 °C short of the thermostat, so no cut-off came to correct
  it. The update to 0.23.0 added 2.6 °C once (the offset of the probe came
  into force with the model above its new ceiling). The heater energy was
  never the cause: it is the measured one, and a power of zero with the
  regulator asking for heat already counts as a cut-off.

### When updating

- Nothing to configure: no new option, entity or attribute, no migration,
  and nothing learned is lost (cut-off, losses, probe offset and `k_use`
  are untouched).
- A model that is above the water comes down by itself: within minutes at
  the next heating, or over an hour or two at rest. *Modelled temperature*,
  *Hot water available* and the plan follow; `reconcile_source` shows
  `sheath` once the probe agrees with the hot layer at rest.
- Expect fewer and smaller rescue recharges inside long appointments, and a
  lower *Insufficient capacity*. The guardian and the margin after
  shortages work as before.

## [0.25.0] - 2026-12-18

After a large draw the tank is kept as what it is, hot water above the cold
water that came in, and the hot water available is counted on that. For
tanks with the probe in the thermostat's sheath and a hot water meter.

### Added

- **The tank in two layers.** With the probe in the sheath and a hot water
  meter the model follows the cold layer at the bottom (the litres drawn
  since the tank was last mixed) and the hot layer above it, whose
  temperature the outlet probe sets in every draw long enough to purge the
  pipe. *Modelled temperature* has three new attributes: `thermocline_liters`
  (litres of the cold layer), `hot_layer_temperature` and `reconcile_source`
  (`outlet`, `sheath` or `none`). The layers of the profile (and the card)
  show the step.
- **The probe in the sheath corrects the hot layer when it can.** At rest and
  once it has stopped moving (less than 0.5 °C in 10 minutes), with the
  thermocline below it, a hot layer the model holds hotter than the probe
  reads (less its offset) is brought down to it, and the energy with it. A
  model that has drifted up is corrected before the next shower, not by it.

### Changed

- **Hot water available is counted on the two layers**, not on a slope from
  the top to the bottom. The hot layer above the useful temperature counts
  whole, times `k_use`; the share for a tepid tank is not applied while a
  probe measured the top in the last 3 hours and it is at least 8 °C above
  the shower temperature.
- **A cold probe in the sheath never lowers the hot layer.** Once the litres
  drawn reach the volume below the probe (less 5 L) it only says where the
  thermocline is.
- **Model accuracy takes no sample from a draw whose remainder no probe
  confirms**: a draw that did not run out, with the cold water at the probe
  in the sheath. Such a sample compared the model with its own estimate.

### Fixed

- **25 L available after a 32 L shower from a tank with 68 L of hot water.**
  On a 100 L tank at 51 °C (the outlet), a 32 L shower left a mean of
  39.9 °C: 68 L at 51 °C over 32 L of cold water. Read as a slope, only 52 L
  were above the useful temperature, the tepid share halved them, and 25 L
  were published. Now about 84 L (`68 · (51 − 16) / (40 − 16) · 0.85`).
- **A first accuracy sample of 90.5 L (57.5 %)** on that draw: 157 L
  predicted against 42 L served plus the 25 L just published.

### When updating

- Nothing to configure: no new option, no migration, nothing learned is
  lost (cut-off, losses, probe offset and `k_use` are untouched).
- The stored samples of *Model accuracy* are discarded once, with a line in
  the log; the sensor is unknown until the next measured draw that
  qualifies.
- The two layers start from the stored energy at the first reading; the hot
  layer is measured from the next draw of a few litres on.
- The plan still turns energy into litres its own way (a slope and the
  `k_use` curve). After a large draw it can see fewer litres than *Hot water
  available* shows and start its rescue recharge early, as before (changed
  in 0.25.1).

## [0.24.0] - 2026-12-17

### Added

- **Boost switch** (`switch.tankwise_boost`): one control for the boost with
  a state of its own. On starts a boost, off cancels it, and it is on exactly
  while a boost runs: it goes off the moment the boost ends, whatever the
  reason. Icon `mdi:rocket-launch` on and `mdi:rocket-launch-outline` off.
  The *Boost* and *Cancel boost* buttons are kept.
- **How the last boost ended.** The boost switch and the *Boost active*
  sensor share their attributes: `target_temperature`, `start`,
  `expected_end`, `deadline`, `minutes_left`, `energy_kwh`, `cost` and, once
  the boost has ended, `end`, `end_temperature` and `end_reason`
  (`reached_target`, `thermostat_cutoff`, `deadline`, `safety`, `cancelled`
  or `skipped_already_hot`). They stay until the next boost, also over a
  restart.
- **A boost that is not needed does not start.** With the tank already at
  the boost target or within 0.5 °C of it (the probe, or the mean
  temperature the entities show, whichever is hotter) nothing is switched.
  The `tankwise_boost_skipped` event fires with the `temperature` and the
  `target`, and a persistent notification says why, in the language of Home
  Assistant; it also goes to the notification targets of the options when
  there are any.
- **Card: a Boost / Cancel boost button** in the heating row, on the new
  switch, outlined when there is no boost and filled while one runs. After a
  press it is disabled until TankWise answers (5 seconds at most). New card
  option `show_boost_button` (on by default), in the visual editor.
- **Card: the boost on the dial.** While a boost runs the dial says *Boost*
  with the target of the boost, and the heating row reads *Boost until
  60 °C* with the time left and the real power. A boost that was not started
  because the tank was hot is told for a few seconds.
- *Actuator* sensor: attribute `pending_mode`, the state TankWise has just
  ordered and the actuator has not confirmed yet.
- *Requested power* sensor: attributes `source` (`boost`, `guardian`,
  `grid`, `surplus` or `none`) and `surplus_w`.

### Changed

- The sensor *Requested surplus power* is now **Requested power**: while
  TankWise holds the actuator on (a boost, the guardian, a heating of the
  plan) it shows the power of the element, and otherwise the surplus the
  plan wants, as before. Its entity ID and unique ID do not change. The
  `tankwise_power_request` event and what SolarSplit is told are unchanged:
  the surplus wanted and its priority.
- Card: the target of the dial is labelled *Plan* when it is the plan's, and
  the line under the dial gives the slot it applies to (*Plan target ·
  14:30–15:00*). The dial and the Boost button use the boost switch instead
  of the two buttons.
- A boost was already refused with the probe at its target; it is now also
  refused within 0.5 °C of it, and when the mean of the tank is there.

### Fixed

- **The actuator sensor showed the state before each order for up to a
  minute.** The state was written right after the order was sent, before the
  regulator obeyed (some 110 ms later), and not again until the next sample:
  after starting a boost it said `automatic`, after cancelling it said
  `manual`, and pressing again before the next sample kept it wrong.
  TankWise now follows the entities of the actuator (the mode switch, the
  regulator mode entity, the output switch, the regulator sensor and the
  real power) and writes the *Actuator* sensor, the *Requested power* sensor
  and the `heating` and `origin` attributes of the *Target temperature*
  sensor as they change. An order that is not confirmed yet is shown as
  `pending_mode`, never as the state.
- **The requested power stayed at 0 W during a boost**, with the element at
  full power.
- **A boost started with the tank above its target** (60.9 °C for a target
  of 60 °C): the boost looked at the probe alone, which read lower than the
  mean of the tank, switched the regulator and heated for a few minutes.
- Card: with the element heating and the next heating of the plan still to
  come, the heating row gave the origin and the end of that future heating
  (*Heating now · Off-peak grid · until 15:00*) as if it were the one in
  progress.

### When updating

- Nothing is lost and nothing has to be configured: no migration, no new
  option in the integration. One entity is new, `switch.tankwise_boost`.
- **Replace the tile cards of the Boost and Cancel boost buttons with the
  new switch** (a tile of `switch.tankwise_boost`), or remove them and use
  the Boost button of the TankWise card. The switch shows whether a boost is
  running; the buttons only showed when they were last pressed. Conditional
  cards on `binary_sensor.tankwise_boost_active` are no longer needed for
  this.
- The buttons, the services and the blueprint keep working: automations
  need no change.
- Reload the dashboard once (or clear the cache of the companion app) so
  the browser takes the new card.

## [0.23.0] - 2026-12-16

### Added

- **Energy measured in each draw, with an immersion outlet probe.** A probe
  in the water of the outlet reads the tank only while water flows and once
  the pipe is purged. In each metered draw TankWise now finds the end of the
  purge (a steady reading that can be hot water, or the litres of the new
  advanced option *Outlet pipe purge*), measures the energy delivered from
  there on, `Σ litres · 1.163 Wh/(L·K) · (T_out − T_in)`, with the inlet
  temperature of that same draw when the inlet probe found it steady (else
  the learned mains temperature), and reconciles the model with it: the
  hottest water of the draw was the top of the tank, so the mean was at most
  that. The *Last draw* sensor has the attributes `energy_measured_kwh`,
  `outlet_stable_temperature`, `purge_liters` and `inlet_temperature`.
  Without an immersion probe nothing changes.
- **Model accuracy** sensor (diagnostic): the mean error, in litres, between
  the useful litres promised when each of the last 10 draws started and what
  was measured; attributes `error_percent`, `bias_liters`, `samples`,
  `probe_offset`, `purge_liters` and `discarded_shortages`.
- **The probe in the thermostat's sheath anchors the model all the time**,
  and at rest it measures the mixing: across a quiet night its deficit under
  the mean fades, which gives the time constant of the mixing without
  waiting for two draws.
- **Guardian.** Some minutes before each appointment (option *Guardian:
  check before each appointment*, 45 by default; 0 = off) TankWise checks,
  with what the model measures then, that the useful litres cover the
  appointment, the reserve and the margin after shortages. If they do not,
  it heats from the grid, through the order of a planned grid heating and
  with every safety, until they do, the tank is full or the appointment
  starts. SolarSplit in cooperative mode sees it as a rescue (urgency
  `critical`, one more period of the grid heating plan). New **Guardian**
  switch (on by default), **Guardian active** binary sensor with the last
  intervention, event `tankwise_guardian` and logbook entries. An
  intervention survives a restart.
- **Notifications** (optional, none by default): *Notifications* chooses the
  notices (plan at risk, guardian activated, confirmed hot water shortage),
  *Notification targets* the notify entities or notify actions that receive
  them (empty: a persistent notification) and *Plan at risk: notify after*
  (10 minutes) how long the plan must stay at risk. Texts in English and
  Spanish.
- **Reset cut-off calibration**: service `tankwise.reset_cutoff_calibration`
  and a diagnostic button, for when the probe of the tank is replaced. They
  forget the learned thermostat cut-off and what was measured with that
  probe; heat losses, heater power, usage profile, usable factor and mains
  water temperature are kept.
- *Hot water available* has the attributes `hot_liters` (litres of hot water
  as stored, before mixing with cold; the state is litres at the shower
  temperature) and `usable_factor_now`.
- Advanced options *Shortage: minimum litres* (3 L) and *Shortage: minimum
  missing energy* (50 Wh).
- The diagnostics list the purges measured, the shortages discarded with
  their reason, the accuracy samples, the last reconciliation with a draw,
  the offset of the tank probe and the guardian.

### Changed

- **Realistic useful litres.** The usable factor (`k_use`) is never above
  0.95 (it could reach 1.5), and draws that did not run out (lower bounds)
  no longer raise it above the default until an exact sample exists: two
  bounds of 1.005 and 1.216 made a full 100 L tank "hold" 212 shower litres.
  A tepid tank now gives a smaller share of what its profile holds than a
  hot one (with the probe in the sheath: half of `k_use` with the top up to
  8 °C above the shower temperature, all of it from 18 °C, until samples near
  that temperature are learned): a tank at 43.9 °C with the top at 48 °C
  promised 74 L and the shower ran cold after 30 L. The plan uses the same
  curve.
- **The mean of the model never exceeds the learned cut-off** by more than
  0.5 °C. With an immersion outlet probe and the tank probe in the sheath,
  the first long draw after each cut-off measures how much the tank probe
  reads above the water delivered (4.8 °C on a thermocouple: 64.6 °C
  expected, 59.8 °C delivered), and the mean of a full tank is the cut-off
  less that offset.
- **A small or unpurged draw is not a shortage.** A shortage needs at least
  3 L below the comfort minimum (or 50 Wh missing, with an outlet probe),
  and with an immersion outlet probe the readings before the purge of the
  pipe do not count: 2 L at 25.9 °C right after a recharge, or 1 L in a draw
  of 2-6 L, raised the margin of the plan. The ones not counted are in the
  diagnostics with their reason.
- **A heavy evening is reheated before the peak hours.** A grid heating of
  more than two hours is split with a pause before its last two hours. The
  pause used to go after the first two hours, which pushed the heating back
  round after round until its last part landed on the hour before the
  appointment: 0.4 kWh at the peak price in the test case, now 0.04 kWh.
- The guardian only watches over a plan; in degraded mode the degraded rule
  heats before each appointment, as before.

### Fixed

- **`<appointment>` required temperature** now shows the temperature of the
  plan's block, the same value as the `required_temperature` attribute of
  the predicted temperature sensor (62.9 against 51.2 °C on 5/12: it ignored
  the layers, the top and the margin after shortages). Without a plan it is
  the estimate from the litres, and the new `source` attribute says which.
- **False "hot water meter failing" (`flow_meter_suspect`).** With the probe
  in the sheath, the litres counted since the last full charge were lost in
  a restart, and a reheating after the charge (a rescue recharge, the
  surplus) left a tank that was no longer the full charge the litres are
  compared with: the meter was taken as failing with 0 L and 7 L counted.
  The litres are now saved and a reheated charge is not checked.
- With an immersion outlet probe and the tank probe in the sheath, the
  diagnostics no longer report `immersion_mismatch`: the samples measure the
  offset of the tank probe (`tank_probe_offset`).

### When updating

- No migration of the config entry or of the store. Nothing learned is
  lost: heat losses, cut-off, heater power, usage profile and mains water
  temperature are kept (tested with the entry and the store written by
  0.22.0).
- The useful litres published will be lower where the usable factor had
  been raised above 0.95 by lower bounds, and in a tepid tank. The plan
  heats accordingly.
- The **guardian is on** after updating, 45 minutes before each appointment.
  Turn the *Guardian* switch off, or set the option to 0, to keep the
  previous behaviour.
- Notifications are off until chosen in **Options → Parameters**.
- After replacing the probe of the tank, call
  `tankwise.reset_cutoff_calibration`.
- SolarSplit needs no update: the coordination protocol does not change.

## [0.22.0] - 2026-12-16

### Changed

- **A cold water sensor on the inlet pipe is read only during draws that
  purge the pipe.** At rest the pipe takes the temperature of the room and of
  the heat rising from the tank (17–21 °C on a December night, with the mains
  at 12–13 °C), so with the *Cold water sensor location* set to *On the inlet
  pipe*:
  - the sensor is read only while hot water is drawn, seen with the **flow
    rate of the hot water meter** (above 1 L/min), as each reading arrives
    and not once a minute. This location now requires the *Hot water flow
    rate* input: the options ask for it;
  - a draw counts only with at least the minimum volume (5 L by default) and
    a steady reading (less than 0.2 °C of change in 30 s). A tap closed
    before that is discarded: a basin tap at 9.3 L/min for 26 s took the
    sensor from 21.2 to 17.1 °C, still falling;
  - each valid draw gives its lowest steady reading, and the mains water
    temperature is the mean of the last 5 valid draws. It is kept across
    restarts;
  - readings outside 2–30 °C, unknown or unavailable are dropped, and nothing
    is learned during a maintenance window;
  - without a valid draw in 7 days (by default) the regional table is used
    again.

  Before, the pipe used a 24 h mean of every reading (the room, not the
  water) until the first draw, and then the coldest reading after the first
  minute of any draw the tank model detected.
- The input is now called **Cold water inlet temperature sensor**, and its
  help says that on the pipe it is used only during the draws. A sensor in
  the cistern works as before.

### Added

- Two options in **Options → Inputs** for a sensor on the inlet pipe:
  **Inlet pipe: minimum draw volume** (5 L, from 1 to 50) and **Inlet pipe:
  days a draw stays valid** (7, from 1 to 60).
- The diagnostics list the valid draws kept (`mains_sensor.draws`).

### When updating

- With the sensor **in the cistern**, or without a cold water sensor: nothing
  to do, and nothing changes.
- With the sensor **on the inlet pipe**: the value it had is dropped (it was
  not known to be mains water) and the regional table is used until the
  first valid draw, usually the first shower. Check that the *Hot water flow
  rate* input is set: without it the sensor is never read. The source in use
  is the `source` attribute of the *Mains water temperature* sensor.
- No migration of the config entry or of the store, and nothing else learned
  is touched.

## [0.21.2] - 2026-12-15

### Changed

- **The screenshots of the card in the README are in English**, like the rest
  of the documentation: the same four moments, themes and sizes, with the
  texts and the decimal point of the English card. The card itself does not
  change: it is still in English or Spanish, after the language of the user.
- `frontend/scripts/screenshots.mjs` takes the pictures in English by default.
  Another language is asked for explicitly and written to a directory of its
  own: `node scripts/screenshots.mjs --lang=es /tmp/card-es`.

### When updating

- Nothing to do: only the pictures of the documentation and the script that
  takes them change. The integration and the card are the same as in 0.21.1.

## [0.21.1] - 2026-12-14

### Changed

- **The card draws the connections of the tank where a vertical electric water
  heater has them: both under the tank**, seen from the front, the hot water
  outlet on the left and the cold water inlet on the right. The pipe on top is
  gone. Inside the water, the outlet has its dip tube, thin and translucent,
  up to the top cap (that is where it takes the hot water from), and the inlet
  is a short tube under a small baffle near the bottom; the element stands
  between the two. Each pipe has its pill under it: the outlet temperature in
  the colour of the top layer and the mains water in blue.
- **Tapping the outlet or the inlet opens its entity**: the pipe or the pill
  of the outlet opens the *Estimated outlet temperature*, those of the inlet
  the *Mains water temperature*.
- **A larger target temperature dial.** It fills the width of its column: 30 %
  larger on a dashboard column, 14 % on a 360 px phone. The compact size keeps
  the dial it had.
- The label of the comfort line goes under the line when there is no room
  above it.

### When updating

- Reload the browser (or the Home Assistant app) after restarting Home
  Assistant: the URL of the card carries the version, so the new card is
  loaded then. Nothing else to do: no option, entity or stored data changes.

## [0.21.0] - 2026-12-14

### Added

- **A Lovelace card, `tankwise-card`, that comes with the integration.** It
  draws the tank in layers with their temperatures and the comfort boundary,
  the litres available for a shower, the charge, a dial with the target
  temperature, the next appointment, the heating and the actuator, the cost of
  today and the shortages of the last 7 days. TankWise serves the card and
  adds it to the dashboard resources by itself (with the version in its URL):
  there is no separate repository, nothing to install from HACS and no
  resource to add. Choosing the TankWise entry is all its configuration; the
  visual editor has the title, the theme (`glass` or `auto`), the size (`full`
  or `compact`), switches for the dial, the appointment, the heating, the
  actuator and the footer, a read-only dial and the animations. English and
  Spanish. See *Lovelace card* in the README.
- **A boost from the dial of the card.** Dragging the knob, the − / + buttons
  or the arrow keys ask for a boost to that temperature after a 3 second
  countdown that can be cancelled. It writes the *Boost target* number and
  presses the *Boost* button, so it is the boost of that button, with its
  maximum duration, its safeties and the safety maximum as the limit.
- **The temperature profile in layers**, as attributes of the *Modelled
  temperature* sensor: `layers` (from the bottom up, each with `volume_l` and
  `temperature`), `tank_volume_l`, `uniform`, `comfort_temperature`,
  `liters_above_comfort`, `comfort_boundary_height`, `outlet_temperature` and
  `inlet_temperature`. It is the profile the model counts the useful litres
  on: one layer per 10 L of the configured volume, with the energy of the
  layers equal to the stored energy; a mixed tank is uniform at the mean
  (`uniform: true`). Not recorded.
- **Target temperature sensor** (`sensor.tankwise_target_temperature`): what
  the tank is being heated to or will be next, with `source` (`plan`, `boost`,
  `anti_legionella` or `idle`), the expected `start` and `end`, `heating`,
  `origin` (`grid`, `solar`, `rescue` or `boost`), `energy_kwh`, `minimum` and
  `maximum`.
- **What switches the water heater is an option** (*What switches the water
  heater*, in the wizard and in **Options**; default: regulator). Besides a
  regulator with a manual mode, TankWise now works with an **on/off plug or
  relay** (new option *Water heater plug or relay*: on to heat, off when done,
  with the same safeties; no solar surplus is expected) and with **none**
  (it watches, learns and plans, and sends no orders). The regulator manual
  mode and the power switch are required only with a regulator.
- **Actuator sensor** (`sensor.tankwise_actuator`): `automatic` or `manual`
  for a regulator, `on` or `off` for a plug, `none`; attributes `type`,
  `mode`, `regulator_mode`, `percent`, `on`, `heating`, `power_w` and
  `entity_id`.
- The blocks of the *Heating plan* sensor have `liters` (the shower litres the
  appointment block needs).

### Changed

- **Changing the *Boost target* number while a boost runs moves the target of
  that boost** (until now it only applied to the next one). Its start, maximum
  end and energy stay; the logbook says the new target. Lowering the safety
  maximum below it lowers it too.

### When updating

- Nothing to configure: the config entry is migrated (2.4 → 2.5) and stored as
  a regulator, which is what every installation was, so it controls the same
  entities in the same way. Nothing learned is lost; the store does not
  change.
- Two new sensors appear: *Target temperature* and *Actuator*.
- The card is registered by itself when Home Assistant starts with 0.21.0.
  **Reload the browser** (or close and open the app) once after updating so
  it loads; then add it from the card picker (*TankWise*) or with
  `type: custom:tankwise-card`. If the dashboard resources are kept in YAML,
  the card is loaded as an extra module and needs no entry there either.
- Home Assistant now loads `http` and `websocket_api` before TankWise (they
  are part of every installation).
- SolarSplit: no change; the coordination protocol is the same.

## [0.20.2] - 2026-12-12

### Added

- **The reclose margin of the thermostat is learned.** After a cut-off,
  `accepts_heat` (what TankWise tells SolarSplit in cooperative mode) is true
  again once the tank is this margin below the learned cut-off temperature.
  A reclose is the element drawing more than 50 W again after an observed
  cut-off; its drop is the learned cut-off temperature less the model's
  temperature at that moment. The margin is the median of the last 10 drops,
  within 1.5 and 8 °C. A reclose is not used when:
  - no heat was on offer for at least 5 minutes before it (the regulator
    asking for power, a power request above 0, or the plan heating from the
    grid): the element then started when the power came, not when the
    thermostat closed;
  - hot water was drawn since the cut-off: the drop is not the thermostat's;
  - a maintenance window was open since the cut-off, the temperature is not
    known, or it is above the learned cut-off.

  The samples are saved across restarts and forgotten with the tank
  (`tankwise.reset_learning` with `tank` or `all`).
- The *Thermostat cut-off temperature* sensor has the new attributes
  `reclose_margin`, `reclose_samples` and `last_reclose_rejection` (why the
  last reclose was not used), translated to English and Spanish.

### Changed

- **The reclose margin starts at 3 °C instead of 5 °C.** On a real 100 L
  heater the thermostat closed again 2.5 to 3.5 °C below its learned cut-off,
  and at rest the tank cools about 0.37 °C/h: with 5 °C the heater did not get
  the surplus back for the rest of the afternoon after a cut-off when an EV
  charger was taking it.

### Fixed

- Tests: the resend of `heater_need` after 15 minutes failed once in CI. The
  periodic refresh is a background task, and at the change of slot it waits
  for the optimiser in the executor; the test did not wait for it, so on a
  slow machine the following minutes got no refresh and the resend, due in
  the very last minute of the test, never came. The test now waits for the
  background tasks, and a new one runs it with a slow optimiser. The code did
  not change: in real use a late refresh only delays a message by a minute.

### When updating

- Nothing to configure: no new options or entities, and nothing learned is
  lost. The store gets a new section for the reclose samples, with no
  migration. The margin is 3 °C until the first reclose is observed.
- The coordination protocol does not change and SolarSplit does not need an
  update (0.9.1 or later for `accepts_heat`).

## [0.20.1] - 2026-12-12

### Added

- **TankWise tells SolarSplit whether the tank takes heat.** In a cooperative
  session the `capacity_now` message has two new fields, both optional in
  version 1 of the protocol (`docs/coordination-protocol.md`):
  - `accepts_heat`: false when the thermostat is open or the tank is within
    1 °C of its learned cut-off temperature; true when it can absorb heat;
    null without a temperature. It describes the tank, whatever TankWise's
    mode. TankWise does not see the thermostat, only what it does: after an
    observed cut-off it is false until the element is seen drawing power
    again (more than 50 W) or the tank is 5 °C below the cut-off; after a
    restart the thermostat is taken as closed until a cut-off is observed.
  - `heater_w`: the learned power of the element, also when `max_w` is 0.

  SolarSplit 0.9.1 uses them to decide when the surplus is the heater's and
  when it goes to the loads behind it, such as an EV charger that follows the
  surplus: before, once the charger had taken the surplus of a heater whose
  thermostat had cut, the heater did not get its place back when the
  thermostat closed again.

### Changed

- `capacity_now` is also sent at once when `accepts_heat` changes or the
  learned power of the element changes by 50 W. `max_w` and `wanted_w` mean
  what they meant.

### When updating

- Nothing to configure: the settings and the entities do not change, and
  nothing changes outside a cooperative session. Update SolarSplit to 0.9.1
  too: an older SolarSplit ignores the new fields and works as before, and
  SolarSplit 0.9.1 with an older TankWise works as SolarSplit 0.9.0.

## [0.20.0] - 2026-12-07

### Fixed

- **TankWise could close a heater switch that something else had opened.**
  When the regulator stays unavailable while TankWise heats, TankWise opens
  the heater switch as a last resort and closes it again when the regulator
  returns. It only remembered that it had ordered the cut, so it also closed
  the switch in two cases where the cut was not its own, for example with a
  safety automation that cuts the water heater's supply:
  - the switch was opened by something else within the margin, before
    TankWise's own order: TankWise ordered the cut anyway, took it as its
    own and closed the switch later;
  - something else ordered the switch off after TankWise's cut: nothing
    told the two cuts apart.

  Now the cut is TankWise's own only if the switch was on when TankWise
  ordered it off and then went off with the context of that order. A switch
  already off is not cut nor marked. After its own cut, any state change of
  the switch with another context (also becoming unavailable) and any order
  to switch it on, off or toggle it from something else (also when the
  switch is already off and its state does not change, and when the order
  is aimed at an area, a device, a label or every entity) make the cut
  somebody else's for good. The rule does not change: a switch that
  TankWise did not open is never closed; when in doubt it stays open and a
  repair issue says why.
- The mark of TankWise's own cut was saved up to 300 s later, so a crash of
  Home Assistant could lose it or bring back an old one. It is now saved at
  once, with the context of the cut, whenever it is set or dropped.

### Added

- Advanced option *Safety cut entity* (*Configure → Installation parameters
  → Advanced options*), empty by default: a binary sensor, an
  `input_boolean` or a switch that your safety automation switches on when
  it cuts the water heater's supply. While it is on, unknown or unavailable,
  TankWise never closes the heater switch nor switches the regulator's
  manual mode on (it goes back to automatic if TankWise had it in manual
  mode, and a boost ends). When it goes on, a cut made by TankWise is no
  longer its own.
- Repair issue *The water heater switch stays off*, in every mode, when
  TankWise does not close a switch that it opened, with the reason:
  something else touched it, the safety cut entity went on, its last change
  is not TankWise's cut, or TankWise is waiting for the probe, for the tank
  to cool below the safety maximum or for the safety cut entity. The reason
  is also written to the logbook, and the diagnostics show `heater_cut`,
  `heater_cut_released`, `heater_open`, `safety_cut_entity` and
  `safety_cut`.

### Changed

- When the regulator returns after TankWise's own cut, the heater switch is
  closed only if the last change of the switch is that cut, the switch is
  still off, the probe is available and below the safety maximum and the
  safety cut entity is off. Without the probe, with the tank at the safety
  maximum or with the safety cut entity unknown, TankWise waits and closes
  it afterwards. This also applies in shadow and off, where TankWise still
  gives back its own cut and nothing else.
- After a restart of Home Assistant in the middle of a cut the switch has a
  new state, so TankWise cannot tell whether it was touched: it stays open,
  with the repair issue. A reload of the integration keeps the cut.
- The cut is ordered only when the switch is on, and the order is repeated
  every minute while it stays on. It counts for the *regulator keeps
  disconnecting* repair issue once the switch has gone off.

### When updating

No migration, and nothing learned is lost. The only new option, *Safety cut
entity*, is empty: without it TankWise already stops closing a switch that
something else touched. If you have a safety automation that cuts the water
heater's supply, configure it: create a helper (`input_boolean`), make the
automation switch it on when it cuts, and choose it in *Configure →
Installation parameters → Advanced options → Safety cut entity*. Switch the
helper off yourself once the problem is solved. If TankWise had the heater
switch open at the moment of the update, it stays open with a repair issue:
switch it on yourself.

## [0.19.0] - 2026-12-06

### Added

- Cooperative mode with SolarSplit, phase 3: the data messages of
  `docs/coordination-protocol.md`. In a cooperative session, and only to a
  SolarSplit that announced them, TankWise sends `heater_need` (energy and
  target temperature before the next appointment, the tank temperature and
  whether it is full), `capacity_now` (what the heater can take now, 0 W
  when the tank is full, and what the plan wants from the sun),
  `urgency` (`critical` while the plan puts hot water at risk for its own
  reasons, `soon` while it needs the sun to avoid the grid), `solar_value`
  (what one kWh of sun saves per hour, an estimate from the plan's later grid
  heating) and `grid_heating_plan` (the plan's grid heating periods).
- The *Coordination* sensor has a new attribute `data_received` (when each
  message from SolarSplit last arrived); the diagnostics show the payloads
  sent and received and where the reserve came from (`reserve_source`).

### Changed

- In a cooperative session the plan takes the reserve from SolarSplit's
  `surplus_forecast` message instead of the *Reserved surplus* input. Until
  the first message arrives, and whenever the session is not cooperative
  (SolarSplit not installed, cooperative mode off, `degraded`), the input
  works as before.
- SolarSplit 0.7.0 takes the water heater's urgency from the `urgency`
  message instead of *Plan at risk*. The regulator or probe being unavailable
  still turns *Plan at risk* on, but no longer moves the heater ahead in
  SolarSplit's priorities in a cooperative session (the sun does not help
  there).

### When updating

Nothing to do: the settings and the entities do not change. Update SolarSplit
to 0.7.0 too so that the data messages flow; with an older SolarSplit the
session works as in 0.18.0.

## [0.18.0] - 2026-12-03

### Added

- New option *Safety automations* (*Configure → Installation parameters*),
  empty by default: automations that only switch the water heater or the
  manual mode off (for example, a cut if the triac gets stuck conducting).
  They are not reported in the *Conflicting automations* repair issue.
- The diagnostics show the safety automations next to the conflicting
  automations.

### Changed

- The *Conflicting automations* repair issue says that an automation can be
  marked as a safety automation in the options, besides the blueprint hint.
- The conflict check is redone as soon as the list of safety automations
  changes, so the repair issue is updated (or cleared) at once.

### When updating

- Nothing to do. The list is empty, so the same automations as before are
  reported until you add some.

## [0.17.0] - 2026-12-03

### Added

- Cooperative mode with SolarSplit, phases 1 and 2. The contract between the
  two integrations is the new
  [docs/coordination-protocol.md](docs/coordination-protocol.md), the same
  file in both repositories: detection, the `energy_coordination` events on
  the Home Assistant bus, the hello with the protocol version (1), the
  heartbeat every 60 s, the mode states and the behaviour in every situation,
  and the data messages of the next phases (defined, not implemented).
- TankWise detects a loaded SolarSplit entry that manages the same water
  heater (an entity of the regulator in common, or entities of the same
  regulator device), greets it and sends it a heartbeat every 60 s. Without
  a heartbeat for 5 minutes the mode is `degraded` and TankWise goes on
  alone; a reload or a restart of either one recovers by itself. Only one
  of them installed: nothing is sent and the mode stays `independent`.
- New option *Cooperative mode with SolarSplit* (*Options → Parameters*), off
  by default. When SolarSplit is found on the same water heater, a repair
  notice says it can be enabled; it is never enabled by itself. With no
  protocol version in common, another repair issue asks to update them.
- New diagnostic sensor *Coordination*: `independent`, `proposed`,
  `cooperative` or `degraded`, with the agreed version, the time of the last
  heartbeat received and the last message as attributes; also in the
  diagnostics.

### Changed

- The mains water region has no default any more: it is chosen in its own
  step when TankWise is set up. Installations set up before keep theirs (an
  entry that never stored one gets the region it was using, the former
  default; config entry version 2.4).
- Tests, fixtures and examples use other regions; the replays of recorded
  histories use the mains water temperatures of the recorded installation.

### Notes

- In this version cooperative mode only knows whether SolarSplit is there
  and healthy: no planning or control decision changes, and the *Reserved
  surplus* input keeps working as before. The data messages and the single
  owner of the regulator come in the next phases.

## [0.16.5] - 2026-12-03

### Fixed

- Inside an appointment block a stratified tank could run dry unseen. The
  check after each slot's draws was the energy above the comfort level, the
  mains water for a stratified tank, below the floor of the plan's state
  (25 °C): a draw taken below that floor came back for free. The block floor
  is now never below 25 °C, so a block that empties the tank is a shortfall
  and the plan reheats it (on 2/12 the evening showers took the tank from
  62 to 27 °C).
- The slot right after a block could not be covered: inside a block only the
  block's own demand could be rescued, so the reserve right after it was at
  risk whatever the plan did. On 3/12 that left 11 L at risk at 22:00 all
  day (the plan at risk, and SolarSplit's priority on, for nothing) while
  the plan bought 1.96 kWh of rescue at 21:00-22:15 (0.70 €).
- A rescue no longer fills the tank: inside a block the grid goes in
  quarters of a slot, and the plan buys the energy missing plus a small
  margin (new advanced option *Rescue margin*, 5 L) at the cheapest moment
  that still arrives. Heating earlier in a cheaper hour or with surplus,
  losses included, wins over an expensive rescue whenever it costs less: an
  11 L risk at 22:00 with 0.20 €/kWh at 14:00 and 0.38 at 21:00 is covered
  with about 0.4 kWh at 14:00.

### Added

- *Insufficient capacity* sensor (L): the shower litres the most demanding
  block of the plan cannot fit in a full tank, with every block's litres
  needed, what a full tank gives, the litres short and the rescue planned
  (attribute `blocks`); `capacity_short_liters` on each block of the plan.
- Shortage events: the *Hot water shortages (7 days)* sensor lists each one
  of the week (attribute `events`: start, end, litres, litres that came out
  below comfort, energy missing, minimum temperature, the block it fell in
  or the nearest one within 2 hours). With the outlet probe a shortage
  records the litres below comfort and the energy they lacked to reach the
  shower temperature, and the usage profile counts that energy as demand.
- Optional input *Reserved surplus*: SolarSplit's sensor of the surplus the
  loads ahead of the water heater take (the pool pump until its daily
  minimum). The plan subtracts it from the expected surplus, hour by hour
  (`hours_if_not_urgent`, the reserve as if the heater were not urgent).
  When the plan with the reserve is at risk and the whole surplus covers it,
  the plan counts on the whole surplus, since SolarSplit gives the water
  heater priority while the plan is at risk, and keeps *Plan at risk* on
  with the new reason `solar_priority` (attribute `solar_priority` of the
  plan); no grid is bought for sun that will come.

### Changed

- Anti-legionella: any period of the probe at 60 °C or more for an hour is a
  cycle, whatever heated it (sun, grid, boost), and the last cycle follows
  it to its end (a sunny 12:00-17:00 above 60 °C counts from 17:00). The
  period in progress is saved, so a restart does not break it; a gap of the
  readings over 15 minutes does. New attributes `last_period`,
  `current_period`, `temperature_source` (`probe`: the real reading, never
  the model) and `probe_entity`. The cycle is planned after an hour with
  expected surplus before the deadline; from the grid only when no sun is
  expected before it, and not while the deadline is beyond the horizon.
  On 3/12 the 05:36 cycle was not an anti-legionella heating: the plan
  heated from 27 °C to the cut-off for the 06:30 appointment, and the tank
  stayed above 60 °C for an hour; the solar cycle of 2/12 had been counted.
- Compatibility test with the config entry and store saved by 0.16.4; each
  fixture is loaded at the end of the export it was written from.

## [0.16.4] - 2026-12-02

### Fixed

- Hot water available overestimated a tepid stratified tank. It counted all
  the energy above the mains water: on 2/12 at 04:00 (mean 32.6 °C) it showed
  62 L, and the morning had five shortages with almost every draw below
  38 °C. The useful litres now come from a layered profile (the mean, the
  water at the top and the mains water): only the layers at least 2 °C above
  the shower temperature count (a layer below it cannot give a shower at it,
  and the pipe loses some; new advanced option *Useful water margin over the
  shower temperature*), as litres at the shower temperature, times `k_use`.
  A tank above it gives the same litres as before; the tepid one of 2/12 at
  04:00, none (about 1 L was served above 38 °C). Shortages are still the
  outlet below the comfort temperature. The total energy, the plan's costs
  and the stored state do not change.
- The hot layer at the top only cooled by the losses; at rest it also mixes
  with the water below it. The evening's 50 °C over a 34 °C mean was about
  39 °C by morning. The time constant starts at 6 h and is learned from the
  outlet across quiet stretches (3 h or more without draws or heating: its
  excess over the mean at the end of a draw and at the next one), as the
  average of the last five, between 2 and 24 h, outliers dropped.
- The plan, the appointments and the boost in litres counted the same
  energy above the mains water. They now require the useful litres of the
  layers above that threshold (a uniform tank above it after a heating).

### Added

- `k_use` is learned from every draw measured at the outlet: the shower
  litres it served above the useful threshold against the useful litres
  of the profile when it started (above the same threshold). A shortage gives
  the exact value, a draw
  that did not run out a lower bound. Draws of 1-2 L (the pipe's water),
  draws while heating and estimated ones teach nothing. Before, only draws of
  20 % of the volume whose outlet had been at the shower temperature taught
  it, so the shortages of 2/12 taught nothing; samples of that basis are
  dropped (and learned again by a history import).
- Margin after shortages: a shortage session adds 10 L to every requirement
  of the plan and 2 °C to the temperature its useful layers must reach (up
  to 30 L and 6 °C; litres alone would not help a tank just above the
  threshold); three draws of 10 L or more in a row without a shortage take a
  step back. Attributes `top_temperature`, `shortage_margin_liters` and
  `shortage_margin_temperature` of hot water available; `mixing_tau_hours`
  and the samples `usable_bounds` and `mixing` in the model status; the
  margin and the mixing in the diagnostics.
- Compatibility test with the config entry and store saved by 0.16.3 (and
  0.16.2): no migration, nothing calibrated lost (UA, cut-off, outlet gain,
  demand profile); the store only gains the new keys, empty.

## [0.16.3] - 2026-12-02

### Changed

- The project moves to a new repository, github.com/horizonteroot/ha-tankwise,
  with its history starting here. The integration is the same: the domain
  (`tankwise`), the options, the stored state, the entities and the services
  do not change, so an installation of 0.16.x carries on as it was. Only the
  manufacturer of the device becomes "Horizonte Root".

## [0.16.2] - 2026-12-01

### Added

- `tankwise.reset_outlet_calibration` service and diagnostic button *Reset
  outlet probe calibration*, for when the outlet probe is moved or replaced:
  the gain and its samples are forgotten and the probe is not used until it
  has two samples again. Its readings before the reset are never used again,
  not even by a history import.
- `immersion: true` in the service: a probe in direct contact with the water
  is calibrated at once with a gain of 1.0. It keeps learning samples, and
  the diagnostics (`outlet_calibration`) show the learned gain and warn
  (`immersion_mismatch`) when it strays from 1.0 by more than 5 %. The
  estimated outlet temperature has a new `outlet_immersion` attribute.

### Changed

- The calibration samples of a history import are joined with the running
  ones (the same draw once) instead of replacing them when there are more.

## [0.16.1] - 2026-12-01

### Fixed

- The balance sample brought by the history import did not reach UA: the
  merge with the running model kept the running UA of its one rest window
  (0.746 W/K) because it had more rest windows, and took the balance sample
  (0.987 W/K) only as a list. Now the balance samples of both sides are
  joined (the same interval once), the ones the kept UA never saw are
  applied to it, and with the probe in the sheath the median of the balance
  samples is UA from the first sample on (it was the second): an interval
  of 12 hours or more says more than a two-hour rest window. It is applied
  at every sample, so an installed model follows its samples at once,
  without importing the history again.
- The model status stayed `learning` (`few_loss_windows`) with one rest
  window and one balance sample: one balance between cut-offs now counts as
  learned losses, like three rest windows (`samples_needed.loss_balance`).

## [0.16.0] - 2026-12-01

### Added

- Heat losses learned by energy balance between two consecutive thermostat
  cut-offs (a full tank at both ends), with the hot water meter and the
  outlet probe: losses = heater energy − metered draws (litres × (outlet −
  mains)) − change of the stored energy, and UA = losses / ∫(T_mean −
  T_ambient) dt, with the outlet readings corrected by its calibration
  (0.15.2). Only intervals of 12 hours or more where the meter and the
  outlet probe were valid all along (no gap, no maintenance window, no meter
  invalidated or found losing litres, no estimated draw, the outlet probe
  calibrated). Litres without an outlet reading (Home Assistant records the
  probe only when it changes) are counted at the model's outlet temperature;
  their uncertainty on UA, ±10 °C random per draw (root of the sum of
  squares) and ±3 °C systematic on their total, added in quadrature, must
  stay within 0.15 W/K, and they must be at most 20 % of the litres. On the
  real history, 29/11 16:13 to 1/12 11:37 (43 h, 169 L, 19 single litres
  without a reading): 0.92 ± 0.07 W/K. With the probe at the top each sample
  joins the rest windows; with the probe in the sheath, where rest windows
  are rare and biased by the stratification, the median of the samples is UA
  from the second one on. The samples, the intervals not used by reason and
  the interval in progress are in the diagnostics (`learned.loss_balance`);
  the model status counts the samples as loss evidence. The history import
  (version 10) learns them from the recorder, starting from the running
  calibration of the outlet probe (it belongs to the probe, not the tank),
  so the history is read corrected from its start; a calibration draw met
  again is not counted twice.
- `.env.example` with the variables of `tools/export_history.py` (`HA_URL`,
  `HA_TOKEN`); the export also covers the regulator maintenance, the hot
  water meter and the outlet probe.

## [0.15.2] - 2026-12-01

### Fixed

- The outlet probe read about 10 °C less than the water: on 1/12 the tank
  was full at about 64 °C after the cut-off and the outlet never read more
  than 52-55 °C in long draws. The draws came out too low in energy, the
  outlet stratification margin negative (-3.8 °C, not stratified) and the
  plan asked for 70.9 °C. The probe is now calibrated after each thermostat
  cut-off, with the first long draw (10 L or more, no heating between the
  cut-off and the draw, at most 10 L drawn before, within 12 h): the plateau
  of the outlet against the tank temperature then gives the share of its
  excess over the room the probe reads (0.79 on 29/11 and 1/12). From two
  samples every reading is corrected; until then the model works as without
  an outlet probe (draws at the model's temperature, the stratification from
  the sheath, the default k_use, shortages from the probe). k_use and outlet
  stratification samples learned from raw readings are forgotten, and the
  history import (version 9) learns them again.
- The meter check took the outlet warmed by conduction during a heating for
  water flowing without litres (30/11 04:56, "suspect"). An outlet episode
  now counts only if the outlet rose into it with the heater off, and not
  while the heater runs.

### Added

- The calibration (gain, samples, last rejection, raw reading) in the
  diagnostics (`learned.outlet_calibration`) and in the attributes of the
  estimated outlet temperature (`outlet_calibrated`, `outlet_gain`,
  `outlet_calibration_samples`, `outlet_raw_reading`).

## [0.15.1] - 2026-12-01

### Fixed

- `k_use` dropped to 0.50 with two samples of the outlet probe (1/12). Both
  came from small draws (30/11 10:10, 18 L; 1/12 06:18, 6 L) whose first
  litres were the pipe's standing water (20 and 35 °C): 15 s after the first
  litre the outlet was still below the shower temperature, so "litres until
  it fell below it" was 1-2 L against about 60 predicted (0.03, clamped to
  0.5). A sample now needs a draw of at least 20 % of the volume, an outlet
  at or above the shower temperature for 30 s while flowing before the fall,
  and two readings in a row below it; outlet samples are used from the third
  on (the default, 0.85 with the probe in the sheath, until then). Samples
  stored by older versions are forgotten and the history import (version 8)
  learns them again with the new criteria.

### Added

- The rest windows not used for the heat losses are counted by reason
  (`rising`, `low_excess`, `scatter`, `implausible`, `short`), with the last
  one (start, end, slope, excess), in `sensor.tankwise_model_status` and the
  diagnostics. On 29/11-1/12 the nights after the evening shower were
  `rising`: with the probe in the thermostat sheath the cold water around it
  warms from the hot layer for hours (34.5 -> 37.7 °C in 5 h with no
  heating), which is not heat loss and cannot measure it.

## [0.15.0] - 2026-11-30

### Changed

- **Stratification from the outlet probe**: with an outlet probe, the
  stratification is decided at the outlet. At the end of each draw of at
  least 10 % of the volume (not while heating) the outlet still at least
  2 °C above the modelled mean is a stratified sample; the median of 3 or
  more draws decides. Until then, with the probe in the thermostat's sheath
  (low, by the cold water inlet), a probe falling at least 1.25 times a
  mixed tank's is taken as stratified: the criterion of a probe at the top
  (falling at most 80 %) took such a tank as mixed. Without an outlet probe
  nothing changes. The estimated outlet temperature shows
  `stratification_basis` (`outlet`, `sheath_ratio`, `probe_ratio`) and
  `outlet_stratification_margin`; the model status counts the outlet
  samples. Invalidating the meter data also takes them back.

## [0.14.3] - 2026-11-30

### Fixed

- **History import with an outlet probe**: with an outlet temperature sensor
  configured every import failed (`Could not import the tank history:
  'outlet_temperature'`), so the cut-off samples and the heating peak of
  0.14.2 were never recomputed. The warning now logs the traceback.

### Added

- **History import sensor** (`sensor.tankwise_history_import`, diagnostic):
  the result of the last import (`done`, `failed`, `no_history`, ...) with
  its summary and error as attributes, or `waiting` (for the probe and the
  power) and `running` while one is in progress.
- Pressing **Import history again** (or `tankwise.reimport_history`) while an
  import is in progress now says so instead of doing nothing.

### Changed

- The history is imported again on upgrade (bootstrap version 7), so the
  cut-off samples at the cut and the heating peak of 0.14.2 are computed
  without pressing the button.

## [0.14.2] - 2026-11-30

### Added

- **Cut-off calibration**: when the plan ends a full charge from the grid and
  no thermostat cut-off was seen for *days between thermostat cut-off
  calibrations* (new advanced option, 7; 0 = never), the heating goes on
  until the thermostat cuts (2 hours at most), so the cut-off is learned
  again. The cut-off sensor shows `last_cutoff`, `calibration_due`,
  `calibrating`, `heating_peak` and `temperature_ceiling`.

### Changed

- **Thermostat cut-off from two samples**: two learned cut-offs within 1 °C
  are enough, their mean is used (the median from three, as before). With a
  new tank the configured 68 °C was kept with two coherent samples at 64 °C,
  and the plan predicted temperatures the thermostat does not allow.
- **Ceiling**: the model never goes beyond the highest cut-off observed, or
  the highest probe reading with the element still drawing power if higher,
  + 1 °C (it was + 2 °C above the configured one while fewer than three
  samples), and the cut-off used by the plan is never above that ceiling,
  so the plan never predicts more.
- **Cut-off sample at the cut**: the highest probe reading from the power
  drop to the confirmation (the lower of two consecutive readings), not the
  reading three minutes later, when the probe in the sheath has already
  fallen (63.9 °C instead of 64.6 °C). A history import recomputes the
  stored samples (matched by time) and replaces them. The cut-off is learned
  also in an interval where the hot water meter was not valid.

## [0.14.1] - 2026-11-29

### Added

- **`tankwise.invalidate_flow_data`** (`start`, `end`): marks the hot water
  meter data of an interval as not valid. Inside it the draws are estimated
  from the probe and nothing is learned; the draws, the days touched and the
  stratification, useful litres and heat loss samples of the interval are
  forgotten. The history import respects it. Learning samples now keep
  their time.
- **Failing meter detection**: a clear drop of the sheath probe, or the
  outlet hot and steady for minutes (not falling more than 0.5 °C, so a
  pipe cooling after a shower does not count), with far fewer litres counted than
  expected (twice within 24 h) raises a repair issue and the draws are
  estimated from the probe until the meter counts well again.

## [0.14.0] - 2026-11-27

### Added

- **New water heater**: `tankwise.reset_learning` with `part: tank`. Forgets
  everything that depends on the tank (heater power, heat losses, capacity
  and usable factors, cut-offs and discarded cut-offs, stratification, hot
  layer) and keeps the usage profile, the past draws, the solar model, the
  compensation cap, the prices and the appointments. Optional `volume`,
  `rated_power` and `cutoff_temperature` of the new tank replace the
  options. The stored energy is taken again from the probe and the model is
  `learning` (reason `tank_reset`) until a heating reaches the new cut-off.
  A history import learns the tank only from the replacement on (the usage
  profile from all of it).
- **Hot water outlet temperature** (optional input, with the hot water
  meter): a probe on the outlet pipe, every reading used. The energy of each
  litre is litres × (outlet − mains) at the reading of that moment, skipping
  the first 15 s of a draw (water standing in the pipe); `k_use` is learned
  from the litres drawn until the outlet falls below the shower temperature
  against the useful litres held when the draw started (separate samples,
  preferred to the old ones); a shortage is the outlet below the comfort
  temperature while the water flows; the published outlet temperature is the
  measured one during draws and corrects the hot layer. The history import
  replays its readings too.
- **Cold water temperature** (optional input): a sensor in the cistern (slow
  1 h mean) or on the inlet pipe (only the readings while hot water is drawn,
  and a slow 24 h mean until the first draw). It replaces the regional table;
  the mains water number, set by hand, still wins. Source `sensor`.

### Notes

- Without the new sensors everything works as in 0.13.0.
- The history import uses the current cold water temperature for the past
  days, not the readings of each day.

## [0.13.0] - 2026-11-27

### Added

- Maintenance window. New inputs options: *Maintenance entity* (script,
  input boolean, binary sensor or switch; a script is on while it runs, such
  as the one that updates every ESPHome device) and *Margin after
  maintenance* (10 minutes). While the entity is on and for the margin
  after, TankWise keeps its plan and safeties but learns nothing (heater
  power, losses, capacity and usable factors, stratification, cut-offs,
  demand profile), does not replan for deviations or draws (no rescue
  recharge), does not count shortages, external orders, deviations or
  safety cuts, and does not enter degraded mode or put the plan at risk
  because the probe or the regulator are missing unless the plan is really
  at risk. Draws that overlap a window are kept but flagged and not learned.
- Automatic detection, even without an entity: a device of the inputs that
  becomes unavailable and returns within 15 minutes, or that restarts (its
  uptime sensor on the same device goes back, in seconds or as a boot
  time), opens the same window. A longer outage is a real one.
- Binary sensor *Maintenance in progress* (`source`, `until`, `devices`) and
  a `maintenance` attribute on the heating plan.
- **Automatic compensation cap.** The compensation (export × injection price)
  and the energy term (import × purchase price) of the billing period are
  added up hour by hour from the grid meters, and projected to the end of
  the period with the hourly rate of the last 14 days. When the projected
  compensation exceeds the projected energy term, that excess would be
  exported for nothing: the plan takes that much surplus for free and values
  the rest at the injection price. Before, only the switch did it, by hand
  and for all the surplus. The switch still forces the cap.
- Sensors **Surplus compensation this period**, **Energy term this period**
  and **Compensation cap margin** (projected; negative: over the cap), with
  the projection, the margin so far and the surplus over the cap.
- Advanced parameter **Billing period start day** (1: the calendar month).
- Advanced parameter **Energy term factor for the compensation cap** (1.0):
  multiplies the computed energy term, for bills that cap the compensation
  at the energy term without tolls and charges. Calibrated with a bill:
  energy term of the bill ÷ the sensor's energy term without the factor over
  the same period.
- The past hours of the period come from the recorder statistics (hourly
  sums of the energy sensors, means of the price sensors) at every start.

### Notes

- The energy term uses the purchase price sensor as it is: the PVPC includes
  the access tolls and charges of the energy term, which cannot be separated
  (hence the factor).

## [0.12.4] - 2026-11-24

### Fixed

- With the probe in the thermostat's sheath the model could fall far below
  what the probe allows (24/11: 16.0 °C with the probe at 27.5 °C, 8 L
  available): draws are counted at the temperature of the hot layer, which
  overcounts them as that layer runs out. The probe now bounds the model at
  every sample: in a stably stratified tank the water above the probe is at
  least at its temperature and the water below it at least at the mains
  temperature, so the mean is at least `p · T_mains + (1 − p) · T_probe` and
  the hot layer at least the probe. `p` is the new advanced parameter
  *Volume below the probe* (30 %). Not the probe itself: the cold water fills
  the bottom below the sheath first (24/11: the probe stayed at 68 °C for
  the first 30 L of the evening while the mean fell to 60 °C).

### Notes

- The cut-off of 24/11 at 13:49 is in the list: 69.15 °C, learned at
  13:52:58 when it was confirmed. The sample is the filtered probe at the
  confirmation (3 minutes after the cut), not the raw reading at the cut
  (69.4 °C).

## [0.12.3] - 2026-11-24

### Fixed

- Cut-off samples were lost in a history import: the list with more samples
  won, and an import of the last 10 days lacks the older ones (24/11: the
  69.4 °C cut-off of 13:49 was missing after installing 0.12.2). Samples now
  keep their time; the import is merged by union, without duplicates (same
  time and value; by value for samples saved before this version), keeping
  the 20 most recent. Samples discarded with the service are remembered and
  not brought back by an import.

### Added

- **Probe position** parameter (*Options → Parameters*): top of the tank (the
  default, as before) or the thermostat's sheath, low in the tank next to the
  element. In the sheath the probe falls when the cold front reaches it, long
  before the hot water at the top runs out (24/11: 32 °C with some 55 L at
  40 °C still available). With the sheath:
  - a hot water shortage is not taken from the probe but from the model (no
    useful energy left): on 24/11 nine shortages in a week were false, and
    raised the demand forecast;
  - the useful litres factor (`k_use`) is not learned from the probe crossing
    the comfort temperature;
  - the estimated outlet temperature is the hot layer (the last full charge
    less the losses), not the model plus the stratification offset;
  - with a hot water meter, draws leave at the hot layer's temperature (the
    probe's 59, 51, 40 °C undercounted the evening showers) and the probe
    does not correct the metered balance between full charges;
  - a partial heating puts its energy into the whole tank: the hot layer
    only rises once the mean passes it (the element heats the cold water at
    the bottom, which cannot rise through hotter water), and the useful
    litres follow the energy;
  - the useful litres factor is the *Default useful litres factor* parameter
    (0.85, advanced) while none is learned (with the probe at the top it
    stays 1.0).
- Service `tankwise.reset_usable_factor`: forgets the learned useful litres
  factor and returns the samples removed and the factor in use.

### Notes

- Set *Probe position* to *Thermostat sheath* if the probe is in the
  thermostat's sheath. The useful litres factor learned so far came from the
  probe crossing the comfort temperature: reset it with
  `tankwise.reset_usable_factor`.

## [0.12.2] - 2026-11-24

### Fixed

- A real thermostat cut-off was discarded. On 24/11 at 13:49:27 (probe
  69.4 °C) the diverter was modulating in Auto (77 → 73.8 → 72.7 %); with no
  consumption it raised its output to 100 % at 13:49:32 and went to 0 % at
  13:50:02 (the surplus taken elsewhere). Three rules discarded it: the small
  swings before the drop counted as the regulator stopping, the 0 % after the
  drop counted as a disturbance, and as the regulator's own late stop.
  - The mode, the output and the manual mode are checked only up to the drop.
    After it, only the regulator becoming unavailable or restarting (up to
    3 minutes) discards it: a mode or output change after the drop is a
    consequence of the cut-off.
  - Before the drop, only an output stopping (down to 10 % or by 30 points)
    or the manual mode switched off counts as the regulator stopping it, not
    a regulator modulating by a few points.
  - An output at rest reported within a minute of the drop is still the
    regulator's own stop arriving late (a cloud: on 24/11 at 13:41 the power
    fell to 0 and the 0 % arrived 2 s later), unless the regulator first asked
    for more power (output at 95 %, 10 points above its value at the drop, or
    the manual mode switched on), as it does when the thermostat cuts off. At
    full output or in manual mode at the drop it cannot rise: held there for
    5 s after the drop counts as asking for more.
- The cut-off sample is the probe's temperature and a confirmed cut-off sets
  the model full at it, also in a stratified tank (now covered by a test).

### Notes

- The history is imported again after upgrading (models version 6), so the
  cut-offs of the last 10 days are taken again with the new rule: the one of
  24/11 counts without waiting for the next one.

## [0.12.1] - 2026-11-23

### Fixed

- With the stratification learned, the available litres, the temperature an
  appointment needs and the plan treated the tank as mixed: only the heat
  above the comfort temperature of the mixed equivalent was useful. On 23/11
  at 20:45 (about 3.6 kWh above the mains water, 44.3 °C mixed, 56.9 °C at
  the probe) TankWise showed 21 L available, asked 70.3 °C for the evening
  appointment and planned a grid heating at 21:00. Once the stratification
  is learned (at least 3 samples, the probe falling at most 80 % of a mixed
  tank) the useful energy is `k_use` times the energy above the mains water:
  about 104 L available, 45.8 °C for the evening appointment, and no grid
  heating before midnight. The appointments, the boost by litres, the plan
  and its risk use the same useful floor. Without learned stratification
  nothing changes.

### Added

- `sensor.tankwise_outlet_temperature` (estimated outlet temperature): the
  hot layer at the outlet, consistent with the probe, next to the modelled
  (mixed) temperature. `stratified` and `useful_floor_temperature` attributes
  in the available litres sensor.

## [0.12.0] - 2026-11-23

### Added

- Optional hot water meter at the outlet of the tank (**Options → Inputs**):
  cumulative volume in L or m³ (`total_increasing`, `total` or no state
  class, as pulse counters publish it) and, optionally, its flow rate. With
  it the draws are measured instead of estimated from the probe:
  - a draw starts with the first litre and ends after 3 minutes without a
    new one (single pulses are grouped; it goes on while the flow is above
    zero);
  - its energy is `litres · 1.163 Wh/(L·K) · (T_out − T_mains)`, with the
    tank temperature when it started: in a stratified tank the water leaves
    hot nearly the whole draw, so the drop of the probe does not lower it.
    On 23/11 34 L left at about 67 °C: 2.1 kWh, where the probe gave 0.98;
  - the litres are counted while the probe is unavailable, so a shower
    during a gap of the probe is no longer lost;
  - the model learns the stratification from the metered energy and the
    probe drop (draws worth at least 4 °C in a mixed tank, without heating),
    by temperature, instead of assuming a mixed tank; the probe corrects the
    model only beyond 1 °C (resolution and error of a MAX6675 thermocouple);
  - measured draws are never scaled by the energy reconciliation, so the
    useful litres factor (`k_use`) is learned from exact energies.
- Litres in the demand profile: each day measured by the meter keeps the
  litres of each 15-minute slot, and the demand of today gains the litres of
  a usual day.
- Suggested litres of the appointments from the measured draws: with a meter
  the suggestion (still in litres at the shower temperature) uses only the
  metered days, each draw worth
  `litres_tank · (T_tank − T_mains) / (T_shower − T_mains)` with the tank
  temperature when it started (34 L at 67.5 °C are 69 L at 40 °C with the
  mains at 13.5 °C). The appointment requirement uses it too. New
  attributes `shower_liters_p50`, `shower_liters_p90`, `hot_liters_p50`,
  `hot_liters_p90` (litres that left the tank), `hot_days` and `source`
  (`meter` or `probe`). Without a meter nothing changes.
- Adding a hot water meter imports the history again, so the draws of the
  imported days are measured with its history.
- `liters` in `sensor.tankwise_last_draw`, in the draws of the diagnostics
  and the stratification samples in the model status and diagnostics.

### Fixed

- `sensor.tankwise_demand_today` ignored what was drawn today: it showed the
  P90 of a whole usual day from the profile. It is now what was drawn today
  plus the P90 of the rest of the day, with `observed` (kWh),
  `observed_liters` (with a meter) and the whole day of the profile
  (`profile_p50`, `profile_p90`) as attributes.
- The estimated draw across a gap was marked `while_heating` when the energy
  meter moved by a few mWh (on 23/11, 1 mWh from a 1.9 W blip of the Shelly
  at 18:40). A heating now needs at least 20 Wh.

### Notes

- Without a hot water meter the tank model behaves exactly as in 0.11.1
  (checked against a recorded day of 0.11.1).
- The history is imported again once after upgrading (models version 5).

## [0.11.1] - 2026-11-23

### Fixed

- A draw during a gap of the probe readings was followed but not recorded:
  on 23/11 the probe was unavailable for 78 minutes while the diverter was
  dismounted, and a shower (68 → 59 °C, about 1 kWh) never reached the demand
  profile. When the readings come back (gaps up to 12 hours), a drop beyond
  what the losses and the metered heat explain (1 °C plus 0.25 °C per hour of
  gap and 10 % of the heat, for the drift of the prediction) is recorded as an
  estimated draw spread over the gap: `estimated` in the draw, in
  `sensor.tankwise_last_draw` and in the diagnostics. Unknown heat can only
  hide part of a draw, so the energy is a lower bound.

### Notes

- Only a gap of the probe or the heater power makes the state uncertain
  (`data_gap`). The diverter being unavailable with the probe and the meter
  working is not one: the model keeps its calibration and detects the draws
  as usual (now covered by a test).

## [0.11.0] - 2026-11-23

### Fixed

- A power cut of the diverter was learned as a thermostat cut-off: the
  element stops drawing power, but the regulator entities keep their last
  state (100 %, manual off) for about two minutes before they are reported
  unavailable. On 23/11 a cut at 11:47:56 became a 60.9 °C sample. A power
  drop is no longer a cut-off when, from one minute before it to three
  minutes after it, the regulator was unavailable or restarted (lower uptime
  or a new restart reason), or when, from one minute before it to two minutes
  after it, it was in a mode that does not heat or asked for 0 %. A mode or
  setpoint change is reported at once, and later than that it is usually an
  automation reacting to a real cut-off. The history import applies the same
  rule.
- Once a cut-off is known, a new sample must be within 4 °C of it (it was
  12 °C below the configured cut-off). Until the first sample the old rule
  applies.

### Added

- Optional inputs for the regulator health: mode entity and the modes that
  heat (Auto and Manual by default), uptime sensor and restart reason sensor.
  The regulator output switch, if configured, also counts when unavailable.
- Services `tankwise.discard_last_cutoff_sample` and
  `tankwise.discard_cutoff_sample` (by `value` or `index`) to forget a wrong
  cut-off sample; the cut-off, the model status and the plan are computed
  again. Both return the sample removed and the samples left.

## [0.10.2] - 2026-11-22

### Fixed

- The demand forecast could give a slot a P90 below its P50 (e.g. 19:30:
  P50 1.22 kWh, P90 0), and a P90 evening below the P50 one: slots were
  increments of the quantile of the cumulative curve, which are not
  quantiles (wrong when the heavy days shower earlier). Each slot is now the
  weighted mean shape of the days scaled to the P50/P90 of the daily total,
  so the P90 is never below the P50 in any slot or window and peaks at the
  same time. Daily totals, appointment blocks and the demand left today
  (quantiles of window totals) do not change.

### Added

- `sensor.tankwise_model_status` attributes: `reason` (`never_calibrated`,
  `data_gap`, `few_loss_windows` or `calibrated`), `missing` (a heating to
  the cut-off, loss windows), `uncertain_since`, the last calibration and the
  samples of each learned parameter (cut-off, heater power, heat losses,
  capacity and usable factors, profile days) with the samples needed.

## [0.10.1] - 2026-11-20

### Fixed

- The history import after an upgrade did not start: while Home Assistant
  was starting it failed (`async_at_started` called on the wrong object).
  It also gave up after 30 minutes waiting for the probe and the power; it
  now keeps waiting until they report values.
- Shortage uplifts compounded: several shortages around the same hour
  multiplied the forecast by 1.2 each (×1.5 and more for a usual evening),
  so an appointment block could ask for 83 °C. The uplift is now at most
  ×1.2 per slot, and `required_temperature` / `suggested_liters` of an
  appointment use it too, so they agree with the plan.
- A stray small draw (e.g. a 5 L tap at 23:30 at P90) plus the reserve made
  the plan heat at an expensive hour with the tank below comfort. The demand
  of a slot and the reserve are now required only when the demand expected
  until a cheaper slot (or one with surplus) reaches the reserve.
- The plan bought energy at the end of the horizon to leave it in the tank:
  the energy left at the end was valued above the prices of the last day.
  It is now valued at most at the cheapest price of the last 24 hours.
- The day after tomorrow had no sun at all (forecasts cover two days), so the
  plan heated from the grid at the end of the horizon on sunny days. Days
  beyond the forecast now repeat its last day until the real one arrives.

### Added

- `risks` attribute of the plan sensor (also in `tankwise.get_plan` and the
  diagnostics): each run of slots where the plan cannot keep the comfort
  limits, with its start and end, kind (`appointment` or `demand`), the
  appointment and the litres missing. A plan at risk with all its blocks
  fine is explained by a `demand` risk.

## [0.10.0] - 2026-11-20

Seventh phase: migration from automations and full documentation.

### Added

- Repair issue "Other automations control the water heater": in the modes
  that act, lists the enabled automations that switch the regulator manual
  mode, its output or the water heater switch, which would fight the
  controller. Checked every five minutes.
- Migration guide (`docs/migration.md`) and architecture description
  (`docs/architecture.md`), linked from the README.

### Changed

- The option of the daily solar forecast sensor, unused since 0.9, is
  removed from existing entries (config entry version 2.3).
- `automation` added to the integration's after dependencies.

## [0.9.0] - 2026-11-20

Sixth phase: solar forecast, selling the surplus, coordination with other
loads and the anti-legionella cycle.

### Added

- Solar production forecast from one or more config entries of
  Forecast.Solar, Solcast or Open-Meteo Solar Forecast (their hourly Energy
  dashboard forecast), summed. The plan counts on the expected surplus: the
  forecast minus the house consumption of each hour, learned from the grid
  export and the energy the water heater took from the surplus (which also
  corrects the bias of the forecast).
- Selling the surplus: with the new regulator output switch input (FreeDS
  "PWM enabled"), the output is switched off when the plan lets the surplus
  go to the grid (the injection pays at least 0.03 €/kWh more than heating
  later), and on again afterwards and before any heating.
- Requested surplus power sensor with a `high`/`low` priority and the
  `tankwise_power_request` event, for surplus managers such as SolarSplit.
- Anti-legionella cycle (switch, on by default): 60 °C or more for an hour at
  least once a week. Cycles are measured by the probe; when the deadline is
  two days away the plan adds a 61.5 °C target after the cheapest hour to
  heat (surplus first). Last anti-legionella cycle sensor with the deadline
  and the planned time.
- Diagnostics: learned house consumption per hour, forecast, power request
  and anti-legionella state.
- Simulation bench with a surplus forecast (naive and perfect) to measure
  what the forecast is worth.

### Fixed

- Real cost: heating with the regulator in automatic mode counts as surplus
  even when the export is close to zero (the diverter keeps it there while
  it heats); before, it was counted as grid energy at the purchase price.
- Heat losses inflated by slow draws (a live model reached 1.86 W/K against
  0.94 W/K): a rest window ended by a draw drops its last hour (the slow
  draw detector looks an hour back, so the beginning of the draw was taken
  as losses), and once UA is learned a window implying less than half or
  more than 1.8 times the current value is rejected.
- History import merge: an estimate of the running model that is not
  coherent with the history (UA more than 30 % apart, heater power more
  than 10 %) gives way to the history, whatever its evidence. Lists of
  measurements (cut-offs, capacity and usable factors) still keep the source
  with more of them. The history is imported again on upgrade (bootstrap
  version 4), also from 0.6.
- The two-hour limit of grid heating runs now counts the heating already
  done before each replan (found by the simulation bench: a run of 151
  minutes with the solar forecast; the controller safety would have cut it
  at two hours).

### Changed

- The daily solar forecast sensor input is replaced by the forecast entries
  (a daily total cannot place the surplus in the day). Choose the entries in
  the options after upgrading.
- The plan lets the surplus go to the grid only when it pays at least
  0.03 €/kWh more than heating later.

## [0.8.0] - 2026-11-20

Fifth phase: boost (hot water now) and a blueprint for push buttons.

### Added

- Boost: the regulator goes to manual mode at once, whatever the plan and
  the price, in every mode except off (also shadow and holiday). It ends at
  the boost target (number, 60 °C), the thermostat cut-off, the optional
  maximum duration (number, 90 minutes, 0 for no limit), a safety, or when
  cancelled; the safeties are never skipped. If the water is already above
  the target nothing happens (logbook entry). A boost in progress survives a
  restart, and the plan is computed again when it ends.
- Boost button (pressed again while running, cancels), cancel boost button,
  boost active binary sensor (start, target, expected and maximum end,
  energy, cost), `tankwise.boost` (optional `temperature` or `liters`, and
  `duration`) and `tankwise.cancel_boost` services, and the
  `tankwise_boost_started` / `tankwise_boost_finished` events (reason
  `target`, `thermostat`, `duration`, `safety` or `cancelled`).
- Option "Count a boost as a hot water shortage" (off by default): raises
  the forecast around the time of each boost.
- Blueprint `blueprints/automation/tankwise/boost_from_button.yaml`: start,
  cancel or toggle a boost from any trigger (ZHA, Zigbee2MQTT, Z-Wave or
  Shelly buttons, remotes, events), with an optional temperature and
  duration.

### Upgrading

- From 0.6.0 directly: the history is imported again (bootstrap version 3)
  and merged with what is stored, as when upgrading through 0.7.0.

## [0.7.0] - 2026-11-20

Fourth phase: TankWise controls the regulator in the auto, eco, comfort and
holiday modes. Shadow stays the default mode.

### Added

- Controller: the regulator goes to manual mode during the planned minutes
  of each slot (a whole slot or its first half) and back to automatic
  afterwards. Orders are sent when the desired state changes and repeated if
  they do not take effect; external orders are respected until the next
  change. Every order is logged in the logbook with its reason.
- Safeties, whoever switched the manual mode on: safety maximum temperature
  for one minute (number entity, 72 °C), thermostat cut-off (no power for
  three minutes), more than two hours in manual mode (15-minute pause), probe
  unavailable or not updated for ten minutes. After a cut-off or the safety
  maximum there is no grid heating until the tank cools 3 °C.
- Regulator lost: if it stays unavailable beyond a margin (advanced option,
  2 minutes) while TankWise has it in manual mode, or while the element heats
  outside the plan, the heater switch is opened as a last resort. When the
  regulator returns it is set to automatic and the heater switch is closed
  again (also after a restart). Repair issue after three cuts in a week.
- Heater switch off (not by TankWise): no action and a repair issue.
- Degraded mode (binary sensor) when there is no plan or no probe. Without a
  plan, before each active appointment the tank is heated to the temperature
  the appointment needs (limited to the learned cut-off), starting as early
  as the learned power requires; only without active appointments, fixed
  windows (50 °C 04:00-06:15, thermostat cut-off 15:00-16:00). Not entered
  in the first five minutes after a start, while prices load.
- Plan at risk also when the regulator is unavailable and an appointment
  depends on a planned heating, or the probe is unavailable before an
  appointment (`reasons` attribute), and the `tankwise_plan_at_risk` event
  when it turns at risk for a new reason (announced once, also across
  restarts).
- `tankwise.get_plan` service: the whole plan, slot by slot.
- `tankwise.reimport_history` service and "Import history again" button
  (diagnostic): import the recorder history again, merged with what was
  learned.

### Fixed

- Upgrading to 0.6.0 could erase everything learned. The history import
  (run again after an upgrade) replaced the running model with the imported
  one, and right after Home Assistant starts the input sensors may not exist
  yet: their units were unknown, every sample was read as missing and an
  import of thousands of empty samples was marked as done. Now:
  - the import is merged with what was learned: each parameter (heat
    losses, heater power, capacity and usable factors, thermostat cut-offs)
    keeps the source with more evidence, and draws and observed days are
    joined;
  - it waits until the entry is complete (no missing required inputs) and
    the probe and the power report values (up to 30 minutes after a start);
  - an import that learns nothing is not adopted (`empty` status) and runs
    again at the next start;
  - stored sections that cannot be read are kept aside instead of being
    overwritten.
- The history is imported again automatically when upgrading to this
  version, merged with what is stored.

### Changed

- The heating plan sensor publishes a compact summary (grid heatings and
  appointment blocks); the slot by slot plan moved to the diagnostics and
  the `tankwise.get_plan` service. Its attributes exceeded the 16 KiB the
  recorder stores, and the attributes meant to be excluded from the recorder
  (forecast and plan slots) were not, because they were set per entity
  instead of per class.
- The plan never aims above the safety maximum temperature.
- Logbook messages live in one module shared by the planner and the
  controller.

### Development

- Tests: the SQLAlchemy engine logger is set to WARNING (the test plugin
  sets it to INFO and printed every recorder query); regression test for the
  PWM swinging 0-100 % near the thermostat cut-off (a single cut-off).

## [0.6.0] - 2026-11-20

Third phase: TankWise computes and publishes the heating plan (shadow mode).
It still does not act on any device.

### Added

- Prices per 15-minute slot from the purchase price sensor (hourly prices of
  today and tomorrow as attributes; today's prices repeated until tomorrow's
  are published) and the value of the solar surplus: injection price, a fixed
  value (number entity) without injection sensor, or zero when the
  compensation cap of the month is reached (switch entity).
- Heating plan by dynamic programming over 36 hours: grid energy per slot and
  whether to take the solar surplus or let it go to the grid. Appointments
  are hard constraints on useful litres at the start of each block (larger of
  the minimum and the P90 of the whole block); outside blocks each slot with
  demand must be covered plus a reserve (number entity, 10 litres). Grid
  heating runs last two hours at most. The energy left at the end is valued
  at the median night price.
- Rescue recharge (option, on by default; off is strict mode): a block that
  needs more than a full tank is reached full, and inside the block only the
  energy missing to cover the P90 left in it is heated, never after the
  block. Rescues are logged in the logbook, marked in the plan and counted
  per month in kWh and €. The plan at risk turns on only when not even the
  rescue covers an appointment.
- Mode select: auto, eco (P50), comfort (P90 + 20 %), holiday (no grid),
  shadow (default) and off. Until the controller exists every mode only
  publishes the plan.
- Sensors: heating plan (cost of the horizon, slots as an attribute), next
  heating, predicted temperature per appointment, real and planned cost today
  and this month, estimated savings this month, rescue energy and cost this
  month. Binary sensor: planned grid heating now.
- Replan button and `tankwise.replan` service; replanning at every slot and
  when prices, draws, mode, occupancy, appointments or settings change, or
  when the tank drifts more than 3 °C from the plan.
- In shadow mode, external orders on the regulator manual mode that
  contradict the plan are logged and counted.
- Simulation bench on exported history (walk-forward, opt-in with
  `TANKWISE_BENCH=1`). On the reference installation (13-20 November) the
  plan costs 0.45 €/day against 0.78 €/day really spent, with no hot water
  shortage against 9 real ones.

### Objective (not reached yet)

- Average cost of at most 0.30 €/day on the reference installation. The plan
  reaches 0.45 €/day in the simulation bench; the next step is the solar
  forecast (phase 6), so the plan can count on tomorrow's surplus instead of
  heating from the grid at night.

## [0.5.0] - 2026-11-20

### Changed

- "Hot water available" now shows the useful litres: water at the shower
  temperature that can be drawn before the outlet falls below the comfort
  temperature, `k_use · V · (T − T_comfort) / (T_shower − T_mains)`. The
  previous value assumed a perfectly stratified tank and overestimated the
  water 3 to 7 times (190 litres at 63.7 °C on the reference installation,
  where the water ran lukewarm after about 100 litres); it is kept as the
  `theoretical_liters` attribute.

### Added

- Usable factor `k_use`, learned from real shortages (litres drawn since the
  last heating until the water fell below the comfort temperature, over the
  useful litres predicted then); 1.0 at first, between 0.5 and 1.5.
- Per appointment, `sensor.tankwise_<appointment>_required_temperature`: the
  tank temperature needed when the block starts to cover the larger of the
  minimum litres and the P90 of the litres used during the block.
- `binary_sensor.tankwise_plan_at_risk`: on when an active appointment needs
  more than the learned thermostat cut-off, i.e. even a full tank does not
  cover its block (appointments are suspended with nobody home).

## [0.4.1] - 2026-11-20

### Fixed

- Installations upgraded from 0.3 kept the history imported by 0.3, so the
  usage profile started empty and the old draws were not reconciled. The
  history is now imported again when the last import was made with older
  models.

## [0.4.0] - 2026-11-20

Second phase: TankWise learns the household's hot water usage and forecasts
the demand. It still does not act on any device.

### Added

- Usage profile: each complete day (at least 20 hours observed, home
  occupied) is kept as the energy drawn in 96 slots of 15 minutes. Days are
  grouped as workdays and weekends/holidays (or per weekday, or all alike);
  the last 16 days of each type are used, recent ones weighing more.
- Forecast of the next 36 hours with P50 and P90 per slot, computed on the
  cumulative curve of each day so that a strong day is not inflated by
  showers that move from one slot to another.
- A draw that left the water below the comfort temperature raises the
  forecast of its time of day by 20 % for two weeks.
- Energy reconciliation: with the probe at the top of the tank, a draw is
  seen late and too small while the cold water stays at the bottom (morning
  showers) and too large when the cold front reaches the probe (evening
  showers). After each heating the probe sees the mixed tank, so the energy
  balance between two settled heatings gives the energy really drawn, and
  the draws detected in between are scaled to match (×0.5 to ×5). On the
  reference installation the morning showers went from 0.4-1.1 kWh to their
  real 0.6-1.0 kWh and the evening ones were lowered by 10-30 %.
- Slow draws: a drop of more than 1 °C beyond the standing losses over an
  hour at rest, confirmed by the robust slope of the hour, is recorded as a
  draw (e.g. a shower with a hot, full tank where the cold water barely
  reaches the probe). This also keeps such drops out of the loss learning:
  the learned coefficient went from 1.39 to 0.94 W/K on real data.
- Days of the usage profile are closed at 09:00 the next day, once the night
  heating has reconciled the evening draws.
- Optional Workday sensor: holidays are learned apart from workdays, and the
  coming days are checked with the Workday integration.
- Hot water appointments (up to six): start time, block duration (1 hour by
  default), days, minimum litres at the shower temperature and active or
  not. The minimum litres must be available when the block starts and cover
  the whole block without reheating. Each appointment has time, litres and
  active entities synchronised with the options, and a suggested litres
  sensor (P90 of the water used during the block in the last four weeks).
- Sensors: hot water demand today and hot water demand forecast (36 hours,
  slots as an attribute that is not recorded).
- `tankwise.reset_learning` service (heat losses, usage profile or
  everything).
- The history import also rebuilds the usage profile.

### Changed

- The options are a menu: installation parameters, inputs and hot water
  appointments. Heating power, ambient temperature, thermostat cut-off and
  the usage profile settings are folded under "Advanced options".
- The heat loss coefficient, learned heating power, thermostat cut-off
  temperature and effective capacity factor sensors are disabled by default
  for new installations.
- Entity IDs no longer depend on the device name or area: they are always
  `<platform>.tankwise_<key>` (e.g. `sensor.tankwise_stored_energy`).
  Entities created by 0.3.0 with the area in their ID (e.g.
  `sensor.home_tankwise_stored_energy`) are renamed in the entity
  registry and keep their history. Entity IDs changed by hand are kept.
- The 0.2 entities `sensor.tankwise_useful_energy`, `sensor.tankwise_charge`
  and `sensor.tankwise_model_status` are kept: they are the same entities as
  before (same unique IDs and history), not duplicates. Since 0.3.0 useful
  energy and charge are measured above the minimum comfort temperature
  (38 °C) instead of the 0.2 "minimum useful temperature" (32 °C).

### Fixed

- Heating stopped by an automation (e.g. a boost to 45 °C that switches the
  diverter manual mode off) was learned as a thermostat cut-off, which left
  the learned cut-off temperature around 46 °C:
  - the manual mode switched off, or the PWM output falling to rest, up to
    60 seconds after the power falls now means the regulator stopped the
    heating (its state reaches Home Assistant a few seconds after the power);
  - when the regulator is configured but unavailable, a stop of the heating
    is no longer decided with the temperature backup criterion;
  - a cut-off more than 12 °C below the configured cut-off temperature is
    not accepted, and such cut-offs learned before are forgotten;
  - entries that still had the 0.2 defaults (47 °C cut-off and 1450 W) get
    the current ones (68 °C and 1500 W).
- The effective capacity factor is limited to 1.0 (it reached 1.057).
- A draw counts as a hot water shortage only if the probe fell at least
  1.5 °C below the comfort temperature (water kept being drawn below it), not
  when the end of a shower just touches it. On real data this kept the 8
  real shortages of a week and dropped the 2 that only touched 38 °C.

## [0.3.0] - 2026-11-20

First phase of the full control of the water heater: TankWise learns the
tank and the draws with the inputs it will use to control it. It still does
not act on any device.

### Added

- New required inputs: water heater power switch, regulator manual mode
  switch (e.g. FreeDS manual mode) and electricity purchase price.
- New optional inputs: regulator master entity, home occupied, grid
  injection price, grid import and export energy, current export power and
  ambient temperature around the tank.
- History import: on the first start the last 10 days of the recorder are
  replayed through the tank model, so losses, cut-offs and draws are known
  from day one.
- Sensors: stored energy, hot water available (litres at the shower
  temperature), modelled temperature, last draw (with energy, minimum
  temperature and shortage), hot water shortages in the last 7 days, and the
  diagnostic sensors heat loss coefficient (UA), learned heating power,
  thermostat cut-off temperature, effective capacity factor and mains water
  temperature.
- Number entities: shower temperature (40 °C), minimum comfort temperature
  (38 °C) and mains water temperature (0 = automatic).
- Repair issue when required inputs are missing (e.g. after upgrading).
- `tools/export_history.py` to export the history of the inputs through the
  Home Assistant REST API for the simulation bench.

### Changed

- Standing losses are modelled as `UA · (T − T_ambient)` and UA is learned by
  recursive least squares over rest windows of at least two hours.
- The effective capacity factor (share of the heating energy seen by the
  upper probe) is learned from heatings without draws.
- Draws are detected from the residual between the observed and the predicted
  probe change; each draw records its minimum temperature and whether it left
  the water below the minimum comfort temperature.
- The thermostat cut-off is detected with the manual mode switch as well as
  the regulator output, and the last 20 cut-offs are kept.
- The water heater energy sensor is now optional: without it the power is
  integrated.
- The mains water temperature of the region is interpolated day by day.
- Defaults follow the reference installation: 1500 W and 68 °C cut-off.
- Useful energy and charge are measured above the minimum comfort
  temperature.

### Removed

- The "showers available" sensor and the energy per shower, minimum useful
  temperature and comfort level options (replaced by the litres available and
  the comfort settings). Existing entries are migrated automatically.
- The bottom temperature probe input.

## [0.2.3] - 2026-11-17

### Added

- The TankWise device now shows its manufacturer, model, software version
  (taken from the integration manifest) and a link to the repository.
- The "Showers available" sensor has the attribute `energy_per_shower_kwh`,
  the energy per shower used to compute it.

## [0.2.2] - 2026-11-16

### Fixed

- A thermostat cut-off was missed when the regulator was switched off shortly
  afterwards (e.g. an automation turning off the diverter manual mode three
  minutes after the power drops): with 60-second samples only about two
  minutes of regulator demand were seen. The regulator value is now captured
  at the instant the power falls, from the state changes of the power and
  regulator sensors, and a full tank is confirmed if the power stays below
  the threshold for 3 minutes, even if the regulator goes to 0 afterwards.
  A power drop caused by the regulator being lowered first is still not a
  full tank.

## [0.2.1] - 2026-11-15

### Fixed

- Entity IDs are now generated from fixed English object IDs
  (`useful_energy`, `charge`, `showers_available`, `model_status`) whatever
  the Home Assistant language, so they no longer depend on the language
  (e.g. `sensor.<name>_useful_energy` instead of a Spanish entity ID).
  Visible names stay translated. Existing entities keep their current entity
  IDs.

## [0.2.0] - 2026-11-15

First public release (0.1.0 was an internal milestone and was not published).
TankWise models the tank and publishes its state of charge; usage learning
and the heating plan will follow.

### Added

- Config flow to select the tank temperature, heating element power and
  heating element energy sensors, with unit and state class validation.
- Reconfigure step to change the required sensors without removing the
  integration.
- Optional inputs: solar forecast, solar surplus, electricity price, presence
  switch, bottom temperature probe and regulator output (%).
- Options flow with the tank parameters: volume, rated power, mains water
  region and optional temperature override, minimum useful temperature
  (measured at the probe, 32 °C by default), cut-off power threshold,
  thermostat cut-off temperature, energy per shower and comfort level.
- Monthly mains water temperature tables for the Balearic Islands (default),
  generic mainland Spain and the Canary Islands.
- Tank thermal model (pure Python): filtered probe, energy balance with the
  heating element energy meter, draw detection (also while heating),
  recalibration to full on thermostat cut-off (regulator output as main
  criterion, cut-off temperature as backup), learned cut-off temperature and
  slowly learned standing losses.
- Sensors: useful energy, charge, showers available and model status.
- Model state persisted across restarts; outages longer than 30 minutes mark
  it as uncertain until the next full tank.
- Safe mode: if a required sensor is missing the model freezes and the
  sensors become unavailable.
- Diagnostics with the loss coefficient, the learned cut-off temperature and
  the recent draws.
- English and Spanish translations.
- Brand icons for Home Assistant 2026.3 and later.

### Notes

- Requires Home Assistant 2026.3 or later.
- The solar forecast selection is stored but not used yet. Reading the hourly
  forecast curve (Forecast.Solar through the Energy dashboard solar forecast
  platform, Solcast through the sensor attributes) will arrive with the
  planner.
- The output contract entities (energy needed, deadline, grid allowed,
  requested power and urgency) arrive in a later release.

[Unreleased]: https://github.com/horizonteroot/ha-tankwise/compare/v0.18.0...HEAD
[0.18.0]: https://github.com/horizonteroot/ha-tankwise/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/horizonteroot/ha-tankwise/compare/v0.16.5...v0.17.0
[0.16.5]: https://github.com/horizonteroot/ha-tankwise/compare/v0.16.4...v0.16.5
[0.16.4]: https://github.com/horizonteroot/ha-tankwise/compare/v0.16.3...v0.16.4
[0.16.3]: https://github.com/horizonteroot/ha-tankwise/releases/tag/v0.16.3
