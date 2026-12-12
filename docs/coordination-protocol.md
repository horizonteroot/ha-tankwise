# Coordination protocol between TankWise and SolarSplit

This document is the contract between two Home Assistant integrations that can share one
installation:

- **TankWise** (`tankwise`): hot water always covered, at the lowest cost. It is in charge
  of the water heater day and night.
- **SolarSplit** (`solarsplit`): the house's loads on the solar surplus, with as little
  grid as possible, in the order of their priorities. It only acts with solar production.

The same file is kept, byte for byte, in both repositories. A change to the protocol is
made in both at once.

## Principles

1. **Each integration is complete on its own.** Without the other one, it fulfils its
   mission as if this protocol did not exist.
2. **Detected automatically, enabled by the user.** Each integration finds out by itself
   that the other one manages the same water heater and tells the user that cooperative
   mode can be enabled. It never enables it by itself.
3. **One owner per device.** In cooperative mode only TankWise writes to the water
   heater's regulator (its power limit, its mode and its manual switch).
4. **A versioned contract.** Every message carries the protocol version it belongs to.
   Both sides use the highest version they both understand.
5. **Failure falls back to independent.** If one side fails or goes silent, the other one
   goes back to working on its own without any user action.
6. **Safeties are outside both.** The heater's own protections (the triac or relay cut,
   the thermostat, the maximum temperature) are never delegated to this protocol and keep
   working whatever either integration does.
7. **No shared code.** Neither integration imports code from the other one. They only
   exchange events on the Home Assistant bus, described here.

## Implementation phases

| Phase | Content | State |
| --- | --- | --- |
| 1 | This specification. | Done |
| 2 | Detection, hello, heartbeat, mode states and the fallback to independent. The *Cooperative mode* option and the *Coordination* sensor. No allocation or planning decision changes. | Done (SolarSplit 0.6.0, TankWise 0.17.0) |
| 3 | The data messages (water heater need, surplus forecast and reserve, solar allocation). The *Reserved surplus* sensor moves to the protocol. | Done (SolarSplit 0.7.0, TankWise 0.19.0) |
| 4 | Ownership of the regulator: in cooperative mode only TankWise writes to it. | Defined only |

Until phase 4 is implemented, each integration keeps writing what it writes in
independent mode (SolarSplit the heater's limit, TankWise its mode and manual switch).
Phase 3 only changes what they know: see *Use of the data* below.

## Detection

Each integration looks for the other one in two steps.

1. **Loaded entries.** It looks for config entries of the other domain (`solarsplit` for
   TankWise, `tankwise` for SolarSplit) that are loaded or being set up. Without one, it
   stays **independent** and sends nothing. A message whose sender entry is not a loaded
   entry of the other domain is ignored.
2. **Same water heater.** Each integration announces in its hello the entities of the
   water heater's regulator it uses:

   | Integration | Regulator entities announced |
   | --- | --- |
   | SolarSplit | For every regulable load: its *limit entity*, its *mode entity* and its *output entity*. |
   | TankWise | Its *manual mode switch*, and when set its *regulator mode entity*, *regulator output switch* and *regulator sensor*. |

   Both manage the same water heater when the two lists share an entity (the same mode or
   limit entity of the regulator), or when an entity of each list belongs to the same
   device in Home Assistant's device registry (the same regulator seen through different
   entities). Each side makes this check on its own, with its own registry.

When they do not manage the same water heater, each one stays independent: they are two
unrelated installations of the integrations.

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
| `sender` | str | Domain of the sender: `tankwise` or `solarsplit`. |
| `entry_id` | str | Config entry ID of the sender. |
| `to` | str or null | Config entry ID of the receiver; null for everyone of the other domain. |
| `sent_at` | str | Time the message was sent (ISO 8601, UTC). |
| `payload` | object | The message's own fields. |

Rules:

- A receiver ignores its own messages, messages from its own domain, messages addressed
  to another entry and message types it does not know. Unknown fields are ignored, so a
  newer sender can add fields without breaking an older receiver.
- Messages are only sent while there is a loaded entry of the other domain, so a single
  integration puts nothing on the bus.
- Times are ISO 8601 with an offset. Power is in W, energy in kWh, temperature in °C,
  prices in the currency of the price sensors per kWh, durations in s.

## Hello

Sent by both. It opens or renews a session.

| Field | Type | Meaning |
| --- | --- | --- |
| `versions` | list[int] | Every protocol version the sender understands. |
| `capabilities` | list[str] | Message types beyond hello, heartbeat and bye that the sender implements (it sends its own and understands the other side's). |
| `cooperative` | bool | The sender's *Cooperative mode* option. |
| `regulator_entities` | list[str] | The regulator entities it uses (see Detection). |
| `reply` | bool | True when it answers a hello. A reply is never answered. |

When it is sent:

- when the entry is set up (a start, a reload, an option change), if a loaded entry of
  the other domain exists;
- in answer to a hello that is not a reply (with `reply: true`, addressed to its sender);
- when a heartbeat comes from an entry without a session, or from a peer in degraded mode
  (a new hello after the silence).

**Version negotiation.** The agreed version is the highest one in both lists. Version 1 is
the first one. With no version in common, the receiver stays independent and raises a
repair issue (*incompatible coordination protocol*) until a compatible hello arrives or
the other entry goes away.

**Capabilities.** A data message is only sent if the receiver announced its capability.
Phase 2 announces none: it only implements hello, heartbeat and bye. From phase 3 both
announce the nine data messages of version 1 (each one sends its own and understands
the other side's).

## Heartbeat

Sent by both, every **60 s**, to the peer of the session.

| Field | Type | Meaning |
| --- | --- | --- |
| `seq` | int | Counter, from 1 on every setup of the entry. |
| `cooperative` | bool | The sender's *Cooperative mode* option now. |
| `maintenance` | bool | The sender is in a maintenance window (devices being updated: its readings are not learned from, the regulator may be offline). |

Without a heartbeat or a hello from the peer for **5 min**, the session is lost (see the
states). A heartbeat from a peer whose session was lost does not restore it: the receiver
answers with a new hello, and the session is restored by the reply.

## Bye

Sent by both when their entry is unloaded (a reload, a removal, disabling it). No fields.
The receiver ends the session at once instead of waiting 5 min: a cooperative session
becomes degraded, any other one is closed (independent).

## Data messages (phase 3)

All belong to version 1 and each one is its own capability (its message type): a side
only sends it once the other side announced it. They are addressed to the peer of the
session and only sent while the state is `cooperative`. "On change" means when the value
changes enough to matter, at most once a minute unless stated; a message sent "on change"
only is also sent again at least every 15 min.

Received data only counts while the state is `cooperative`. It is dropped when the state
leaves `cooperative` and on every hello (a hello opens or renews the session, so the
other side may have lost what it had): after a hello, or when a session becomes
cooperative, each side sends all its data messages again. Until a message arrives, each
side uses what it would use alone (an entity, or nothing).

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

### `urgency`: urgency

From TankWise. On change.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `level` | str | | `none`, `soon` (the plan needs the sun of the coming hours to avoid the grid) or `critical` (hot water is at risk: the heater goes first). |
| `reason` | str or null | | Why (the plan's reason code). |
| `until` | str or null | ISO 8601 | When the level is expected to drop. |

`critical` replaces the *Plan at risk* binary sensor that SolarSplit reads as the
heater's urgency entity in independent mode. It is on for the plan's own reasons
(`appointments`, `demand`, `solar_priority`); the controller's reasons (the regulator or
the probe unavailable) are not helped by the sun and do not raise it. `soon` is sent
while the plan needs the surplus to avoid buying grid energy (TankWise's high priority
power request).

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
| `now_w` | float | W | Surplus allocated to the heater now. |
| `today_kwh` | float | kWh | Surplus the heater has got today. |
| `priority` | int | | The heater's place in SolarSplit's priority walk now (1 = first). |

### `surplus_forecast`: expected and reserved surplus per hour

From SolarSplit. When its plans or the forecast change, and at least every hour.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `hours` | object | | `{local hour start: {expected_w, reserved_w}}`: the surplus SolarSplit expects at that hour (forecast less the house's base load) and the part the loads ahead of the heater take, today and tomorrow. |
| `reserved_if_not_urgent` | object | W | `{local hour start: W}`: the reserve as if the heater were not urgent (see *Reserved surplus* in SolarSplit's design). |

Replaces the *Reserved surplus* sensor that TankWise reads today.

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

## Use of the data

Phase 3 changes what each side knows in a cooperative session, not who writes to the
regulator (that is phase 4):

| Integration | Uses | Instead of (alone, or outside `cooperative`) |
| --- | --- | --- |
| SolarSplit | `urgency`: `critical` gives the heater its urgency priority; `none` and `soon` keep its normal place. | The heater's urgency entity. |
| SolarSplit | `capacity_now` with `accepts_heat`: false, the heater is saturated at once and nothing is reserved for it, so the loads behind it take the surplus without waiting the saturation time; true, it is not saturated and keeps its claim up to its limit even while it draws nothing, so a load behind that took the surplus gives it back. Only if the heater then leaves surplus really exported for the saturation time does it count as saturated, for 10 min at most before it is offered again. | Seeing it in the surplus (export while the heater draws below its limit). |
| SolarSplit | `capacity_now` without `accepts_heat` (or null), with `max_w` 0: the heater is saturated at once, once the surplus it leaves is seen. | The same. |
| SolarSplit | `heater_w` of `capacity_now`: when it is below the heater's limit, it is the most the heater is taken to draw (what is reserved for it, and what "below its limit" means). | The heater's limit. |
| TankWise | `reserved_if_not_urgent` of `surplus_forecast`: the reserve subtracted from the expected surplus. | The *Reserved surplus* sensor, if configured. |

The heater SolarSplit applies TankWise's data to is the regulable load whose regulator
entities TankWise announced (the same entity or device), or else its first regulable
load. Every other message is kept for the diagnostics; phase 4 uses them to allocate the
sun and to plan the grid heating within the power margin.

## Mode states

Each integration keeps one state for its session with the other one:

| State | Meaning |
| --- | --- |
| `independent` | No other integration on the same water heater, or no version in common. Each one works on its own. |
| `proposed` | The other one is there, manages the same water heater and understands a common version, but *Cooperative mode* is off on at least one side. Each one still works on its own; the side with the option off tells the user it can be enabled. |
| `cooperative` | Both have *Cooperative mode* on, a version is agreed and heartbeats arrive. |
| `degraded` | A cooperative session lost its peer (no heartbeat for 5 min, or a bye). It works as `independent` until the peer comes back. |

Transitions:

```text
independent --hello, same heater, common version, option off on a side--> proposed
independent --hello, same heater, common version, both options on-----> cooperative
proposed    --option on both sides (heartbeat or hello)----------------> cooperative
cooperative --option off on a side------------------------------------> proposed
proposed    --5 min without heartbeat, or bye--------------------------> independent
cooperative --5 min without heartbeat, or bye--------------------------> degraded
degraded    --hello (after the new hello it asked for)-----------------> cooperative (or proposed)
degraded    --no loaded entry of the other domain any more-------------> independent
any         --hello without a common version-----------------------------> independent + repair issue
any         --hello naming a different water heater----------------------> independent
```

The state is evaluated on every message received and every 60 s.

## Behaviour

| Situation | TankWise | SolarSplit |
| --- | --- | --- |
| Only one installed | Independent: it plans and controls the heater alone. Sends nothing. | Independent: it shares the surplus alone, the heater included as a regulable load. Sends nothing. |
| Both, cooperative on, by day | Cooperative. From phase 4 it is the only writer to the regulator: it sends its need, capacity, urgency and the value of the sun, and turns the solar allocation it receives into the regulator's limit and mode. | Cooperative. From phase 4 it does not write to the regulator: it counts the heater as a load it does not switch, allocates it sun by priority and the value of the sun, and sends the allocation, the forecast and the reserve. |
| Both, cooperative on, by night | Cooperative. It plans the grid heating as in independent mode, within the power margin SolarSplit sends. | Cooperative. Without solar production it does not act on the heater; it keeps sending the power margin, its grid fill and the solar state. |
| Both, cooperative off on a side | Proposed. Works as independent. From phase 4, with TankWise managing the heater, SolarSplit leaves the regulator to it. | Proposed. Works as independent. From phase 4 it does not write to the regulator of a heater TankWise manages, even with cooperative off: one owner per device. |
| TankWise's heartbeat lost | — | Degraded. It gives the heater's limit its maximum back and leaves the regulator in its automatic mode (from phase 4; until then it already owns the limit and keeps managing it). Works as independent. |
| SolarSplit's heartbeat lost | Degraded. It keeps going alone, planning with what it knows without the reserve and allocation from SolarSplit. | — |
| Incompatible versions | Independent and a repair issue. | Independent and a repair issue. |
| Firmware update of the regulator | Its maintenance window opens: heartbeats keep going with `maintenance: true`, the regulator's unavailability is not a failure of the peer, and the owner of the regulator does not write to it until the window ends; then it writes its value again. | The same: `maintenance: true`, no write to the regulator during the window, and the session is kept. |

In phases 2 and 3 SolarSplit keeps writing the heater's limit in every row, as in
independent mode. Phase 3 adds the data messages and their use (see *Use of the data*);
when the session is lost, each side drops the other's data and works as if it were
alone.

## User interface

- **Cooperative mode** option (off by default) in both integrations.
- When the state is `proposed` and the option is off on this side, a repair issue says
  that cooperative mode can be enabled; it disappears when it is enabled or the other
  integration goes away.
- A diagnostic **Coordination** sensor in both: the state (`independent`, `proposed`,
  `cooperative` or `degraded`), with attributes `agreed_version`, `last_heartbeat` (time
  of the last heartbeat received), `last_message` (type, sender and time of the last
  message received), `peer` (the other entry's domain and ID), `peer_cooperative` and
  `cooperative_enabled`; and `data_received`, the time each data message type last
  arrived (empty outside `cooperative`).

## Example

TankWise starts while SolarSplit is loaded, both with cooperative mode on:

```json
{"protocol": 1, "type": "hello", "sender": "tankwise", "entry_id": "01J...TW", "to": null,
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
