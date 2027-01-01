# Moving to TankWise 0.34.0: the domain changes

TankWise 0.34.0 changes its internal identifier (its *domain*) from `tankwise`
to `tankwise_heater`, because another integration of the Home Assistant
Marketplace already uses `tankwise`.

Home Assistant cannot update an integration to a version with another
domain, and it does not let you uninstall an integration that is still
configured. So 0.34.0 is not installed as a normal update: TankWise is
deleted, uninstalled and installed again. Done in the order below, nothing
is lost.

> **Update to 0.33.5 before you delete anything.** From 0.33.5 on, deleting
> TankWise keeps a copy of its settings, its appointments and everything it
> has learned, and 0.34.0 recovers it. Deleting TankWise from **0.33.4 or
> earlier loses the settings and everything learned**, for good.

## What is kept

- **The entity IDs** (`sensor.tankwise_stored_energy` and the rest, also the
  ones you renamed), and with them their history, their long-term
  statistics and the dashboards, automations and scripts that use them.
- **What you changed in the entities and the device**: names, icons, areas,
  labels, aliases, and which entities are disabled or hidden.
- **Everything learned**: the tank model (heat losses, heater power,
  thermostat cut-off, stratification), the usage profile, the calibrations
  and the cost accounting.
- **The settings and the appointments**: the inputs, the options, the mode
  and the values of the number, switch and time entities.

## What you have to change by hand

- The **actions** of your own automations and scripts: `tankwise.boost`,
  `tankwise.replan` and the others become `tankwise_heater.boost`,
  `tankwise_heater.replan`…
- The **events** your automations listen to: `tankwise_boost_started`,
  `tankwise_plan_at_risk` and the others are renamed with the new domain.
- The **push button blueprint**: import it again, because it calls the
  actions of the old domain.
- Automations that use the TankWise **device** (a device trigger, condition
  or action) instead of its entities: the device is created again and has
  another identifier, so select it again.

The release notes of 0.34.0 give the exact new names.

## Steps

1. **Make a backup of Home Assistant** (**Settings → System → Backups**).
2. **Update.** If you use SolarSplit, update it to 0.16.5 or later. Update
   TankWise to 0.33.5. Restart Home Assistant.
3. **Wait until the water heater is not heating and no boost is running.**
   When TankWise is deleted it sends no more orders: a regulator that
   TankWise had put in manual mode stays in manual mode, heating, until
   0.34.0 is installed or you switch it back yourself. If you cannot wait,
   set the TankWise mode to **Shadow** first: TankWise then gives the
   regulator back in automatic.
4. **Delete TankWise** in **Settings → Devices & services → TankWise → ⋮ →
   Delete**. With several water heaters, delete them all. This is when the
   copy is written, to the file `.storage/tankwise.transfer` of the Home
   Assistant configuration.
5. **Uninstall TankWise** in **Settings → Marketplace**.
6. **Install TankWise 0.34.0** from the Marketplace and restart Home
   Assistant.
7. **Add TankWise** in **Settings → Devices & services → Add integration**
   and accept to recover the data of the copy.
8. **Update what uses the old names**: change the `tankwise.*` actions and
   the `tankwise_*` events in your own automations, import the push button
   blueprint again, and reload the browser (or the app) so the dashboard
   loads the card again.

## If something goes wrong

- **The copy could not be written.** TankWise then leaves the learned data
  where it was (`.storage/tankwise.<entry ID>`) and writes an error to the
  log (**Settings → System → Logs**). Restore the backup of step 1 and open
  an [issue](https://github.com/horizonteroot/ha-tankwise/issues) with the
  error.
- **You deleted TankWise from 0.33.4 or earlier.** Restore the backup of
  step 1, update to 0.33.5 and start again from step 2.
- **You want to go back.** Restore the backup of step 1.

Between steps 4 and 7 there is no TankWise: nothing plans the heating and
no safety of TankWise is watching. Do the steps in one go.
