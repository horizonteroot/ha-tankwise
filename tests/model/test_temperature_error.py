"""The model's hot layer against the steady outlet temperature, draw by draw."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from custom_components.tankwise_heater.model.temperature_error import (
    DISCARD_ESTIMATED,
    DISCARD_MAINTENANCE,
    DISCARD_NOT_PURGED,
    DISCARD_RESTART,
    DISCARD_SHORTAGE,
    MAX_SAMPLES,
    RESTART_GRACE,
    WINDOW,
    HistoryRow,
    TemperatureErrorSample,
    TemperatureErrorTracker,
    restarts_from_history,
    sample_from_draw,
    samples_from_history,
)

# The ten large draws of 18 and 19/12 with 0.25.1 (UTC): start, litres, the
# hot layer of the model when the draw started, the steady outlet temperature
# and whether the element was heating.
SHOWERS = [
    ("2026-12-18T08:46:54+00:00", 38, 53.9, 55.2, True),
    ("2026-12-18T14:01:21+00:00", 29, 60.0, 60.1, True),
    ("2026-12-18T15:27:56+00:00", 17, 56.1, 58.9, True),
    ("2026-12-18T17:16:06+00:00", 11, 61.1, 61.5, True),
    ("2026-12-18T19:20:13+00:00", 19, 60.2, 60.3, False),
    ("2026-12-19T12:08:27+00:00", 8, 57.0, 56.0, True),
    ("2026-12-19T12:35:30+00:00", 11, 59.8, 58.5, True),
    ("2026-12-19T12:47:32+00:00", 13, 58.3, 58.4, True),
    ("2026-12-19T15:33:47+00:00", 31, 61.0, 61.0, True),
    ("2026-12-19T16:06:52+00:00", 19, 59.9, 59.7, True),
]
# The smaller draws of those two days that purged the pipe too.
SMALL = [
    ("2026-12-18T07:26:51+00:00", 3, 51.3, 54.6, False),
    ("2026-12-18T08:07:54+00:00", 6, 53.9, 55.5, False),
    ("2026-12-18T09:47:01+00:00", 2, 50.4, 49.0, True),
    ("2026-12-19T04:39:53+00:00", 3, 49.2, 54.3, False),
    ("2026-12-19T10:25:21+00:00", 2, 51.3, 50.1, True),
    ("2026-12-19T11:42:25+00:00", 4, 53.8, 52.9, True),
]
# The integration started then (0.25.1 installed, then two more restarts).
RESTARTS = [
    "2026-12-18T06:33:47+00:00",
    "2026-12-18T14:56:34+00:00",
    "2026-12-18T14:59:54+00:00",
]


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _sample(row: tuple[str, float, float, float, bool]) -> TemperatureErrorSample:
    start, liters, model, outlet, heating = row
    return TemperatureErrorSample(_time(start), liters, model, outlet, heating)


def _tracker(rows: list[tuple[str, float, float, float, bool]]):
    tracker = TemperatureErrorTracker()
    for row in rows:
        assert tracker.add(_sample(row))
    return tracker


def _row(
    row: tuple[str, float, float, float | None, bool],
    *,
    changed: str | None = None,
    **attributes: object,
) -> HistoryRow:
    """The *Last draw* sensor as recorded, 3 minutes after the last litre."""
    start, liters, model, outlet, heating = row
    return HistoryRow(
        state=start,
        attributes={
            "start_temperature": model,
            "outlet_stable_temperature": outlet,
            "liters": liters,
            "purge_liters": None if outlet is None else 2,
            "shortage": False,
            "while_heating": heating,
            "estimated": False,
            **attributes,
        },
        last_changed=_time(changed)
        if changed
        else _time(start) + timedelta(minutes=10),
    )


def test_the_ten_real_showers() -> None:
    summary = _tracker(SHOWERS).summary()
    assert summary is not None
    assert summary.samples == 10
    assert summary.error == pytest.approx(0.73, abs=0.005)  # "about 0.8 °C"
    assert summary.bias == pytest.approx(-0.23, abs=0.005)
    assert summary.max_abs_error == pytest.approx(2.8)
    assert summary.last.start == _time("2026-12-19T16:06:52+00:00")
    assert summary.last.error == pytest.approx(0.2)
    assert [item.liters for item in summary.listed] == [row[1] for row in SHOWERS]


def test_draws_while_heating_are_samples() -> None:
    summary = _tracker(SHOWERS).summary()
    assert summary is not None
    assert sum(item.while_heating for item in summary.listed) == 9


def test_no_summary_without_samples() -> None:
    assert TemperatureErrorTracker().summary() is None


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"outlet_stable_temperature": None}, DISCARD_NOT_PURGED),
        ({"shortage": True}, DISCARD_SHORTAGE),
        ({"estimated": True}, DISCARD_ESTIMATED),
        ({"maintenance": True}, DISCARD_MAINTENANCE),
    ],
)
def test_draws_that_are_not_samples(changes: dict, reason: str) -> None:
    draw = {
        "start": _time("2026-12-19T16:06:52+00:00"),
        "start_temperature": 59.9,
        "outlet_stable_temperature": 59.7,
        "liters": 19.0,
        "while_heating": True,
    }
    sample, why = sample_from_draw(**draw)
    assert sample is not None and why is None
    assert sample.error == pytest.approx(0.2)
    assert sample_from_draw(**{**draw, **changes}) == (None, reason)


def test_a_draw_right_after_a_start_is_not_a_sample() -> None:
    start = _time("2026-12-19T16:06:52+00:00")
    draw = {
        "start": start,
        "start_temperature": 59.9,
        "outlet_stable_temperature": 59.7,
        "liters": 19.0,
    }
    just_before = start - RESTART_GRACE + timedelta(seconds=1)
    assert sample_from_draw(**draw, restarts=[just_before]) == (None, DISCARD_RESTART)
    # Past the first minutes, or with the start after the draw began: used.
    assert sample_from_draw(**draw, restarts=[start - RESTART_GRACE])[0] is not None
    assert (
        sample_from_draw(**draw, restarts=[start + timedelta(minutes=1)])[0] is not None
    )


def test_the_same_draw_is_kept_once() -> None:
    tracker = _tracker(SHOWERS)
    last = _sample(SHOWERS[-1])
    # The recorded state keeps the seconds only; the model has the instant.
    again = TemperatureErrorSample(
        last.start + timedelta(milliseconds=487), 19.0, 59.9, 59.7, True
    )
    assert not tracker.add(again)
    assert len(tracker.samples) == 10


def test_the_error_is_of_the_last_twenty_draws() -> None:
    tracker = TemperatureErrorTracker()
    first = _time("2026-12-01T08:00:00+00:00")
    for index in range(MAX_SAMPLES + 5):
        # The old draws were 5 °C off, the last twenty 1 °C.
        error = 5.0 if index < MAX_SAMPLES + 5 - WINDOW else 1.0
        tracker.add(
            TemperatureErrorSample(
                first + timedelta(hours=index), 20.0, 55.0 + error, 55.0
            )
        )
    assert len(tracker.samples) == MAX_SAMPLES
    summary = tracker.summary()
    assert summary is not None
    assert summary.samples == WINDOW
    assert summary.error == pytest.approx(1.0)
    assert summary.bias == pytest.approx(1.0)
    assert len(summary.listed) == 10


def test_small_draws_are_left_out_by_the_minimum_litres() -> None:
    tracker = _tracker(SHOWERS + SMALL)
    everything = tracker.summary()
    assert everything is not None and everything.samples == 16
    assert everything.error == pytest.approx(1.3, abs=0.005)
    assert everything.max_abs_error == pytest.approx(5.1)
    # The default of the option (3 L) leaves the two draws of 2 L out.
    default = tracker.summary(3.0)
    assert default is not None and default.samples == 14
    assert default.error == pytest.approx(1.3, abs=0.005)
    assert default.bias == pytest.approx(-0.81, abs=0.005)
    # Showers only.
    showers = tracker.summary(8.0)
    assert showers is not None and showers.samples == 10
    assert showers.error == pytest.approx(0.73, abs=0.005)
    assert tracker.summary(50.0) is None


def test_the_tracker_survives_a_restart() -> None:
    tracker = _tracker(SHOWERS)
    tracker.last_seen = _time("2026-12-19T16:06:52.487000+00:00")
    tracker.history_imported = True
    restored = TemperatureErrorTracker.from_dict(tracker.as_dict())
    assert restored.samples == tracker.samples
    assert restored.last_seen == tracker.last_seen
    assert restored.history_imported
    assert restored.summary() == tracker.summary()
    assert not TemperatureErrorTracker.from_dict({}).history_imported
    with pytest.raises(ValueError, match="invalid temperature error data"):
        TemperatureErrorTracker.from_dict({"samples": [{"start": "yesterday"}]})


def test_a_new_water_heater_forgets_the_samples() -> None:
    tracker = _tracker(SHOWERS)
    tracker.reset()
    assert tracker.samples == []
    assert tracker.history_imported  # the old tank's history is not read again


def _history() -> list[HistoryRow]:
    """The recorded sensor of 18 and 19/12, with its restarts."""
    draws = sorted(SHOWERS + SMALL)
    rows = [_row(row) for row in draws]
    # Taps of 1 L that never purged the pipe, and a draw with the model of
    # 0.25.0, before 0.25.1 was installed.
    rows.append(_row(("2026-12-18T16:31:02+00:00", 1, 58.0, None, True)))
    rows.append(_row(("2026-12-19T15:05:45+00:00", 1, 61.2, None, False)))
    before = ("2026-12-18T06:13:45+00:00", 18, 60.6, 56.9, False)
    rows.append(_row(before))
    # Each start writes the last draw again, with a new time of change.
    rows.append(_row(before, changed=RESTARTS[0]))
    shower = SHOWERS[1]
    rows.append(_row(shower, changed=RESTARTS[1]))
    rows.append(_row(shower, changed=RESTARTS[2]))
    return rows


def test_restarts_are_read_from_the_recorded_sensor() -> None:
    assert restarts_from_history(_history()) == [_time(item) for item in RESTARTS]


def test_an_attribute_update_is_not_a_restart() -> None:
    first = _row(SHOWERS[0])
    updated = HistoryRow(
        first.state, {**first.attributes, "reconciled": True}, first.last_changed
    )
    assert restarts_from_history([first, updated]) == []
    back = _row(SHOWERS[0], changed="2026-12-18T12:00:00+00:00")
    gone = HistoryRow("unavailable", {}, _time("2026-12-18T11:59:00+00:00"))
    assert restarts_from_history([first, gone, back]) == [back.last_changed]


def test_samples_from_the_recorded_history() -> None:
    since = _time(RESTARTS[0])  # 0.25.1 running
    samples = samples_from_history(_history(), since=since)
    assert [item.start for item in samples] == [
        _time(row[0]) for row in sorted(SHOWERS + SMALL)
    ]
    tracker = TemperatureErrorTracker()
    for sample in samples:
        tracker.add(sample)
    showers = tracker.summary(8.0)
    assert showers is not None and showers.samples == 10
    assert showers.error == pytest.approx(0.73, abs=0.005)
    assert showers.bias == pytest.approx(-0.23, abs=0.005)
    assert showers.max_abs_error == pytest.approx(2.8)


def test_history_filters() -> None:
    since = _time("2026-12-18T00:00:00+00:00")
    shower = SHOWERS[4]
    assert len(samples_from_history([_row(shower)], since=since)) == 1
    for changes in ({"shortage": True}, {"estimated": True}):
        assert samples_from_history([_row(shower, **changes)], since=since) == []
    assert (
        samples_from_history(
            [_row(shower, outlet_stable_temperature=None)], since=since
        )
        == []
    )
    # A draw that started minutes after a start of the integration.
    restart = _time(shower[0]) - timedelta(minutes=4)
    previous = _row(SHOWERS[3])
    rows = [previous, _row(SHOWERS[3], changed=restart.isoformat()), _row(shower)]
    assert [item.start for item in samples_from_history(rows, since=since)] == [
        _time(SHOWERS[3][0])
    ]
    # States that are not a draw, and the last attributes of a draw win.
    odd = [
        HistoryRow("unknown", {}, since),
        HistoryRow("not a date", {}, since),
        _row(shower, outlet_stable_temperature=50.0),
        _row(shower, changed="2026-12-18T19:45:00+00:00"),
    ]
    assert [item.outlet for item in samples_from_history(odd, since=since)] == [60.3]


def test_the_module_is_pure() -> None:
    from pathlib import Path

    import custom_components.tankwise_heater.model.temperature_error as module

    source = Path(module.__file__).read_text()
    assert "homeassistant" not in source.replace("Home Assistant", "")
