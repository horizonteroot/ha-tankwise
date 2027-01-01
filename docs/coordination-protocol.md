# SolarSplit coordination protocol

This document is the contract between **SolarSplit** (`solarsplit`) and any other Home
Assistant integration that manages a load SolarSplit also manages. Such an integration is
a **participant**. Today's participants:

- **TankWise** (`tankwise_heater`): hot water always covered, at the lowest cost. It is in
  charge of the water heater day and night. Profile `regulable`. The versions of TankWise
  before 0.34.0 use the domain `tankwise`; SolarSplit accepts both, as the same participant.
- **PoolWise** (`poolwise`): the pool water always in good condition. It knows how many
  hours the filtration pump needs and when a dose needs flow. Profile `switched`.

SolarSplit shares the solar surplus among the house's loads, with as little grid as
possible, in the order of their priorities.

The same file is kept, byte for byte, in SolarSplit's repository and in every
participant's. The canonical copy lives in `ha-solarsplit` (see *Governance*).

## Model

- **SolarSplit is the coordinator.** Every participant talks to SolarSplit and only to
  SolarSplit: participants never talk to each other, and a participant ignores every
  message whose sender is not `solarsplit`.
- **One session per pair.** SolarSplit keeps one session with every participant entry,
  with its own state, its own agreed version and its own data. A session that fails,
  degrades or is refused changes nothing in the others.
- **One load per session.** A session is about the device both sides manage: one load of
  SolarSplit. What a participant sends applies to that load and to no other.
- **Profiles.** How a load is coordinated depends on its kind. A profile says who writes
  to the device in a cooperative session and which messages are exchanged. Version 1 has
  two: `regulable` and `switched`.

## Principles

1. **Each integration is complete on its own.** Without the other one, it fulfils its
   mission as if this protocol did not exist.
2. **Detected automatically, enabled by the user.** Each integration finds out by itself
   that the other one manages the same device and tells the user that cooperative mode
   can be enabled. It never enables it by itself.
3. **One owner per device.** In a cooperative session only one side writes to the device.
   The profile says which one.
4. **A versioned contract.** Every message carries the protocol version it belongs to.
   Both sides use the highest version they both understand.
5. **Failure falls back to independent.** If one side fails or goes silent, the other one
   goes back to working on its own without any user action.
6. **Safeties are outside both.** The device's own protections (a thermostat, a relay
   that cuts the supply, a maximum temperature, a participant's own interlocks) are never
   delegated to this protocol and keep working whatever either integration does. When
   SolarSplit does not carry out a safety request, the participant acts on the device
   itself.
7. **No shared code.** No integration imports code from another one. They only exchange
   events on the Home Assistant bus, described here.
8. **What goes over the protocol is also published as entities.** Every value a
   participant sends (its need, its urgency, its hours) and every answer SolarSplit gives
   (the state and the reason of the load, the plan) stays visible as entities of the
   integration that owns it. The protocol replaces how the two integrations read each
   other, never what the user, an automation or an older version of the other side can
   see.

## Status

| Part | Content | State |
| --- | --- | --- |
| Session | Detection, hello, heartbeat, bye, the mode states and the fallback to independent. The *Cooperative mode* option and the *Coordination* sensor. | Done (SolarSplit 0.6.0, TankWise 0.17.0) |
| `regulable` data | The data messages of the water heater (need, capacity, urgency, value of the sun, grid heating plan; solar allocation, surplus forecast, solar state, power margin). | Done (SolarSplit 0.7.0, TankWise 0.19.0) |
| `regulable` ownership | In cooperative mode only the participant writes to the regulator. | Defined only |
| `regulable` requests | What the water heater asks of SolarSplit: `grid_allowance` (an import the plan allows is not a lack of surplus) and `solar_opt_out` (the water heater wants no sun), both answered with `request_result`. | Done (SolarSplit 0.14.0, TankWise 0.30.0) |
| Standard | Any integration can be a participant; one session per pair; the hello's `profile`; the urgency's `kind`. | Done (SolarSplit 0.13.0) |
| `switched` | Relay loads with a daily objective: `load_need`, `run_request`, `hold`, `safety_stop`; `load_plan`, `stop_notice`, `request_result`, `load_state`. | Done (SolarSplit 0.13.0, PoolWise 0.8.0) |

Until the ownership of the `regulable` profile is implemented, each integration keeps
writing what it writes in independent mode (SolarSplit the heater's limit, TankWise its
mode and manual switch). The data messages only change what they know: see *Use of the
data* below. The two requests of the profile change what SolarSplit does with the
heater's limit and with the import it sees, never who writes what.

## Detection

Each side looks for the other one in two steps.

1. **Loaded entries.** A participant looks for config entries of `solarsplit` that are
   loaded or being set up; without one, it stays **independent** and sends nothing.
   SolarSplit accepts a message from any other domain whose `entry_id` is a loaded entry
   of that domain: a message whose sender entry is not a loaded entry of the sender's
   domain is ignored.
2. **Same device.** Each side announces in its hello the entities of the device it
   manages (the field `regulator_entities`, named after the first profile):

   | Integration | Entities announced |
   | --- | --- |
   | SolarSplit | For every regulable load: its *limit entity*, its *mode entity* and its *output entity*. For every relay load: the entity it switches. |
   | TankWise | Its *manual mode switch*, and when set its *regulator mode entity*, *regulator output switch* and *regulator sensor*. |
   | PoolWise | The switch of the filtration pump. |
   | Any participant | The entities it reads or writes on the device it manages. |

   Both manage the same device when the two lists share an entity, or when an entity of
   each list belongs to the same device in Home Assistant's device registry (the same
   device seen through different entities). Each side makes this check on its own, with
   its own registry. SolarSplit also finds which of its loads it is: the load that shares
   the entity or the device, of the kind the profile asks for.

When they do not manage the same device, each one stays independent: they are two
unrelated installations of the integrations.

**Who greets first.** A participant sends its hello when its entry is set up, if a
SolarSplit entry is loaded, and again whenever it finds a loaded SolarSplit entry it has
not greeted since that entry was loaded (it checks every 60 s). SolarSplit, when its
entry is set up, sends one hello to everyone (`to: null`) if a loaded entry exists of a
domain it knows as a participant: `tankwise_heater`, `tankwise`, and every domain it has
had a session with, which it remembers across restarts. So a single integration puts nothing on the
bus, and a restart or a reload of either side restores the session by itself.

## Transport

All messages are events on the Home Assistant bus with one name:

```text
energy_coordination
```

Event data (the envelope):

| Field | Type | Meaning |
| --- | --- | --- |
| `protocol` | int | Version of the protocol this message belongs to. A hello carries the highest version its sender supports; any other message, the agreed version. |
| `type` | str | Message type (see below). |
| `sender` | str | Domain of the sender: `solarsplit`, or the participant's domain (`tankwise_heater`, `poolwise`…). TankWise before 0.34.0 sends `tankwise`. |
| `entry_id` | str | Config entry ID of the sender. |
| `to` | str or null | Config entry ID of the receiver; null for everyone on the other side. |
| `sent_at` | str | Time the message was sent (ISO 8601, UTC). |
| `payload` | object | The message's own fields. |

Rules:

- A receiver ignores its own messages, messages from its own domain, messages addressed
  to another entry and message types it does not know. A participant also ignores every
  message whose sender is not `solarsplit`. Unknown fields are ignored, so a newer sender
  can add fields without breaking an older receiver.
- Messages are only sent while there is a loaded entry of the other side, so a single
  integration puts nothing on the bus.
- Times are ISO 8601 with an offset. Power is in W, energy in kWh, temperature in °C,
  prices in the currency of the price sensors per kWh, durations in s, hours in h.

## Hello

Sent by both. It opens or renews a session.

| Field | Type | Meaning |
| --- | --- | --- |
| `versions` | list[int] | Every protocol version the sender understands. |
| `capabilities` | list[str] | Message types beyond hello, heartbeat and bye that the sender implements (it sends its own and understands the other side's). |
| `cooperative` | bool | The sender's *Cooperative mode* option. |
| `regulator_entities` | list[str] | The entities of the device the sender manages (see Detection). The name is kept from the first profile. |
| `profile` | str | The participant's profile: `regulable` or `switched`. Optional. A hello without it from `tankwise_heater` or `tankwise` is `regulable`; from any other participant the profile is the kind of the load it matches (a regulable load, `regulable`; a relay load, `switched`). SolarSplit does not send it. |
| `reply` | bool | True when it answers a hello. A reply is never answered. |

When it is sent:

- when the entry is set up (a start, a reload, an option change), as *Who greets first*
  says;
- in answer to a hello that is not a reply (with `reply: true`, addressed to its sender);
- when a heartbeat comes from an entry without a session, or from a peer in degraded mode
  (a new hello after the silence).

**Version negotiation.** The agreed version is the highest one in both lists. Version 1 is
the first one. With no version in common, the receiver stays independent and raises a
repair issue (*incompatible coordination protocol*) until a compatible hello arrives or
the other entry goes away.

**Capabilities.** A data message is only sent if the receiver announced its capability.
A side that only implements the session announces none. TankWise and SolarSplit announce
the nine data messages of the `regulable` profile; SolarSplit also announces those of the
`switched` profile and the common ones, which an older participant ignores. From
SolarSplit 0.14.0 and TankWise 0.30.0 both also announce `grid_allowance` and
`solar_opt_out`, and TankWise announces `request_result`: with a side that does not
announce them, neither request is sent and both work as they did before.

## Heartbeat

Sent by both, every **60 s**, to the peer of the session.

| Field | Type | Meaning |
| --- | --- | --- |
| `seq` | int | Counter, from 1 on every setup of the entry. |
| `cooperative` | bool | The sender's *Cooperative mode* option now. |
| `maintenance` | bool | The sender is in a maintenance window (devices being updated: its readings are not learned from, the device may be offline). |

Without a heartbeat or a hello from the peer for **5 min**, the session is lost (see the
states). A heartbeat from a peer whose session was lost does not restore it: the receiver
answers with a new hello, and the session is restored by the reply.

## Bye

Sent by both when their entry is unloaded (a reload, a removal, disabling it). No fields.
The receiver ends the session at once instead of waiting 5 min: a cooperative session
becomes degraded, any other one is closed (independent).

## Data messages

All belong to version 1 and each one is its own capability (its message type): a side
only sends it once the other side announced it. They are addressed to the peer of the
session and only sent while the state is `cooperative`. "On change" means when the value
changes enough to matter, at most once a minute unless stated; a message sent "on change"
only is also sent again at least every 15 min. Requests and their answers (`run_request`,
`hold`, `safety_stop`, `grid_allowance`, `solar_opt_out`, `request_result`, `stop_notice`)
are sent at once.

Received data only counts while the state is `cooperative`. It is dropped when the state
leaves `cooperative` and on every hello (a hello opens or renews the session, so the
other side may have lost what it had): after a hello, or when a session becomes
cooperative, each side sends all its data messages again, and a participant sends again
the requests it still wants. Until a message arrives, each side uses what it would use
alone (an entity, or nothing). The one exception is a safety stop: SolarSplit keeps it
until it is released (see `safety_stop`).

## Profile `regulable`

A load that regulates its own power (a water heater behind a diverter). SolarSplit never
switches it: it sets its power limit. **Writer in a cooperative session:** as in
independent mode until the ownership is implemented (SolarSplit the limit, the
participant its mode and manual switch); after it, only the participant.

From the participant: `heater_need`, `capacity_now`, `urgency` (common), `solar_value`,
`grid_heating_plan`, `grid_allowance`, `solar_opt_out`. From SolarSplit:
`solar_allocation`, `surplus_forecast`, `solar_state`, `power_margin`, and
`request_result` (common) in answer to the last two.

### `heater_need`: water heater need

From TankWise. When its plan changes, and at least every 15 min.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `energy_kwh` | float | kWh | Energy the tank still needs before the next deadline (from the temperature now to the target, without losses). |
| `deadline` | str or null | ISO 8601 | When that energy is needed: the start of the next appointment block; null without one (the target is then the reserve check, the useful floor). |
| `target_temperature` | float | °C | Temperature the plan wants at the deadline. |
| `tank_temperature` | float or null | °C | Temperature now. |
| `full` | bool | | The tank cannot take more now (the thermostat has cut). |

### `capacity_now`: capacity now

From TankWise. With every heartbeat and on change.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `max_w` | float | W | What the heater can take now (its learned rated power; 0 when the thermostat has cut or the tank is full, within 1 °C of the learned cut-off, or TankWise is off). |
| `wanted_w` | float | W | What the plan wants from the sun now (0 to `max_w`). |
| `accepts_heat` | bool or null | | Whether the tank takes heat if it is offered power now, whatever TankWise's mode: false when the thermostat is open or the tank is at its cut-off temperature; true when it can absorb heat; null when it is not known (no temperature). Optional. |
| `heater_w` | float | W | The learned power of the heater's element (its rated power until it is learned), also when `max_w` is 0. Optional. |

`accepts_heat` and `heater_w` were added to version 1 after its first release (TankWise
0.20.1, SolarSplit 0.9.1). They are optional: a receiver that does not know them ignores
them and uses `max_w`, and a receiver that does not get them (an older sender, or null)
does what it did without them.

TankWise does not see the thermostat, only what it does. `accepts_heat` is:

- true while the element draws power (more than 50 W), whatever the temperature;
- false within 1 °C of the learned cut-off temperature;
- false after a cut-off was observed, until the element is seen drawing power again or
  the tank is 5 °C below the cut-off: the thermostat has closed again for sure only
  then, since its differential is not learned;
- true otherwise (also after a restart, until a cut-off is observed);
- null without a temperature, unless the element draws power.

### `solar_value`: value of the sun per hour

From TankWise. When its plan changes.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `hours` | object | €/kWh | `{local hour start: value}`: what one kWh of sun into the heater at that hour saves in grid energy the plan would buy later. 0 when the heater does not need it. |

An estimate: the mean price of the grid heating the plan buys in the 24 hours after
that hour; 0 in an hour where the plan lets the surplus go to the grid, where the tank
is full, or with no grid heating after it.

### `grid_heating_plan`: planned grid heating

From TankWise. When its plan changes.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `slots` | list | | `[{start, end, power_w}]`: the periods the plan heats from the grid, with ISO 8601 times and W. |

### `solar_allocation`: sun allocated

From SolarSplit. With every heartbeat while there is solar production, and on change.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `now_w` | float | W | Surplus allocated to the heater now. The import of a grid allowance in force is not surplus and is not counted. |
| `today_kwh` | float | kWh | Surplus the heater has got today. |
| `priority` | int | | The heater's place in SolarSplit's priority walk now (1 = first). |

### `surplus_forecast`: expected and reserved surplus per hour

From SolarSplit. When its plans or the forecast change, and at least every hour.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `hours` | object | | `{local hour start: {expected_w, reserved_w}}`: the surplus SolarSplit expects at that hour (forecast less the house's base load) and the part the loads ahead of the heater take, today and tomorrow. |
| `reserved_if_not_urgent` | object | W | `{local hour start: W}`: the reserve as if the heater were not urgent (see *Reserved surplus* in SolarSplit's design). |

Replaces the *Reserved surplus* sensor that TankWise reads today.

### `grid_allowance`: an import the plan allows

From the participant. At once, and again with every heartbeat while it lasts.

A planned grid heating can run with the regulator in automatic and its grid target
raised, so that it takes the surplus there is and only the rest from the grid. That
import is wanted. Without this message SolarSplit would take it for a lack of surplus
and switch off the loads behind the heater, and its limit of the regulator would hold
the import back.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `action` | str | | `grant` or `release`. |
| `id` | str | | The heating run it is for, chosen by the participant (TankWise: the start of the run). A `grant` with the `id` in force renews it; with another `id` it replaces it. |
| `watts` | float | W | The import allowed: the most the heater may take from the grid now. With `grant`. |
| `until` | str | ISO 8601 | When the allowance ends if it is not renewed or released before: the end of the heating run. With `grant`. |

One allowance is in force at most. It ends when it is released, at `until`, on a hello,
when the session leaves `cooperative`, and when SolarSplit cannot carry it out any more.
While it is in force SolarSplit:

- does not take the import for a lack of surplus. The import authorized is the smallest
  of `watts` (as accepted), the import measured and the power the heater draws. That much
  is added to what the relay loads behind the heater in the walk have to stay on, so
  they are not switched off because of it. It never switches a load on: the sun the
  loads are given is the real one.
- does not hand out the power the heater leaves free: the heater is not saturated, its
  claim stays, and a load that follows the grid by itself (a grid-feed load) is told the
  grid without the authorized import.
- raises the heater's limit to what it would assign plus the watts accepted, never over
  the load's maximum, and puts the normal limit back when the allowance ends.
- respects the house's power limit (the contracted power less the grid margin, see
  `power_margin`) at every `grant`: the room is that limit less what the rest of the
  house imports. With room for less than asked the allowance is accepted for that much
  (`trimmed: true`, with the `watts` accepted); with room for less than 50 W it is
  rejected, or ended if it was in force (`grid_limit`).

It is answered with a `request_result`, at every `grant`: `accepted` with the `watts`
accepted, `until` and `trimmed`; `rejected` with the reason (`grid_limit`, `shadow`,
`paused`, `unmanaged`, `unavailable`, `not_supported`, `invalid`, `expired`); and `ended`
when an allowance in force stops (`released`, `expired`, or one of the reasons above).
A `release` of an allowance that is not in force is not answered.

The participant uses the allowance only once it is accepted, and then the watts accepted.
Rejected, ended, without the capability on the other side, or without an answer in 30 s,
it heats as it does alone when there is no allowance (TankWise: manual mode at full
power, for the rest of that heating run). While it waits for the answer it imports
nothing on purpose. It releases the allowance when the heating ends or goes on in manual
mode.

### `solar_opt_out`: the water heater wants no sun

From the participant. At once, and again with every heartbeat while it is active.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `active` | bool | | True: the load wants no surplus until further notice. False: it wants it again. |
| `reason` | str | | Why: `away` (the home is empty and the sun must not heat it), or any other code of the participant. Optional. |
| `until` | str or null | ISO 8601 | When it ends by itself. Null: when the participant says so. Optional. |

While it is active SolarSplit treats the heater as a load that takes nothing: it is
saturated at once, nothing is reserved for it, its limit goes to its minimum, and
the surplus goes to the next loads in the walk or to the grid. Its reason is `opt_out`.
This rules whatever the load's own conditions say (the global condition, the season):
see *Behaviour*. It ends when the participant sends `active: false`, at `until`, on a
hello, when the session leaves `cooperative`, and when SolarSplit cannot carry it out
any more; SolarSplit then manages the limit as usual.

It never holds back what the participant takes from the grid:

- the participant sends `active: false` before any heating from the grid (TankWise: a
  boost, the guardian, a rescue, a planned grid heating, the anti-legionella cycle of the
  return), and `active: true` again afterwards if it still wants no sun;
- SolarSplit does not apply it while the regulator is in the participant's manual mode,
  nor while a grid allowance is in force.

It is answered with a `request_result` (`id` null), at every message with `active: true`:
`accepted`, or `rejected` with the reason (`shadow`, `paused`, `unmanaged`, `unavailable`,
`not_supported`, `invalid`, `expired`); and `ended` when an active one stops (`released`,
`expired`, or one of the reasons above). When it is rejected or ended by SolarSplit, or
not answered in 30 s, the participant keeps the sun out by its own means if it has them
(TankWise: it switches the regulator output off, as it does alone), and hands over when
SolarSplit accepts. Without the capability on the other side nothing is sent and the
participant does what it did before the message existed.

### Use of the data

The data messages change what each side knows in a cooperative session, not who writes
to the regulator:

| Integration | Uses | Instead of (alone, or outside `cooperative`) |
| --- | --- | --- |
| SolarSplit | `urgency`: `critical` gives the heater its urgency priority; `none` and `soon` keep its normal place. | The heater's urgency entity. |
| SolarSplit | `capacity_now` with `accepts_heat`: false, the heater is saturated at once and nothing is reserved for it, so the loads behind it take the surplus without waiting the saturation time; true, it is not saturated and keeps its claim up to its limit even while it draws nothing, so a load behind that took the surplus gives it back. Only if the heater then leaves surplus really exported for the saturation time does it count as saturated, for 10 min at most before it is offered again. | Seeing it in the surplus (export while the heater draws below its limit). |
| SolarSplit | `capacity_now` without `accepts_heat` (or null), with `max_w` 0: the heater is saturated at once, once the surplus it leaves is seen. | The same. |
| SolarSplit | `heater_w` of `capacity_now`: when it is below the heater's limit, it is the most the heater is taken to draw (what is reserved for it, and what "below its limit" means). | The heater's limit. |
| TankWise | `reserved_if_not_urgent` of `surplus_forecast`: the reserve subtracted from the expected surplus. | The *Reserved surplus* sensor, if configured. |
| SolarSplit | `grid_allowance`: the authorized import is not a lack of surplus for the loads behind the heater, the power the heater leaves free is not handed out, and the heater's limit is raised by the allowance. | Nothing: the import counts as any other. |
| TankWise | The `request_result` of `grid_allowance`: the watts accepted are the grid target of the regulator in a planned grid heating with sun. | Its own figure (the heater power less the expected surplus). Manual mode at full power when SolarSplit does not accept. |
| SolarSplit | `solar_opt_out`: the heater is saturated, nothing is reserved for it and its limit is closed. | Nothing: the heater takes the surplus by its place in the walk. |
| TankWise | The `request_result` of `solar_opt_out`: accepted, the regulator output is left alone and the plan counts on no sun. | Switching the regulator output off itself. |

The heater SolarSplit applies TankWise's data to is the regulable load whose regulator
entities TankWise announced (the same entity or device), or else its first regulable
load. Every other message is kept for the diagnostics; the ownership of the regulator
will use them to allocate the sun and to plan the grid heating within the power margin.

## Profile `switched`

A relay load with a daily objective (a filtration pump): so many hours guaranteed before
a deadline, more hours only with surplus. **Writer in a cooperative session: SolarSplit
is the only one that switches the relay.** The participant asks; it never switches the
relay nor SolarSplit's *Manage* switch of the load. Outside a cooperative session, or
while `load_state` says the load is not managed, the participant works as it does alone.

From the participant: `load_need`, `urgency` (common), `run_request`, `hold`,
`safety_stop` (common). From SolarSplit: `load_state`, `load_plan`, `stop_notice`,
`request_result` (common), and `solar_state` and `power_margin` if the participant
announces them.

### `load_need`: the day's objective

From the participant. On change, and at least every 15 min.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `guaranteed_h` | float | h | Hours the load must run in the objective's day before the deadline, from the grid if the sun does not give them. |
| `maximum_h` | float or null | h | Hours it may run in the day; above the guaranteed ones, only with surplus. Null: no maximum. |
| `deadline` | str or null | ISO 8601 | When the guaranteed hours must be done. Null: the end of the objective's day of the load. |
| `done_h` | float | h | Hours done so far in the objective's day, by the participant's count, whoever switched the load. |
| `policy` | str | | Energy policy for the hours from the grid: `cheapest` (the hours missing are bought in the cheapest hours before the deadline) or `grid_allowed` (while the participant's urgency is `critical` and guaranteed hours are missing, the load may also run from the grid now). Optional; `cheapest` without it. |

While the session is cooperative it replaces the entities of the load's daily objective
in SolarSplit (minimum hours, maximum hours, deadline and hours done). The start of the
objective's day stays the one configured in the load. Outside a cooperative session
SolarSplit reads those entities as before. The urgency of the need travels in the common
`urgency` message, which replaces the load's urgency entity.

### `run_request`: run now

From the participant. At once.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `id` | str | | The request's name, chosen by the participant. A new message with the same `id` replaces it. |
| `action` | str | | `start` or `cancel`. |
| `duration_s` | float | s | How long the load must run, from the moment the request is accepted. With `start`. |
| `reason` | str | | Why: `boost`, `dose`, `reading`, `shock`, `frost`, or any other code of the participant. With `start`. |
| `expires` | str or null | ISO 8601 | The request is void after this time, whatever was done. Null: when the duration ends. Optional. |

SolarSplit switches the load on now, whatever the surplus, the price, the time of day,
the daily maximum, the season and the conditions of the load, and keeps it on until the
duration ends, the request expires or it is cancelled. Several requests can be active;
the load runs while any of them is. What runs counts in the hours on of the load. When
the last request ends, the load goes back to its plan: it stays on if the plan or the
surplus wants it on, and SolarSplit switches it off otherwise. Neither is a manual change
nor an external switch-off for SolarSplit, and its *Manage* switch is never touched. The
minimum on and off times of the load still protect its motor.

It is answered with a `request_result`: `accepted` with the time it runs until, or
`rejected` with the reason; and `ended` when it stops being active for any cause.

The reason `frost` is an installation safety run: see *Arbitration*.

### `hold`: do not switch off

From the participant. At once.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `id` | str | | The hold's name, chosen by the participant. A new message with the same `id` replaces it. |
| `action` | str | | `start` or `release`. |
| `until` | str | ISO 8601 | Until when the load must not be switched off. With `start`. |
| `reason` | str | | Why (`dose`…). Optional. |

While a hold is active SolarSplit does not switch the load off because of its plan, the
lack of surplus or its daily maximum. A hold never switches the load on. Each load has a
longest hold (60 min by default): a longer one is accepted up to that long, and the
answer says so (`trimmed: true`, with the real `until`). It ends when it is released,
when it expires, or when the arbitration breaks it (`ended`, with the reason).

### `load_state`: who has the load

From SolarSplit. On change, and at least every 15 min.

| Field | Type | Meaning |
| --- | --- | --- |
| `managed` | bool | SolarSplit switches the load now. False: it does not, and requests are rejected; the participant works as it does alone until it is true again. |
| `reason` | str or null | Why it is not managed: `shadow` (SolarSplit only publishes its decisions), `unmanaged` (its *Manage* switch is off), `paused` (SolarSplit's master switch is off), `blocked` (something else switched it off), `manual` (a person changed it), `unavailable`. Null when managed. |
| `on` | bool or null | Whether the load is on. |
| `cause` | str or null | SolarSplit's reason code for the load in this cycle (`fits`, `no_budget`, `grid_fill`, `run_request`, `hold`, `safety_stop`…), as its *Reason* sensor shows it. |

### `load_plan`: when the load is expected to run

From SolarSplit. On change, and at least every 15 min.

| Field | Type | Meaning |
| --- | --- | --- |
| `slots` | list | `[{start, end, source}]`: the periods the plan counts on for the guaranteed hours still missing, with ISO 8601 times; `source` is `solar` (the expected surplus covers it) or `grid`. Empty when nothing is missing or nothing is planned. |
| `running_until` | str or null | When the load is expected to stop if it is on now and that is known (the end of a request, of a grid period, of the hours missing or of the daily maximum). Null: off, or not known (it runs on surplus). |

A plan is an expectation, not a promise: the surplus decides in the end.

### `stop_notice`: the load is about to be switched off

From SolarSplit. At once, once per stop.

| Field | Type | Meaning |
| --- | --- | --- |
| `at` | str | When the load is expected to be switched off (ISO 8601). |
| `reason` | str | `plan_end`, `target_reached`, `request_end` or `no_surplus`. |

Sent before a stop SolarSplit can foresee, as long before as the load's notice time
(5 min by default), and as soon as a switch-off delay starts when the surplus is gone.
It is not sent when an active hold covers that time. A participant that needs the load
longer answers with a `hold` (or a `run_request`).

## Common messages

### `urgency`: urgency

From any participant. On change.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `level` | str | | `none`, `soon` (the participant needs the sun of the coming hours to avoid the grid) or `critical` (what it looks after is at risk: its load goes first). |
| `reason` | str or null | | Why (the participant's reason code). |
| `until` | str or null | ISO 8601 | When the level is expected to drop. |
| `kind` | str | | What is at risk: `hot_water`, `water_quality`, `frost`, or any other code. Optional; without it, an urgency from `tankwise_heater` or `tankwise` is `hot_water`. |

`critical` replaces the urgency entity SolarSplit reads for the load in independent mode
(for TankWise, its *Plan at risk* binary sensor). For TankWise it is on for the plan's
own reasons (`appointments`, `demand`, `solar_priority`); the controller's reasons (the
regulator or the probe unavailable) are not helped by the sun and do not raise it. `soon`
is sent while the plan needs the surplus to avoid buying grid energy (TankWise's high
priority power request). The `kind` decides the place of the urgency in the arbitration.

### `safety_stop`: stop now

From any participant. At once.

| Field | Type | Meaning |
| --- | --- | --- |
| `action` | str | `stop` or `release`. |
| `reason` | str | Why (`dry_run`…). With `stop`. |

SolarSplit switches the load off at once, without waiting for its minimum on time or
its delays, and does not switch it on again for any cause (plan, surplus, grid hours,
requests, holds) until the participant releases it or the user acknowledges it in
SolarSplit (a button of the load). It is not an external switch-off: the load is not
blocked afterwards. SolarSplit remembers it across restarts and outside a cooperative
session. Nothing goes over it.

It is answered with a `request_result`: `accepted`; `rejected` when SolarSplit does not
switch the load (see `load_state`), and then the participant stops the device itself;
`ended` when it is released or acknowledged. SolarSplit implements it for the `switched`
profile; for a regulable load it is `rejected` with `not_supported`.

### `request_result`: answer to a request

From SolarSplit. At once.

| Field | Type | Meaning |
| --- | --- | --- |
| `request` | str | The message type it answers: `run_request`, `hold`, `safety_stop`, `grid_allowance` or `solar_opt_out`. |
| `id` | str or null | The `id` of the request; null for a safety stop and for a solar opt-out. |
| `status` | str | `accepted`, `rejected` or `ended`. |
| `reason` | str or null | Why it was rejected or ended. Rejected: `shadow`, `unmanaged`, `paused`, `blocked`, `manual`, `unavailable` (the load is not managed: see `load_state`), `grid_limit` (the house's power limit), `water_heater_priority` (the arbitration), `safety_stop`, `not_supported`, `invalid`. Ended: `completed`, `cancelled`, `released`, `expired`, `acknowledged`, or one of the reasons above. |
| `until` | str or null | Accepted: until when it runs, holds or is in force (ISO 8601). |
| `trimmed` | bool | A hold accepted for less time than asked, or a grid allowance accepted for fewer watts than asked. Optional. |
| `watts` | float | A grid allowance accepted: the import SolarSplit agreed to (W). Optional. |

A participant that sends `grid_allowance` or `solar_opt_out` announces `request_result`
too, since it needs the answer; SolarSplit only sends an answer to a participant that
announced it.

### `solar_state`: solar state

From SolarSplit. On change, and at least every 15 min.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `production` | bool | | There is solar production. |
| `mode` | str | | SolarSplit's mode: `normal`, `zero_injection`, `paused` or `no_solar`. |
| `shadow` | bool | | SolarSplit only publishes its decisions. |

### `power_margin`: power margin

From SolarSplit. With every heartbeat, and on change of more than 200 W.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `margin_w` | float or null | W | Import the house can still take now before the contracted power less the grid margin; null when the contracted power is unknown. |
| `grid_fill_w` | float | W | Power SolarSplit is filling from the grid now. |

SolarSplit sends `solar_state` and `power_margin` to every participant that announces
them, whatever its profile.

## Arbitration

When several needs meet, SolarSplit decides in this order:

1. **Safety.** A `safety_stop` goes over everything. Then the installation safety runs
   (a `run_request` with the reason `frost`): they run whenever the load is managed,
   whatever the price and the surplus, ahead of every urgency, and only give way to the
   house's power limit (the contracted power less the grid margin).
2. **Hot water.** A `critical` urgency of the kind `hot_water` always goes first in the
   priority walk. While it lasts, the other participants' holds are broken (`ended`,
   reason `water_heater_priority`) and their run requests other than `frost` are rejected
   or ended with the same reason: their loads go back to their place in the walk, behind
   the heater.
3. **Other urgencies.** Any other `critical` urgency gives its load the *urgency
   priority* configured for it in SolarSplit.
4. **Normal priorities.** The priorities configured for each load. When a `switched`
   participant's load and a `regulable` participant's load have the same priority, the
   *Cooperative order* setting of SolarSplit says which one goes first: the switched one
   by default (the pump before the heater), or the regulable one. Rule 2 always applies.

Every run SolarSplit starts for a request, and every load a hold keeps on, respects the
house's power limit: over it, the request is rejected or the load is switched off
(`grid_limit`). A grid allowance respects it too: it is trimmed to the room there is, or
rejected. A grid allowance does not change the order of the walk: it only keeps the
loads behind the heater from paying for an import that is wanted.

## Mode states

Each side keeps one state for each session:

| State | Meaning |
| --- | --- |
| `independent` | No other integration on the same device, or no version in common. Each one works on its own. |
| `proposed` | The other one is there, manages the same device and understands a common version, but *Cooperative mode* is off on at least one side. Each one still works on its own; the side with the option off tells the user it can be enabled. |
| `cooperative` | Both have *Cooperative mode* on, a version is agreed and heartbeats arrive. |
| `degraded` | A cooperative session lost its peer (no heartbeat for 5 min, or a bye). It works as `independent` until the peer comes back. |

Transitions:

```text
independent --hello, same device, common version, option off on a side--> proposed
independent --hello, same device, common version, both options on-----> cooperative
proposed    --option on both sides (heartbeat or hello)----------------> cooperative
cooperative --option off on a side------------------------------------> proposed
proposed    --5 min without heartbeat, or bye--------------------------> independent
cooperative --5 min without heartbeat, or bye--------------------------> degraded
degraded    --hello (after the new hello it asked for)-----------------> cooperative (or proposed)
degraded    --no loaded entry of the other side any more---------------> independent
any         --hello without a common version-----------------------------> independent + repair issue
any         --hello naming a different device----------------------------> independent
```

The state is evaluated on every message received and every 60 s.

## Behaviour

| Situation | Participant | SolarSplit |
| --- | --- | --- |
| Only one installed | Independent: it does its job alone. Sends nothing. | Independent: it shares the surplus alone, with the load as any other. Sends nothing. |
| Both, cooperative off on a side | Proposed. Works as independent. | Proposed. Works as independent. |
| Both, cooperative on, `regulable` | Cooperative. It sends its need, capacity, urgency and the value of the sun, and plans its grid heating as in independent mode. Once the ownership is implemented it is the only writer to the regulator, and turns the solar allocation into the regulator's limit and mode. | Cooperative. It uses the participant's urgency and capacity, and sends the allocation, the forecast and the reserve, the solar state and the power margin. Once the ownership is implemented it does not write to the regulator. Without solar production it does not act on the heater. |
| Both, cooperative on, `switched` | Cooperative. It sends its need and its urgency, asks for runs and holds, and never switches the relay nor the *Manage* switch. | Cooperative. It is the only one that switches the relay: by its plan, by the surplus and by the participant's requests. |
| `regulable`, the heater's own conditions fail in SolarSplit (the global condition, the season, its eligibility entity) | Nothing changes for it: the session stays cooperative and it keeps sending its data. | The session and the other loads are not affected: the conditions are per load. The heater is not limited: SolarSplit gives its limit the maximum back if it had lowered it, does not count its power as assigned surplus, reserves nothing for it and shows the reason (`global_condition`…). The regulator then takes what its own automatic mode finds. A solar opt-out rules over this: see the next row. |
| `regulable`, a solar opt-out active | It sent `solar_opt_out` and leaves the regulator output alone while SolarSplit accepts; it withdraws it before any heating from the grid. | The heater's limit is closed and nothing is reserved for it, also while the global condition or the season would leave the heater unlimited: the wish of the participant goes first. Not while the regulator is in the participant's manual mode, nor during a grid allowance. |
| `regulable`, a grid allowance in force | It heats with the regulator in automatic and its grid target at the watts accepted. | The authorized import does not switch the loads behind the heater off, the heater's limit is raised by it, and nothing the heater leaves free is handed out. |
| `regulable`, a request rejected, ended or not answered in 30 s | It does what it does alone: manual mode at full power instead of the allowance, the regulator output off instead of the opt-out. | It says why (`request_result`) and manages the heater as without the request. |
| `switched`, the load not managed (`load_state`) | Works as independent for as long as it lasts, with the session open. | Rejects the requests and says why. |
| The participant's heartbeat lost | — | Degraded for that session. It drops the participant's data and requests (a safety stop stays; a grid allowance and a solar opt-out end, and the heater's limit goes back to normal) and works as independent: the entities of the load again. `regulable`: once the ownership is implemented, it gives the heater's limit its maximum back and leaves the regulator in its automatic mode. |
| SolarSplit's heartbeat lost | Degraded. It keeps going alone, with what it knows without SolarSplit: no grid allowance is agreed (its own rule again) and it keeps the sun out itself if it wants none. | — |
| Incompatible versions | Independent and a repair issue. | Independent and a repair issue, for that session only. |
| Firmware update of the device | Its maintenance window opens: heartbeats keep going with `maintenance: true`, the device's unavailability is not a failure of the peer, and the owner of the device does not write to it until the window ends; then it writes its value again. | The same: `maintenance: true`, no write to the device during the window, and the session is kept. |

## User interface

- **Cooperative mode** option (off by default) in every integration. In SolarSplit one
  option covers every participant.
- When the state is `proposed` and the option is off on this side, a repair issue says
  that cooperative mode can be enabled; it disappears when it is enabled or the other
  integration goes away. SolarSplit raises one per participant.
- A diagnostic **Coordination** sensor in every integration: the state (`independent`,
  `proposed`, `cooperative` or `degraded`), with attributes `agreed_version`,
  `last_heartbeat` (time of the last heartbeat received), `last_message` (type, sender
  and time of the last message received), `peer` (the other entry's domain and ID),
  `peer_cooperative` and `cooperative_enabled`; and `data_received`, the time each data
  message type last arrived (empty outside `cooperative`); and `grid_allowance` and
  `solar_opt_out`, the request in force or asked and its answer. In SolarSplit, with several
  participants, the state and these attributes are those of the session that most needs
  attention (`degraded`, then `proposed`, then `cooperative`, then `independent`), and
  the attribute `participants` lists every session with the same fields, its profile and
  its load.

## Integrating a new integration

Checklist for an integration that wants to coordinate a load with SolarSplit:

1. **Choose a profile.** `regulable` for a load that regulates its own power, `switched`
   for a relay load with hours to do. If neither fits, propose a new profile in this
   document first (see *Governance*): nothing is implemented before it is written here.
2. **Copy this document** to `docs/coordination-protocol.md` of the repository, byte for
   byte, and keep it so.
3. **Session.** Listen to `energy_coordination`; ignore every sender that is not
   `solarsplit`, every `entry_id` that is not a loaded SolarSplit entry and every message
   addressed to another entry. Send the hello (who greets first), answer hellos, send a
   heartbeat every 60 s and a bye on unload. Import nothing from SolarSplit.
4. **Detection.** Announce in `regulator_entities` the entities of the device, and the
   `profile`. Compare SolarSplit's list with your own, by entity and by device.
5. **Versions and capabilities.** Announce the versions understood and one capability per
   data message implemented. Send a data message only if SolarSplit announced it.
6. **States.** Keep `independent`, `proposed`, `cooperative` and `degraded` as above,
   evaluated on every message and every 60 s. Drop the data received on every hello and
   whenever the state leaves `cooperative`.
7. **Cooperative mode** option, off by default; the repair issue while `proposed` with
   the option off; the repair issue without a common version; the *Coordination* sensor
   with the attributes above.
8. **The profile's messages.** Send the participant's messages of the profile and use
   SolarSplit's. For `switched`: never switch the relay nor the *Manage* switch while
   the session is cooperative and `load_state` says `managed`.
9. **Keep publishing entities** for everything sent, so an older SolarSplit, an
   automation or the user see the same values.
10. **Independent outside `cooperative`.** In any other state, and while a `switched`
    load is not managed, do exactly what the integration does without SolarSplit.

Conformance tests every participant has:

- its hello when SolarSplit is loaded, and its reply to SolarSplit's hello; nothing on
  the bus without SolarSplit;
- no version in common: independent and the repair issue;
- `proposed` with an option off, `cooperative` with both on, `degraded` after 5 min
  without a heartbeat or a bye, and back to `cooperative` after the new hello;
- unknown fields and unknown message types are ignored;
- messages from any sender other than `solarsplit`, from an entry that is not loaded, or
  addressed to another entry, are ignored;
- the data received is dropped when the state leaves `cooperative`, and the integration
  then behaves as it does alone.

## Governance

- The canonical document lives in `ha-solarsplit`. A change starts there and is copied to
  every participant's repository in the same change, so all the copies stay identical.
- A new message, or a new optional field of an existing one, is a new capability or an
  ignorable field **in the same version**: older sides keep working.
- A change that an older side cannot ignore is a **new version**. Every side keeps
  understanding the previous one for as long as an integration that only speaks it is
  supported.
- A new profile is written here (its writer, its messages, its place in the arbitration)
  before any integration implements it.

## Example

TankWise starts while SolarSplit is loaded, both with cooperative mode on:

```json
{"protocol": 1, "type": "hello", "sender": "tankwise_heater", "entry_id": "01J...TW", "to": null,
 "sent_at": "2026-12-03T10:00:00+00:00",
 "payload": {"versions": [1], "capabilities": [], "cooperative": true,
             "regulator_entities": ["switch.diverter_manual_mode", "select.diverter_mode"],
             "reply": false}}
```

```json
{"protocol": 1, "type": "hello", "sender": "solarsplit", "entry_id": "01J...SS", "to": "01J...TW",
 "sent_at": "2026-12-03T10:00:00+00:00",
 "payload": {"versions": [1], "capabilities": [], "cooperative": true,
             "regulator_entities": ["number.diverter_limit", "select.diverter_mode"],
             "reply": true}}
```

Both share `select.diverter_mode`, agree on version 1 and go to `cooperative`. Then each
one sends, every 60 s:

```json
{"protocol": 1, "type": "heartbeat", "sender": "solarsplit", "entry_id": "01J...SS", "to": "01J...TW",
 "sent_at": "2026-12-03T10:01:00+00:00",
 "payload": {"seq": 1, "cooperative": true, "maintenance": false}}
```

PoolWise, in a cooperative session on the pump `switch.pool_pump`, needs flow for a dose
at night:

```json
{"protocol": 1, "type": "run_request", "sender": "poolwise", "entry_id": "01J...PW", "to": "01J...SS",
 "sent_at": "2026-12-19T21:30:00+00:00",
 "payload": {"id": "dose", "action": "start", "duration_s": 1800, "reason": "dose",
             "expires": "2026-12-19T22:10:00+00:00"}}
```

```json
{"protocol": 1, "type": "request_result", "sender": "solarsplit", "entry_id": "01J...SS", "to": "01J...PW",
 "sent_at": "2026-12-19T21:30:00+00:00",
 "payload": {"request": "run_request", "id": "dose", "status": "accepted", "reason": null,
             "until": "2026-12-19T22:00:00+00:00"}}
```

TankWise, in a cooperative session, starts a planned grid heating at 14:00 with 250 W of
surplus expected and a 1500 W element; the house's power limit leaves room for 800 W:

```json
{"protocol": 1, "type": "grid_allowance", "sender": "tankwise_heater", "entry_id": "01J...TW", "to": "01J...SS",
 "sent_at": "2026-12-21T13:00:00+00:00",
 "payload": {"action": "grant", "id": "2026-12-21T14:00:00+01:00", "watts": 1250,
             "until": "2026-12-21T15:00:00+01:00"}}
```

```json
{"protocol": 1, "type": "request_result", "sender": "solarsplit", "entry_id": "01J...SS", "to": "01J...TW",
 "sent_at": "2026-12-21T13:00:00+00:00",
 "payload": {"request": "grid_allowance", "id": "2026-12-21T14:00:00+01:00", "status": "accepted",
             "reason": null, "until": "2026-12-21T15:00:00+01:00", "trimmed": true, "watts": 800}}
```

The home is left empty, with the sun not wanted while away:

```json
{"protocol": 1, "type": "solar_opt_out", "sender": "tankwise_heater", "entry_id": "01J...TW", "to": "01J...SS",
 "sent_at": "2026-12-22T08:00:00+00:00",
 "payload": {"active": true, "reason": "away", "until": null}}
```

```json
{"protocol": 1, "type": "request_result", "sender": "solarsplit", "entry_id": "01J...SS", "to": "01J...TW",
 "sent_at": "2026-12-22T08:00:00+00:00",
 "payload": {"request": "solar_opt_out", "id": null, "status": "accepted", "reason": null,
             "until": null}}
```

## Protocol changelog

| Date | Version | Change |
| --- | --- | --- |
| 2026-12-03 | 1 | First version: the session between TankWise and SolarSplit. |
| 2026-12-06 | 1 | The data messages of the water heater. |
| 2026-12-12 | 1 | `capacity_now` gains the optional `accepts_heat` and `heater_w`. |
| 2026-12-19 | 1 | The protocol becomes the standard for any participant: one session per pair, the optional `profile` of the hello (`regulator_entities` now means the entities of the device managed), the optional `kind` of `urgency`, the common `safety_stop` and `request_result`, the profile `switched` (`load_need`, `run_request`, `hold`, `load_state`, `load_plan`, `stop_notice`) and the arbitration. Nothing changes for the `regulable` profile. No new version: only new capabilities and optional fields. |
| 2026-12-21 | 1 | Two requests of the `regulable` profile, each its own capability: `grid_allowance` (an import the participant's plan allows, with `watts`, `until` and the `id` of the heating run) and `solar_opt_out` (the load wants no sun). `request_result` answers them: the new `request` values, the optional `watts`, `trimmed` also for watts, and the reason `expired` for a rejection. *Behaviour* says what SolarSplit does with a regulable load whose own conditions fail, and that the opt-out rules over it. No new version: only new capabilities and optional fields. |
| 2027-01-01 | 1 | TankWise's domain is `tankwise_heater` from its 0.34.0 (`tankwise` before). SolarSplit 0.16.5 knows both as the same participant: the greeting, the default `profile` of the hello and the default `kind` of `urgency`. No message changes. |
