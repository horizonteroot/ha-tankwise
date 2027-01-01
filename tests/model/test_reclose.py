"""Reclose margin of the thermostat, learned from the recloses observed."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.tankwise_heater.model import reclose
from custom_components.tankwise_heater.model.reclose import RecloseLearner

CUTOFF = 65.5  # learned cut-off temperature of the real heater (°C)
POWER = 1560.0
MINUTE = timedelta(minutes=1)


def _at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


def _run(
    learner: RecloseLearner,
    start: datetime,
    end: datetime,
    *,
    temperature: tuple[float, float],
    last_cutoff: datetime | None,
    power: float | None = 0.0,
    offered: bool = True,
    drawing: bool = False,
    maintenance: bool = False,
) -> list[float]:
    """One reading a minute from ``start`` to ``end``, the temperature falling."""
    learned = []
    steps = max(int((end - start) / MINUTE), 1)
    for step in range(steps + 1):
        first, last = temperature
        drop = learner.update(
            start + MINUTE * step,
            power=power,
            temperature=first + (last - first) * step / steps,
            cutoff_temperature=CUTOFF,
            last_cutoff=last_cutoff,
            offered=offered,
            drawing=drawing,
            maintenance=maintenance,
        )
        if drop is not None:
            learned.append(drop)
    return learned


def _cut_and_reclose(
    learner: RecloseLearner,
    cut: datetime,
    reclose_at: datetime,
    *,
    cut_temperature: float = 65.0,
    reclose_temperature: float = 62.5,
    offered_from: datetime | None = None,
    draw: bool = False,
    maintenance: bool = False,
) -> list[float]:
    """Heat to a cut-off, rest with the thermostat open, and heat again."""
    offered_from = cut if offered_from is None else offered_from
    before = cut - 10 * MINUTE
    _run(learner, before, cut - MINUTE, temperature=(60, 65), last_cutoff=None,
         power=POWER)  # fmt: skip
    middle = cut_temperature + (reclose_temperature - cut_temperature) / 2
    if offered_from > cut:
        _run(learner, cut, offered_from - MINUTE, last_cutoff=cut, offered=False,
             temperature=(cut_temperature, middle))  # fmt: skip
        rest = (middle, reclose_temperature)
    else:
        rest = (cut_temperature, reclose_temperature)
    if draw or maintenance:
        _run(learner, offered_from, offered_from, last_cutoff=cut, drawing=draw,
             maintenance=maintenance, temperature=(rest[0], rest[0]))  # fmt: skip
    _run(learner, offered_from, reclose_at - MINUTE, temperature=rest,
         last_cutoff=cut)  # fmt: skip
    return _run(learner, reclose_at, reclose_at + 5 * MINUTE, last_cutoff=cut,
                temperature=(reclose_temperature, reclose_temperature + 0.3),
                power=POWER)  # fmt: skip


def test_initial_margin() -> None:
    """3 °C until a reclose is observed."""
    learner = RecloseLearner()
    assert learner.margin == reclose.INITIAL_MARGIN == 3.0
    assert learner.samples == ()
    assert learner.last_reclose is None


def test_learns_from_the_two_real_recloses() -> None:
    """11 and 12 December: the thermostat closed again about 3 °C below."""
    learner = RecloseLearner()
    # 11 Dec: cut at about 65 °C before 12:30. The diverter offered the whole
    # surplus from 13:46 and the element drew again at 15:50, at 62.5 °C.
    first = _cut_and_reclose(
        learner,
        _at(11, 12, 25),
        _at(11, 15, 50),
        offered_from=_at(11, 13, 46),
        reclose_temperature=62.5,
    )
    assert first == [pytest.approx(3.0)]
    assert learner.margin == pytest.approx(3.0)
    # 12 Dec: cut at 14:05 at 64.3 °C, heating again at 14:25 at 62.0 °C, with
    # surplus on offer all along.
    second = _cut_and_reclose(
        learner,
        _at(12, 14, 5),
        _at(12, 14, 25),
        cut_temperature=64.3,
        reclose_temperature=62.0,
    )
    assert second == [pytest.approx(3.5)]
    assert learner.samples == (pytest.approx(3.0), pytest.approx(3.5))
    assert 2.5 <= learner.margin <= 3.5
    assert learner.margin == pytest.approx(3.25)
    assert learner.last_reclose == _at(12, 14, 25)
    assert learner.last_rejection is None


def test_reclose_after_a_draw_is_not_used() -> None:
    """Cold water reached the thermostat: the drop is not its own."""
    learner = RecloseLearner()
    learned = _cut_and_reclose(
        learner, _at(12, 14, 5), _at(12, 14, 25), reclose_temperature=58.0, draw=True
    )
    assert learned == []
    assert learner.samples == () and learner.margin == 3.0
    assert learner.last_rejection == reclose.REJECTED_DRAW


def test_reclose_without_heat_on_offer_is_not_used() -> None:
    """The element started when power came, not when the thermostat closed."""
    learner = RecloseLearner()
    # Nothing on offer all afternoon; the heating starts with the offer.
    learned = _cut_and_reclose(
        learner,
        _at(11, 12, 25),
        _at(11, 20, 0),
        offered_from=_at(11, 20, 0),
        reclose_temperature=60.0,
    )
    assert learned == []
    assert learner.last_rejection == reclose.REJECTED_NOT_OFFERED
    # On offer for less than the lead before it: not enough to tell either.
    learned = _cut_and_reclose(
        learner,
        _at(12, 12, 25),
        _at(12, 20, 0),
        offered_from=_at(12, 19, 57),
        reclose_temperature=60.0,
    )
    assert learned == []
    assert learner.samples == ()


def test_offer_that_stops_starts_counting_again() -> None:
    """Offered at noon, not later: the reclose in the evening says nothing."""
    learner = RecloseLearner()
    cut = _at(11, 12, 0)
    _run(learner, cut - 5 * MINUTE, cut - MINUTE, temperature=(64, 65),
         last_cutoff=None, power=POWER)  # fmt: skip
    _run(learner, cut, _at(11, 13, 0), temperature=(65, 64.6), last_cutoff=cut)
    _run(learner, _at(11, 13, 1), _at(11, 19, 0), temperature=(64.6, 61),
         last_cutoff=cut, offered=False)  # fmt: skip
    learned = _run(learner, _at(11, 19, 1), _at(11, 19, 5), temperature=(61, 61),
                   last_cutoff=cut, power=POWER)  # fmt: skip
    assert learned == []
    assert learner.last_rejection == reclose.REJECTED_NOT_OFFERED


def test_maintenance_and_unknown_readings() -> None:
    """Nothing is learned across a maintenance window or without a reading."""
    learner = RecloseLearner()
    learned = _cut_and_reclose(
        learner, _at(12, 14, 5), _at(12, 14, 25), maintenance=True
    )
    assert learned == []
    assert learner.last_rejection == reclose.REJECTED_MAINTENANCE
    # Power not known for a while: whether it heated is not known either, so
    # the offer counts from the next reading.
    cut = _at(13, 14, 5)
    _run(learner, cut - 5 * MINUTE, cut - MINUTE, temperature=(64, 65),
         last_cutoff=_at(12, 14, 5), power=POWER)  # fmt: skip
    _run(learner, cut, cut + 20 * MINUTE, temperature=(65, 64), last_cutoff=cut)
    _run(learner, cut + 21 * MINUTE, cut + 21 * MINUTE, temperature=(64, 64),
         last_cutoff=cut, power=None)  # fmt: skip
    learned = _run(learner, cut + 22 * MINUTE, cut + 23 * MINUTE,
                   temperature=(62.5, 62.5), last_cutoff=cut, power=POWER)  # fmt: skip
    assert learned == []
    assert learner.last_rejection == reclose.REJECTED_NOT_OFFERED


def test_cutoff_from_before_the_start_is_not_followed() -> None:
    """After a restart the thermostat's state is not known: no sample."""
    learner = RecloseLearner()
    cut = _at(12, 14, 5)
    _run(learner, cut + MINUTE, cut + 20 * MINUTE, temperature=(64.3, 62.0),
         last_cutoff=cut)  # fmt: skip
    learned = _run(learner, cut + 21 * MINUTE, cut + 22 * MINUTE,
                   temperature=(62, 62), last_cutoff=cut, power=POWER)  # fmt: skip
    assert learned == [] and learner.samples == ()


def test_margin_is_the_median_of_the_last_ten_within_its_bounds() -> None:
    """A robust value: one odd reclose does not move it, and it has limits."""
    learner = RecloseLearner()
    day = _at(1, 12, 0)

    def learn(drop: float, index: int) -> None:
        cut = day + timedelta(days=index)
        _cut_and_reclose(
            learner, cut, cut + timedelta(hours=1), reclose_temperature=CUTOFF - drop
        )

    for index, drop in enumerate((2.6, 2.8, 3.0, 12.0, 2.7)):
        learn(drop, index)
    assert learner.margin == pytest.approx(2.8)
    # Only the last ten count.
    for index in range(5, 15):
        learn(4.0, index)
    assert len(learner.samples) == reclose.MAX_SAMPLES
    assert learner.margin == pytest.approx(4.0)
    # Limits: 1.5 to 8 °C.
    low, high = RecloseLearner(), RecloseLearner()
    for index in range(3):
        cut = day + timedelta(days=index)
        _cut_and_reclose(low, cut, cut + timedelta(hours=1),
                         reclose_temperature=CUTOFF - 0.4)  # fmt: skip
        _cut_and_reclose(high, cut, cut + timedelta(hours=1),
                         reclose_temperature=CUTOFF - 11.0)  # fmt: skip
    assert low.margin == reclose.MIN_MARGIN == 1.5
    assert high.margin == reclose.MAX_MARGIN == 8.0
    # A reclose above the learned cut-off says nothing.
    odd = RecloseLearner()
    _cut_and_reclose(odd, day, day + timedelta(hours=1), cut_temperature=66.5,
                     reclose_temperature=65.8)  # fmt: skip
    assert odd.samples == ()
    assert odd.last_rejection == reclose.REJECTED_ABOVE_CUTOFF


def test_samples_survive_a_restart() -> None:
    """Saved and restored like the cut-off samples; a bad store is refused."""
    learner = RecloseLearner()
    _cut_and_reclose(learner, _at(11, 12, 25), _at(11, 15, 50),
                     offered_from=_at(11, 13, 46))  # fmt: skip
    _cut_and_reclose(learner, _at(12, 14, 5), _at(12, 14, 25), cut_temperature=64.3,
                     reclose_temperature=62.0)  # fmt: skip
    restored = RecloseLearner.from_dict(learner.as_dict())
    assert restored.samples == learner.samples
    assert restored.margin == learner.margin == pytest.approx(3.25)
    assert restored.last_reclose == _at(12, 14, 25)
    assert RecloseLearner.from_dict({}).margin == 3.0
    with pytest.raises(ValueError):
        RecloseLearner.from_dict({"samples": [["yesterday", "warm"]]})
    # And it keeps learning after it.
    _cut_and_reclose(restored, _at(13, 14, 5), _at(13, 14, 45),
                     reclose_temperature=62.7)  # fmt: skip
    assert len(restored.samples) == 3
    restored.reset()
    assert restored.samples == () and restored.margin == 3.0
