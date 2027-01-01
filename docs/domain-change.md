# Moving to TankWise 0.34.0: the domain changes

TankWise 0.34.0 changes its internal identifier (its *domain*) from `tankwise`
to `tankwise_heater`, because another integration of the Home Assistant
Marketplace already uses `tankwise`. The name is still TankWise.

Home Assistant cannot update an integration to a version with another
domain, and it does not let you uninstall an integration that is still
configured. So 0.34.0 is not installed as a normal update: the old TankWise
is deleted and uninstalled, and 0.34.0 is installed and added again. Done in
the order below, nothing is lost.

> **Update to 0.33.5 before you delete anything.** From 0.33.5 on, deleting
> TankWise keeps a copy of its settings, its appointments and everything it
> has learned, and 0.34.0 recovers it. Deleting TankWise from **0.33.4 or
> earlier loses the settings and everything learned**, for good.

## What is kept

- **The entity IDs** (`sensor.tankwise_stored_energy` and the rest, also the
  ones you renamed), and with them their history, their long-term
  statistics and the dashboards, automations and scripts that use them.
- **What you changed in the entities and the device**: names, icons, areas,
  labels, aliases, display precision and units, and which entities are
  disabled or hidden.
- **Everything learned**: the tank model (heat losses, heater power,
  thermostat cut-off, stratification), the usage profile, the calibrations
  and the cost accounting.
- **The settings and the appointments**: the inputs, the options, the mode
  (also Shadow and Off) and the values of the number, switch and time
  entities.
- **The card**: its type is still `custom:tankwise-card`, and a card that was
  set to one water heater still finds it. TankWise registers the card again
  by itself, at a new address (`/tankwise_heater/tankwise-card.js`).
- **Actions that name the water heater**: an action of your automations that
  carries the `config_entry_id` of the old TankWise still reaches the
  recovered one, once the action itself has its new name.

## What you have to change by hand

- The **actions** of your own automations and scripts, and the **events**
  your automations listen to: see [the new names](#new-names).
- The **push button blueprint**: import it again from the same address, so
  that it calls the new actions. Automations made from it keep their
  settings.
- Automations that use the TankWise **device** (a device trigger, condition
  or action) instead of its entities: the device is created again and has
  another identifier, so select it again.
- The **display** ([esphome-tankwise-dial](https://github.com/horizonteroot/esphome-tankwise-dial)):
  versions earlier than 0.3.1 call the old actions, so they can neither give
  orders nor read the plan. Update it to 0.3.1 or later.
- **SolarSplit**: 0.16.5 or later knows TankWise by both domains. Earlier
  versions do not coordinate with TankWise 0.34.0.

## Steps

1. **Make a backup of Home Assistant** (**Settings → System → Backups**).
2. **Update.** If you use SolarSplit, update it to 0.16.5 or later. Update
   TankWise to 0.33.5. Restart Home Assistant.
3. **Wait until the water heater is not heating and no boost is running.**
   When TankWise is deleted it sends no more orders: a regulator that
   TankWise had put in manual mode stays in manual mode, heating, until
   0.34.0 is added or you switch it back yourself. If you cannot wait, set
   the TankWise mode to **Shadow** first: TankWise then gives the regulator
   back in automatic. **The mode is recovered as it was**: if you set Shadow
   here, TankWise 0.34.0 starts in Shadow and controls nothing until you
   choose your usual mode again at the end (step 8).
4. **Delete TankWise** in **Settings → Devices & services → TankWise → ⋮ →
   Delete**. With several water heaters, delete them all. This is when the
   copy is written, to the file `.storage/tankwise.transfer` of the Home
   Assistant configuration.
5. **Uninstall TankWise** in **Settings → Marketplace**.
6. **Install TankWise 0.34.0** from the Marketplace and restart Home
   Assistant.
7. **Add TankWise** in **Settings → Devices & services → Add integration →
   TankWise** and choose **Recover the data of the copy**
   ([what you see](#what-you-see-when-recovering)). With several water
   heaters, add TankWise once for each.
8. **Check the mode.** The **Mode** entity (`select.tankwise_mode`) has the
   mode TankWise had when it was deleted. If that is Shadow because of step
   3, choose your usual mode now.
9. **Update what uses the old names**: change the actions and the events in
   your own automations and scripts ([the new names](#new-names)), import
   the push button blueprint again, update the display, and reload the
   browser (or the app) so the dashboard loads the card again.

Between steps 4 and 7 there is no TankWise: nothing plans the heating and
no safety of TankWise is watching. Do the steps in one go.

## What you see when recovering

Adding TankWise 0.34.0 with a copy on disk does not open the usual form
first:

1. **Data of a previous TankWise.** It lists the copies, each with the name
   of its water heater and the date it was taken, and offers two options:
   - **Recover the data of the copy.**
   - **Start from scratch.** The usual form opens, as in a new installation.
     The copy is not deleted: it is offered again the next time you add
     TankWise.
2. **Which water heater**, only with several copies: choose the one to
   recover now, and add TankWise again for the others.
3. **Entities of the copy**, only if one of the main entities of the copy
   (tank temperature, power, power switch, manual mode, price) no longer
   exists or cannot be used: the form comes with the values of the copy, and
   you choose the missing ones again. Everything else is recovered as it was.
4. **Recover *name*.** The last step says what is recovered and **the mode
   TankWise will start in**, which is the one it had:
   - In Auto, Eco, Comfort or Holiday, TankWise controls the water heater
     from the moment you submit. A regulator that TankWise had left in manual
     mode is kept that way only if the plan asks for heat now; otherwise it
     is given back in automatic.
   - In Shadow or Off, TankWise does not control the water heater. A
     regulator that TankWise had left in manual mode is given back in
     automatic, and the step reminds you to choose your usual mode again.

After you submit, TankWise loads with the learned data and the entities of
the copy. The copy is deleted from the file only when that first load has
gone well. If it fails (or Home Assistant restarts before it), the copy stays
and the recovery is repeated at the next load; it never creates duplicate
entities.

Other things you may see:

- **"The TankWise of versions up to 0.33.5 is still configured…"** The setup
  stops while the old TankWise is configured, because two TankWise cannot
  control the same water heater. Go back to step 4. An entry of the other
  integration whose domain is `tankwise` does not stop anything.
- **An entity with another entity ID.** If something else took one of the
  entity IDs in the meantime, TankWise leaves it to its owner, gives its own
  entity a new ID and writes a warning to the log with both. Rename one of
  the two if you want the old ID back.
- **No recovery step.** There is no copy, or the file is damaged or from a
  version this one does not know: TankWise is set up from scratch.

## New names

The actions take the new domain, and so do the events. Nothing else about
them changes: same fields, same data.

| Action in 0.33.x | Action in 0.34.0 |
| --- | --- |
| `tankwise.boost` | `tankwise_heater.boost` |
| `tankwise.cancel_boost` | `tankwise_heater.cancel_boost` |
| `tankwise.replan` | `tankwise_heater.replan` |
| `tankwise.get_plan` | `tankwise_heater.get_plan` |
| `tankwise.mark_atypical_day` | `tankwise_heater.mark_atypical_day` |
| `tankwise.unmark_atypical_day` | `tankwise_heater.unmark_atypical_day` |
| `tankwise.reimport_history` | `tankwise_heater.reimport_history` |
| `tankwise.reset_learning` | `tankwise_heater.reset_learning` |
| `tankwise.discard_last_cutoff_sample` | `tankwise_heater.discard_last_cutoff_sample` |
| `tankwise.discard_cutoff_sample` | `tankwise_heater.discard_cutoff_sample` |
| `tankwise.reset_cutoff_calibration` | `tankwise_heater.reset_cutoff_calibration` |
| `tankwise.reset_usable_factor` | `tankwise_heater.reset_usable_factor` |
| `tankwise.reset_outlet_calibration` | `tankwise_heater.reset_outlet_calibration` |
| `tankwise.invalidate_flow_data` | `tankwise_heater.invalidate_flow_data` |

| Event in 0.33.x | Event in 0.34.0 |
| --- | --- |
| `tankwise_plan_at_risk` | `tankwise_heater_plan_at_risk` |
| `tankwise_power_request` | `tankwise_heater_power_request` |
| `tankwise_boost_started` | `tankwise_heater_boost_started` |
| `tankwise_boost_finished` | `tankwise_heater_boost_finished` |
| `tankwise_boost_skipped` | `tankwise_heater_boost_skipped` |
| `tankwise_guardian` | `tankwise_heater_guardian` |
| `tankwise_unusual_demand` | `tankwise_heater_unusual_demand` |

What does **not** change: the entity IDs (`sensor.tankwise_*`,
`binary_sensor.tankwise_*`, `select.tankwise_mode`…), the card type
(`custom:tankwise-card`), the address of the blueprint and the name of the
repository.

For those who call TankWise from their own code: the WebSocket commands of
the card are now `tankwise_heater/entries` and `tankwise_heater/config`, and
the logbook entries and the persistent notifications belong to
`tankwise_heater`.

## If something goes wrong

- **The copy could not be written** (step 4). TankWise 0.33.5 then leaves the
  learned data where it was (`.storage/tankwise.<entry ID>`) and writes an
  error to the log (**Settings → System → Logs**). Restore the backup of
  step 1 and open an
  [issue](https://github.com/horizonteroot/ha-tankwise/issues) with the
  error.
- **You deleted TankWise from 0.33.4 or earlier.** Restore the backup of
  step 1, update to 0.33.5 and start again from step 2.
- **The first load after recovering fails.** The copy is kept. Fix what the
  error says (usually an entity that is not available yet) and reload
  TankWise: the recovery is repeated.
- **You want to go back.** Restore the backup of step 1.
