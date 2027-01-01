"""The guests mode, the atypical days and the unusual demand notice."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.persistent_notification import (
    _async_get_or_create_notifications,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_capture_events,
    async_mock_service,
)

from custom_components.tankwise_heater.const import (
    CONF_APPOINTMENTS,
    CONF_ENERGY_SENSOR,
    CONF_GUESTS_LITERS_PER_PERSON,
    CONF_NOTIFY_EVENTS,
    CONF_NOTIFY_TARGETS,
    CONF_OCCUPANCY_ENTITY,
    DEFAULT_PARAMETERS,
    DOMAIN,
    EVENT_UNUSUAL_DEMAND,
    NOTICES,
    UPDATE_INTERVAL,
)
from custom_components.tankwise_heater.model.guests import extra_energy
from custom_components.tankwise_heater.model.tank import ConsumptionEvent

from .conftest import ENERGY, OCCUPANCY
from .test_demand import DEMAND_FORECAST, DEMAND_TODAY, EVENING, MORNING, NOW, _setup

GUESTS = "switch.tankwise_guests"
PEOPLE = "number.tankwise_guests_extra_people"
UNTIL = "datetime.tankwise_guests_until"
BUTTON = "button.tankwise_mark_today_atypical"
TODAY = date(2026, 11, 18)  # a Wednesday


@pytest.fixture
def extra_options() -> dict[str, Any]:
    return {}


@pytest.fixture
def entry_options(extra_options: dict[str, Any]) -> dict[str, Any]:
    return {
        **DEFAULT_PARAMETERS,
        CONF_ENERGY_SENSOR: ENERGY,
        CONF_OCCUPANCY_ENTITY: OCCUPANCY,
        CONF_APPOINTMENTS: [MORNING, EVENING],
        **extra_options,
    }


async def _switch(hass: HomeAssistant, on: bool) -> None:
    await hass.services.async_call(
        "switch",
        "turn_on" if on else "turn_off",
        {ATTR_ENTITY_ID: GUESTS},
        blocking=True,
    )
    await hass.async_block_till_done()


async def _tick(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """One more minute, and the update that goes with it."""
    freezer.tick(UPDATE_INTERVAL)
    for entry in hass.config_entries.async_entries(DOMAIN):
        await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


def _extra(entry: MockConfigEntry, people: float = 2, liters: float = 40) -> float:
    params = entry.runtime_data.tank_params
    return extra_energy(
        people, liters, params.shower_temperature, params.mains_temperature
    )


def _messages(hass: HomeAssistant) -> list[str]:
    return [
        item["message"] for item in _async_get_or_create_notifications(hass).values()
    ]


# ---------------------------------------------------------------------------
# Guests
# ---------------------------------------------------------------------------


async def test_entities_and_defaults(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=14)
    assert DEFAULT_PARAMETERS[CONF_GUESTS_LITERS_PER_PERSON] == 40
    assert hass.states.get(GUESTS).state == "off"
    assert hass.states.get(GUESTS).attributes["until"] is None
    people = hass.states.get(PEOPLE)
    assert float(people.state) == 2
    assert (people.attributes["min"], people.attributes["max"]) == (0, 10)
    assert hass.states.get(UNTIL).state == "unknown"
    assert hass.states.get(BUTTON) is not None
    for entity_id, key in (
        (GUESTS, "guests"),
        (PEOPLE, "guests_extra_people"),
        (UNTIL, "guests_until"),
        (BUTTON, "mark_today_atypical"),
    ):
        entry = entity_registry.async_get(entity_id)
        assert entry.unique_id == f"{mock_entry.entry_id}_{key}"
    today = hass.states.get(DEMAND_TODAY)
    assert today.attributes["atypical_days"] == []
    assert today.attributes["guests"] is False
    assert today.attributes["guests_extra_kwh"] == 0


async def test_guests_raise_the_forecast_and_mark_the_day(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Two extra people, 40 L each: spread as the usual day, until tomorrow."""
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=14)
    assert float(hass.states.get(DEMAND_FORECAST).state) == pytest.approx(6.6)

    await _switch(hass, True)
    extra = _extra(mock_entry)
    assert extra > 1.5
    state = hass.states.get(GUESTS)
    assert state.state == "on"
    # No end was set: 23:59 of the next day.
    assert state.attributes["until"] == "2026-11-19T23:59:00+01:00"
    assert state.attributes["extra_people"] == 2
    assert state.attributes["extra_kwh_per_day"] == pytest.approx(extra, abs=0.01)
    assert dt_util.parse_datetime(
        hass.states.get(UNTIL).state
    ) == datetime.fromisoformat("2026-11-19T23:59:00+01:00")

    today = hass.states.get(DEMAND_TODAY)
    # 10:00: the evening (2.6 of the 4.0 kWh of the day) is still to come,
    # and with it that share of the extra demand.
    assert float(today.state) == pytest.approx(2.6 + extra * 2.6 / 4.0, abs=0.01)
    assert today.attributes["guests"] is True
    assert today.attributes["guests_extra_kwh"] == pytest.approx(extra, abs=0.001)
    assert today.attributes["atypical_days"] == ["2026-11-18"]
    # The usual day of the profile is not raised: only the forecast is.
    assert today.attributes["profile_p50"] == pytest.approx(4.0)
    assert today.attributes["profile_p90"] == pytest.approx(4.0)
    # 36 h from 10:00: the rest of today and the whole of tomorrow.
    assert float(hass.states.get(DEMAND_FORECAST).state) == pytest.approx(
        6.6 + extra * 2.6 / 4.0 + extra, abs=0.01
    )

    # More people, more demand, at once.
    await hass.services.async_call(
        "number", "set_value", {ATTR_ENTITY_ID: PEOPLE, "value": 4}, blocking=True
    )
    await mock_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    today = hass.states.get(DEMAND_TODAY)
    assert today.attributes["guests_extra_kwh"] == pytest.approx(
        _extra(mock_entry, people=4), abs=0.001
    )

    await _switch(hass, False)
    assert hass.states.get(GUESTS).state == "off"
    assert hass.states.get(UNTIL).state == "unknown"
    assert float(hass.states.get(DEMAND_FORECAST).state) == pytest.approx(6.6)
    # The day had guests: it stays out of the profile.
    today = hass.states.get(DEMAND_TODAY)
    assert today.attributes["atypical_days"] == ["2026-11-18"]
    assert mock_entry.runtime_data.demand.atypical == {TODAY: "guests"}


@pytest.mark.parametrize("extra_options", [{CONF_GUESTS_LITERS_PER_PERSON: 60.0}])
async def test_litres_per_person_is_an_option(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=14)
    await _switch(hass, True)
    assert hass.states.get(DEMAND_TODAY).attributes[
        "guests_extra_kwh"
    ] == pytest.approx(_extra(mock_entry, liters=60), abs=0.001)


async def test_appointments_rise_in_proportion_up_to_a_full_tank(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=14)
    coordinator = mock_entry.runtime_data
    before = dict(coordinator.data.appointment_requirements)

    await hass.services.async_call(
        "number", "set_value", {ATTR_ENTITY_ID: PEOPLE, "value": 1}, blocking=True
    )
    await _switch(hass, True)
    # The day rises from 4.0 kWh to 4.0 + extra: so do the appointments.
    factor = 1 + _extra(mock_entry, people=1) / 4.0
    assert coordinator.data.guests_factor == pytest.approx(factor)
    assert hass.states.get(GUESTS).attributes["appointment_factor"] == pytest.approx(
        factor, abs=0.01
    )
    guests = coordinator.guests_raise
    capacity = guests.capacity_liters
    assert 60 * factor < capacity < 120 * factor
    assert guests.factor == pytest.approx(factor)
    assert guests.until == datetime.fromisoformat("2026-11-19T23:59:00+01:00")
    # What the user set is what the entities still show.
    assert [item.liters for item in coordinator.appointments] == [60, 120]
    assert float(hass.states.get("number.tankwise_morning_shower_liters").state) == 60

    # The requirement the plan and the guardian work with rises too, and an
    # appointment never asks for more than a full tank.
    after = coordinator.data.appointment_requirements
    morning, usual = after[MORNING["id"]], before[MORNING["id"]]
    assert morning.liters == pytest.approx(usual.liters * factor)
    assert morning.liters <= capacity
    assert morning.temperature > usual.temperature
    # The 120 L of the afternoon were already beyond a full tank (96 L):
    # they are not raised further, and never lowered.
    assert after[EVENING["id"]] == before[EVENING["id"]]

    await _switch(hass, False)
    assert coordinator.data.guests_factor == 1.0
    assert coordinator.data.appointment_requirements == before


SHOWER = {**MORNING, "liters": 55.0}
DINNER = {
    "id": "c9d0e1f2",
    "name": "Dinner",
    "time": "19:00",
    "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    "liters": 50.0,
    "enabled": True,
}


@pytest.mark.parametrize("extra_options", [{CONF_APPOINTMENTS: [SHOWER, DINNER]}])
async def test_only_the_appointments_before_the_end_are_raised(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Guests until Sunday 23:59: Sunday 19:00 rises, Monday 06:30 does not."""
    freezer.move_to("2026-11-21 18:47:00+01:00")  # a Saturday
    await _setup(hass, mock_entry, history=14)
    coordinator = mock_entry.runtime_data
    usual = dict(coordinator.data.appointment_requirements)
    assert usual[SHOWER["id"]].liters == 55
    assert usual[DINNER["id"]].liters == 50
    plain = coordinator.data.forecast

    await _switch(hass, True)
    until = datetime.fromisoformat("2026-11-22T23:59:00+01:00")
    assert coordinator.guests_raise.until == until
    factor = coordinator.data.guests_factor
    assert factor > 1.3
    # Saturday 18:47: tonight's dinner and Sunday's shower are with guests.
    raised = coordinator.data.appointment_requirements
    assert raised[DINNER["id"]].liters > usual[DINNER["id"]].liters
    assert raised[SHOWER["id"]].liters == pytest.approx(55 * factor)
    # The extra demand is all in the slots before the end: Sunday's whole
    # day (the 36 h from Saturday 18:47 reach Monday morning).
    extra = 0.0
    for before, slot in zip(plain.slots, coordinator.data.forecast.slots, strict=True):
        assert before.start == slot.start
        if slot.start >= until:
            assert (slot.p50, slot.p90) == pytest.approx((before.p50, before.p90))
        else:
            extra += slot.p90 - before.p90
    assert extra == pytest.approx(coordinator.data.guests_extra_kwh)
    assert any(slot.start >= until and slot.p90 > 0 for slot in plain.slots)

    freezer.move_to("2026-11-22 18:46:00+01:00")  # Sunday
    await _tick(hass, freezer)
    assert hass.states.get(GUESTS).state == "on"
    raised = coordinator.data.appointment_requirements
    # Sunday's dinner at 19:00 is before the end; Monday's shower is not.
    assert raised[DINNER["id"]].liters > usual[DINNER["id"]].liters
    assert raised[SHOWER["id"]].source == usual[SHOWER["id"]].source
    assert raised[SHOWER["id"]].liters == 55
    risk = hass.states.get("binary_sensor.tankwise_plan_at_risk")
    # Plan at risk counts Monday's shower with its usual litres too.
    assert SHOWER["name"] not in [
        item["name"] for item in risk.attributes["appointments"]
    ]
    # The guardian is given the same litres.
    assert (
        coordinator.guests_raise.factor_at(
            datetime.fromisoformat("2026-11-23T06:30:00+01:00")
        )
        == 1.0
    )

    # Still no extra demand in the slots after the end.
    usual_slots = {slot.start: slot for slot in plain.slots}
    for slot in coordinator.data.forecast.slots:
        before = usual_slots.get(slot.start)
        if before is not None and slot.start >= until:
            assert (slot.p50, slot.p90) == pytest.approx((before.p50, before.p90))

    # Switched off, nothing changes for what comes after its end.
    await _switch(hass, False)
    after = coordinator.data.appointment_requirements
    assert after[SHOWER["id"]] == raised[SHOWER["id"]]
    assert after[DINNER["id"]].liters == usual[DINNER["id"]].liters
    for slot in coordinator.data.forecast.slots:
        if slot.start >= until:
            before = usual_slots.get(slot.start)
            assert before is None or (slot.p50, slot.p90) == pytest.approx(
                (before.p50, before.p90)
            )


async def test_guests_end_by_themselves(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=14)
    await _switch(hass, True)

    freezer.move_to("2026-11-19 23:57:30+01:00")
    await _tick(hass, freezer)  # 23:58:30: still on
    assert hass.states.get(GUESTS).state == "on"
    await _tick(hass, freezer)  # 23:59:30: its end has passed
    assert hass.states.get(GUESTS).state == "off"
    assert hass.states.get(UNTIL).state == "unknown"
    assert hass.states.get(DEMAND_TODAY).attributes["guests_extra_kwh"] == 0
    await _tick(hass, freezer)
    await _tick(hass, freezer)  # 00:01 of the 20th: a usual day again
    # Both days with guests are out of the profile; the next one is not.
    assert mock_entry.runtime_data.demand.atypical == {
        TODAY: "guests",
        TODAY + timedelta(days=1): "guests",
    }


async def test_the_end_can_be_set(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=14)
    await hass.services.async_call(
        "datetime",
        "set_value",
        {ATTR_ENTITY_ID: UNTIL, "datetime": "2026-11-18T18:00:00+01:00"},
        blocking=True,
    )
    assert hass.states.get(GUESTS).state == "off"  # the end alone starts nothing
    await _switch(hass, True)
    # An end set before is kept.
    assert hass.states.get(GUESTS).attributes["until"] == "2026-11-18T18:00:00+01:00"
    # The slot of 18:00 is no longer with guests: only what comes before is,
    # and the usual day has nothing between 10:00 and 18:00.
    assert float(hass.states.get(DEMAND_FORECAST).state) == pytest.approx(6.6)

    freezer.move_to("2026-11-18 17:59:30+01:00")
    await _tick(hass, freezer)
    assert hass.states.get(GUESTS).state == "off"

    # Switched on again with that end in the past: until tomorrow night.
    await _switch(hass, True)
    assert hass.states.get(GUESTS).attributes["until"] == "2026-11-19T23:59:00+01:00"


async def test_guests_survive_a_restart(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=14)
    await _switch(hass, True)
    stored = hass_storage[f"{DOMAIN}.{mock_entry.entry_id}"]["data"]
    assert stored["guests"] == {
        "enabled": True,
        "until": "2026-11-19T23:59:00+01:00",
        "unusual_day": None,
    }
    assert stored["demand"]["atypical"] == {"2026-11-18": "guests"}

    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(GUESTS).state == "on"
    assert hass.states.get(GUESTS).attributes["until"] == "2026-11-19T23:59:00+01:00"
    today = hass.states.get(DEMAND_TODAY)
    assert today.attributes["atypical_days"] == ["2026-11-18"]
    assert today.attributes["guests_extra_kwh"] == pytest.approx(
        _extra(mock_entry), abs=0.001
    )


# ---------------------------------------------------------------------------
# Atypical days
# ---------------------------------------------------------------------------


async def _heavy_weekend(hass: HomeAssistant, entry: MockConfigEntry) -> list[date]:
    """Make two of the observed days three times a usual one."""
    demand = entry.runtime_data.demand
    days = [TODAY - timedelta(days=4), TODAY - timedelta(days=3)]
    for day in days:
        usual = demand._observations[day]
        demand._observations[day] = replace(
            usual, slots=tuple(value * 3 for value in usual.slots)
        )
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    return days


async def test_marking_past_days_recalculates_the_profile(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=14)
    days = await _heavy_weekend(hass, mock_entry)
    before = hass.states.get(DEMAND_TODAY)
    assert before.attributes["profile_p90"] > 4.5
    assert before.attributes["observed_days"] == 14
    suggested = "sensor.tankwise_morning_shower_suggested_liters"
    litres = float(hass.states.get(suggested).state)

    for day in days:
        response = await hass.services.async_call(
            DOMAIN,
            "mark_atypical_day",
            {"date": day.isoformat()},
            blocking=True,
            return_response=True,
        )
        assert response[mock_entry.entry_id]["changed"] is True
        assert response[mock_entry.entry_id]["date"] == day.isoformat()
    await hass.async_block_till_done()
    assert response[mock_entry.entry_id]["atypical_days"] == [
        day.isoformat() for day in days
    ]
    after = hass.states.get(DEMAND_TODAY)
    assert after.attributes["atypical_days"] == [day.isoformat() for day in days]
    assert after.attributes["profile_p50"] == pytest.approx(4.0)
    assert after.attributes["profile_p90"] == pytest.approx(4.0)
    assert after.attributes["observed_days"] == 12
    # The litres measured for the appointments leave those days out too.
    assert float(hass.states.get(suggested).state) < litres
    assert hass.states.get(suggested).attributes["days"] == 12
    # Nothing is thrown away, and the tank model is not touched.
    assert len(mock_entry.runtime_data.demand.all_observations) == 14

    # Marked twice changes nothing.
    response = await hass.services.async_call(
        DOMAIN,
        "mark_atypical_day",
        {"date": days[0].isoformat(), "config_entry_id": mock_entry.entry_id},
        blocking=True,
        return_response=True,
    )
    assert response[mock_entry.entry_id]["changed"] is False

    for day in days:
        await hass.services.async_call(
            DOMAIN, "unmark_atypical_day", {"date": day.isoformat()}, blocking=True
        )
    await hass.async_block_till_done()
    again = hass.states.get(DEMAND_TODAY)
    assert again.attributes["atypical_days"] == []
    assert again.attributes["profile_p90"] == before.attributes["profile_p90"]
    assert again.attributes["observed_days"] == 14


async def test_today_by_default_and_the_button(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=14)
    await hass.services.async_call(DOMAIN, "mark_atypical_day", {}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(DEMAND_TODAY).attributes["atypical_days"] == ["2026-11-18"]
    assert mock_entry.runtime_data.demand.atypical == {TODAY: "manual"}
    stored = hass_storage[f"{DOMAIN}.{mock_entry.entry_id}"]["data"]
    assert stored["demand"]["atypical"] == {"2026-11-18": "manual"}

    await hass.services.async_call(DOMAIN, "unmark_atypical_day", {}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(DEMAND_TODAY).attributes["atypical_days"] == []

    await hass.services.async_call(
        "button", "press", {ATTR_ENTITY_ID: BUTTON}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(DEMAND_TODAY).attributes["atypical_days"] == ["2026-11-18"]

    # The marks are still there after a restart.
    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(DEMAND_TODAY).attributes["atypical_days"] == ["2026-11-18"]


# ---------------------------------------------------------------------------
# Unusual demand
# ---------------------------------------------------------------------------


def _draw(hass: HomeAssistant, entry: MockConfigEntry, energy: float) -> None:
    """A draw that started ten minutes ago."""
    start = dt_util.utcnow() - timedelta(minutes=10)
    entry.runtime_data.model._consumptions.append(
        ConsumptionEvent(
            start=start,
            end=start + timedelta(minutes=8),
            energy_kwh=energy,
            start_temperature=60.0,
            min_temperature=50.0,
            while_heating=False,
            shortage=False,
        )
    )


def test_the_notice_is_off_by_default() -> None:
    assert "unusual_demand" in NOTICES
    assert DEFAULT_PARAMETERS[CONF_NOTIFY_EVENTS] == []


@pytest.mark.parametrize(
    "extra_options",
    [
        {
            CONF_NOTIFY_EVENTS: ["unusual_demand"],
            CONF_NOTIFY_TARGETS: ["notify.mobile_app_phone"],
        }
    ],
)
async def test_unusual_demand_fires_once_a_day(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """More than 20 % over the P90 of the usual day (4.0 kWh) before 20:00."""
    freezer.move_to(NOW)
    calls = async_mock_service(hass, "notify", "mobile_app_phone")
    events = async_capture_events(hass, EVENT_UNUSUAL_DEMAND)
    await _setup(hass, mock_entry, history=14)

    _draw(hass, mock_entry, 4.7)  # 17 % over: not yet
    await _tick(hass, freezer)
    assert events == []

    _draw(hass, mock_entry, 0.3)  # 5.0 kWh: 25 % over
    await _tick(hass, freezer)
    assert len(events) == 1
    assert events[0].data == {
        "entry_id": mock_entry.entry_id,
        "name": "Water heater",
        "date": "2026-11-18",
        "observed_kwh": 5.0,
        "p90_kwh": 4.0,
        "observed_liters": None,
        "p90_liters": None,
    }
    assert [call.data["message"] for call in calls] == [
        "More hot water than usual is being used today. Are there guests? "
        "Switch Guests on or mark the day as atypical."
    ]

    # Once a day, also after a restart.
    _draw(hass, mock_entry, 1.0)
    await _tick(hass, freezer)
    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    _draw(hass, mock_entry, 6.0)
    await _tick(hass, freezer)
    assert len(events) == 1
    assert len(calls) == 1


async def test_unusual_demand_event_without_the_notice(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    events = async_capture_events(hass, EVENT_UNUSUAL_DEMAND)
    await _setup(hass, mock_entry, history=14)
    _draw(hass, mock_entry, 5.0)
    await _tick(hass, freezer)
    assert len(events) == 1
    assert _messages(hass) == []  # not chosen: no notice


@pytest.mark.parametrize("case", ["guests", "atypical", "late", "learning"])
async def test_unusual_demand_is_not_reported(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    case: str,
) -> None:
    """Not with guests, on a day already marked, after 20:00 or learning."""
    freezer.move_to("2026-11-18 20:00:00+01:00" if case == "late" else NOW)
    events = async_capture_events(hass, EVENT_UNUSUAL_DEMAND)
    await _setup(hass, mock_entry, history=3 if case == "learning" else 14)
    if case == "guests":
        await _switch(hass, True)
    if case == "atypical":
        await hass.services.async_call(DOMAIN, "mark_atypical_day", {}, blocking=True)
    _draw(hass, mock_entry, 9.0)
    await _tick(hass, freezer)
    assert events == []
