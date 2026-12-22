"""Health of the tank probe: outages, restarts and what they cost."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tankwise_model.probe_health import (
    NOTICE_OUTAGE,
    NOTICE_RECOVERED,
    NOTICE_RESTARTS,
    REASON_NO_DATA,
    REASON_RESTARTS,
    WEEK,
    ProbeHealth,
    ProbeNotice,
)

# The integration has been running since the morning.
START = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)


def _day(hour: int, minute: int, day: int = 19) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


def _run(
    health: ProbeHealth,
    start: datetime,
    end: datetime,
    *,
    data: bool = True,
    since: datetime | None = None,
    **kwargs,
) -> list[ProbeNotice]:
    """A sample a minute from ``start`` to ``end`` (included)."""
    notices: list[ProbeNotice] = []
    moment = start
    while moment <= end:
        notices += health.observe(
            moment,
            data=data,
            reading=moment if data else None,
            since=None if data else since,
            **kwargs,
        )
        moment += timedelta(minutes=1)
    return notices


def _running() -> ProbeHealth:
    health = ProbeHealth()
    assert _run(health, START, START + timedelta(minutes=10)) == []
    return health


def test_outage_of_19_december_is_told_once_and_then_its_end() -> None:
    """No data from 11:56 to 12:19: one notice at 12:01, the end at 12:19."""
    health = _running()
    _run(health, _day(11, 50), _day(11, 55))
    down = _run(health, _day(11, 56), _day(12, 18), data=False, since=_day(11, 56))
    # Once, when it has lasted 5 minutes, with the time of the last reading;
    # the maintenance window its own device keeps open does not hold it back.
    assert down == [ProbeNotice(NOTICE_OUTAGE, _day(11, 55))]
    assert health.reason(_day(12, 0)) is None
    assert health.reason(_day(12, 1)) == REASON_NO_DATA
    assert health.last_outage_minutes(_day(12, 18)) == 22
    back = _run(health, _day(12, 19), _day(12, 30))
    assert back == [ProbeNotice(NOTICE_RECOVERED, _day(11, 56), timedelta(minutes=23))]
    now = _day(12, 30)
    assert health.reason(now) is None
    assert health.last_reading == now
    assert health.last_outage_minutes(now) == 23
    assert health.minutes_without_data(now) == 23
    assert health.minutes_not_learned(now) == 23
    # A day later it is out of the 24 hours, and still the last outage.
    assert health.minutes_without_data(_day(12, 30, 20)) == 0
    assert health.last_outage_minutes(_day(12, 30, 20)) == 23


def test_short_outage_tells_nothing_but_is_counted() -> None:
    health = _running()
    notices = _run(health, _day(11, 0), _day(11, 3), data=False, since=_day(11, 0))
    notices += _run(health, _day(11, 4), _day(11, 10))
    assert notices == []  # no notice, so no recovery notice either
    assert health.minutes_without_data(_day(11, 10)) == 4
    assert health.last_outage_minutes(_day(11, 10)) == 4


def test_the_minutes_of_the_options_are_used() -> None:
    health = _running()
    notices = _run(
        health,
        _day(11, 0),
        _day(11, 9),
        data=False,
        since=_day(11, 0),
        outage_minutes=10,
    )
    assert notices == []
    assert health.reason(_day(11, 9), outage_minutes=10) is None
    notices = health.observe(_day(11, 10), data=False, outage_minutes=10)
    assert [item.kind for item in notices] == [NOTICE_OUTAGE]


def test_a_silent_probe_counts_from_its_last_report() -> None:
    """Available but silent: found late, the outage starts at its last report."""
    health = _running()
    _run(health, _day(11, 0), _day(11, 10))
    notices = health.observe(_day(11, 21), data=False, since=_day(11, 10))
    assert notices == [ProbeNotice(NOTICE_OUTAGE, _day(11, 10))]
    assert health.outage_since == _day(11, 10)


def test_repeated_restarts_are_told_once_a_day() -> None:
    health = _running()
    health.restart(_day(10, 0))
    health.restart(_day(13, 0))
    assert _run(health, _day(13, 0), _day(13, 5)) == []
    assert health.reason(_day(13, 5)) is None
    health.restart(_day(13, 6))
    assert _run(health, _day(13, 6), _day(13, 20)) == [
        ProbeNotice(NOTICE_RESTARTS, restarts=3)
    ]
    assert health.reason(_day(13, 20)) == REASON_RESTARTS
    # More restarts in the same 24 hours: no second notice.
    health.restart(_day(18, 0))
    assert _run(health, _day(18, 0), _day(18, 30)) == []
    # A day after the notice, with three restarts in the last 24 hours again.
    for hour in (9, 11, 13):
        health.restart(_day(hour, 30, 20))
    assert _run(health, _day(13, 30, 20), _day(13, 40, 20)) == [
        ProbeNotice(NOTICE_RESTARTS, restarts=4)
    ]
    assert health.restarts_in(_day(13, 40, 20), WEEK) == 7
    assert health.last_restart == _day(13, 30, 20)


def test_restart_limit_zero_never_tells() -> None:
    health = _running()
    for minute in range(5):
        health.restart(_day(10, minute))
    assert _run(health, _day(10, 5), _day(10, 15), restart_limit=0) == []
    assert health.reason(_day(10, 15), restart_limit=0) is None
    assert health.restarts_in(_day(10, 15), timedelta(hours=24)) == 5


def test_real_restarts_of_december() -> None:
    """16/12 17:42, 20/12 11:43, 22/12 20:35 and 20:49: never 3 in 24 hours."""
    health = ProbeHealth()
    _run(health, _day(8, 0, 16), _day(8, 10, 16))
    notices: list[ProbeNotice] = []
    for moment in (_day(17, 42, 16), _day(11, 43, 20), _day(20, 35, 22)):
        health.restart(moment)
        notices += _run(health, moment, moment + timedelta(minutes=5))
    health.restart(_day(20, 49, 22))
    now = _day(20, 50, 22)
    notices += health.observe(now, data=True)
    assert notices == []
    assert health.restarts_in(now, timedelta(hours=24)) == 2
    assert health.restarts_in(now, WEEK) == 4
    assert health.reason(now) is None
    # With the limit at 2 the evening of the 22nd is a problem.
    assert health.reason(now, restart_limit=2) == REASON_RESTARTS


def test_firmware_update_is_excused() -> None:
    """Maintenance entity on, or in its margin: no restart, no outage."""
    health = _running()
    _run(health, _day(9, 50), _day(9, 59))
    health.restart(_day(10, 1), excused=True)
    health.restart(_day(10, 2), excused=True)
    health.restart(_day(10, 3), excused=True)
    notices = _run(
        health, _day(10, 0), _day(10, 20), data=False, since=_day(10, 0), excused=True
    )
    assert notices == []
    assert health.outage_since is None
    assert health.restarts_in(_day(10, 20), WEEK) == 0
    assert health.minutes_without_data(_day(10, 20)) == 0
    assert health.minutes_not_learned(_day(10, 20)) == 0
    # Still down after the margin: the outage starts when the excuse ends.
    notices = _run(health, _day(10, 21), _day(10, 30), data=False, since=_day(10, 0))
    assert notices == [ProbeNotice(NOTICE_OUTAGE, _day(9, 59))]
    assert health.outage_since == _day(10, 20)


def test_start_of_home_assistant_is_excused() -> None:
    """Every input is unavailable for a moment after a start: not an outage."""
    health = ProbeHealth()
    start = _day(9, 0)
    assert _run(health, start, _day(9, 2), data=False, since=_day(7, 0)) == []
    assert _run(health, _day(9, 3), _day(9, 30)) == []
    assert health.outage_since is None and health.outages == []
    assert health.minutes_without_data(_day(9, 30)) == 0


def test_probe_down_since_before_a_start_is_told_after_the_grace() -> None:
    health = ProbeHealth()
    notices = _run(health, _day(9, 0), _day(9, 20), data=False, since=_day(7, 0))
    assert [item.kind for item in notices] == [NOTICE_OUTAGE]
    assert health.outage_since == _day(9, 4)  # not before this run


def test_window_of_the_probe_is_time_not_learned() -> None:
    """A restart: data all along, 10 minutes of window, nothing learned."""
    health = _running()
    _run(health, _day(17, 30), _day(17, 42))
    health.restart(_day(17, 42))
    assert _run(health, _day(17, 43), _day(17, 52), window=True) == []
    _run(health, _day(17, 53), _day(18, 30))
    now = _day(18, 30)
    assert health.minutes_without_data(now) == 0
    assert health.minutes_not_learned(now) == 10
    assert health.covers(_day(17, 45), _day(17, 50))  # a draw in the window
    assert not health.covers(_day(18, 10), _day(18, 20))


def test_counters_and_pending_notice_survive_a_restart() -> None:
    health = _running()
    health.restart(_day(10, 0))
    _run(health, _day(11, 56), _day(12, 10), data=False, since=_day(11, 56))
    restored = ProbeHealth.from_dict(health.as_dict())
    assert restored.as_dict() == health.as_dict()
    assert restored.outage_notified and restored.outage_since == _day(11, 56)
    # Home Assistant restarts at 12:12; the probe is back at 12:19. The
    # outage is not told again, and its end is.
    assert _run(restored, _day(12, 12), _day(12, 18), data=False) == []
    assert restored.observe(_day(12, 19), data=True) == [
        ProbeNotice(NOTICE_RECOVERED, _day(11, 56), timedelta(minutes=23))
    ]
    assert restored.restarts_in(_day(12, 19), WEEK) == 1
    assert restored.minutes_without_data(_day(12, 19)) == 23


def test_old_events_are_forgotten() -> None:
    health = _running()
    health.restart(_day(10, 0))
    _run(health, _day(11, 0), _day(11, 10), data=False, since=_day(11, 0))
    later = _day(12, 0, 19) + timedelta(days=8)
    health.observe(later - timedelta(minutes=1), data=True)
    health.observe(later, data=True)
    # The outage of 8 days ago ended a minute ago: only that end is recent.
    assert health.restarts == []
    assert health.not_learned == []
    assert health.last_restart is None
