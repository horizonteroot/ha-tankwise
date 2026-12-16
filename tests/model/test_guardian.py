"""Guardian of the appointments: a last check with measured data."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tankwise_model.guardian import (
    EVENT_ENDED,
    EVENT_STARTED,
    Guarded,
    Guardian,
    GuardianEnd,
)

DUE = datetime(2026, 12, 10, 5, 30, tzinfo=UTC)
LEAD = timedelta(minutes=45)
MORNING = Guarded("morning", "Morning", DUE, 55.0)


def _step(guardian: Guardian, now: datetime, liters: float | None, **changes):
    values = {
        "enabled": True,
        "lead": LEAD,
        "appointments": [MORNING],
        "available_liters": liters,
        "extra_liters": 10.0,
        "full": False,
        "can_act": True,
    }
    values.update(changes)
    return guardian.update(now, **values)


def test_nothing_before_the_lead_time() -> None:
    guardian = Guardian()
    assert _step(guardian, DUE - timedelta(minutes=46), 20.0) is None
    assert not guardian.heating


def test_starts_when_the_litres_do_not_cover_the_appointment() -> None:
    """55 L of the appointment plus 10 L of reserve and margin: 65 L."""
    guardian = Guardian()
    kind, intervention = _step(guardian, DUE - LEAD, 40.0)
    assert kind == EVENT_STARTED
    assert guardian.heating
    assert intervention.name == "Morning"
    assert intervention.due == DUE
    assert intervention.needed_liters == 65.0
    assert intervention.available_liters == 40.0
    assert guardian.last is intervention


def test_not_started_when_covered_or_almost() -> None:
    guardian = Guardian()
    assert _step(guardian, DUE - LEAD, 70.0) is None
    assert _step(guardian, DUE - LEAD, 63.5) is None  # within the dead band
    assert not guardian.heating and guardian.last is None


def test_heats_until_the_litres_are_covered() -> None:
    guardian = Guardian()
    _step(guardian, DUE - LEAD, 40.0)
    assert _step(guardian, DUE - timedelta(minutes=30), 55.0) is None
    assert guardian.heating
    kind, ended = _step(guardian, DUE - timedelta(minutes=20), 65.0)
    assert kind == EVENT_ENDED
    assert ended.end_reason is GuardianEnd.COVERED
    assert ended.end_liters == 65.0
    assert not guardian.heating
    assert guardian.last is ended
    # Covered: it does not start again for a litre.
    assert _step(guardian, DUE - timedelta(minutes=19), 64.0) is None


def test_ends_when_the_tank_is_full() -> None:
    guardian = Guardian()
    _step(guardian, DUE - LEAD, 40.0)
    _, ended = _step(guardian, DUE - timedelta(minutes=10), 60.0, full=True)
    assert ended.end_reason is GuardianEnd.FULL
    # A full tank that is still short: nothing more to do.
    assert _step(guardian, DUE - timedelta(minutes=9), 60.0, full=True) is None


def test_ends_when_the_appointment_starts() -> None:
    guardian = Guardian()
    _step(guardian, DUE - LEAD, 40.0)
    _, ended = _step(
        guardian,
        DUE,
        50.0,
        appointments=[Guarded("morning", "Morning", DUE + timedelta(days=1), 55.0)],
    )
    assert ended.end_reason is GuardianEnd.APPOINTMENT


def test_ends_when_disabled_cancelled_or_unable_to_act() -> None:
    for changes, reason in (
        ({"enabled": False}, GuardianEnd.DISABLED),
        ({"lead": timedelta(0)}, GuardianEnd.DISABLED),
        ({"can_act": False}, GuardianEnd.MODE),
        ({"appointments": []}, GuardianEnd.CANCELLED),
        ({"available_liters": None}, GuardianEnd.UNKNOWN),
    ):
        guardian = Guardian()
        _step(guardian, DUE - LEAD, 40.0)
        _, ended = _step(guardian, DUE - timedelta(minutes=30), 45.0, **changes)
        assert ended.end_reason is reason, changes


def test_never_starts_disabled_unknown_full_or_unable_to_act() -> None:
    for changes in (
        {"enabled": False},
        {"lead": timedelta(0)},
        {"can_act": False},
        {"full": True},
        {"available_liters": None},
    ):
        guardian = Guardian()
        assert _step(guardian, DUE - LEAD, 40.0, **changes) is None, changes
        assert not guardian.heating


def test_the_earliest_uncovered_appointment_is_guarded() -> None:
    evening = Guarded("evening", "Evening", DUE + timedelta(minutes=20), 100.0)
    guardian = Guardian()
    _, intervention = _step(guardian, DUE - LEAD, 60.0, appointments=[evening, MORNING])
    assert intervention.appointment_id == "morning"


def test_an_intervention_survives_a_restart() -> None:
    guardian = Guardian()
    _step(guardian, DUE - LEAD, 40.0)
    restored = Guardian.from_dict(guardian.as_dict())
    assert restored.heating
    assert restored.active == guardian.active
    # It goes on where it was: no second start, and it ends when covered.
    assert _step(restored, DUE - timedelta(minutes=30), 50.0) is None
    _, ended = _step(restored, DUE - timedelta(minutes=20), 66.0)
    assert ended.end_reason is GuardianEnd.COVERED
    again = Guardian.from_dict(restored.as_dict())
    assert not again.heating
    assert again.last == ended
    assert Guardian.from_dict({}).last is None
