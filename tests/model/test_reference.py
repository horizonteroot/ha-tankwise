"""Reference thermostat: the same heater left alone, and the saving against it."""

from __future__ import annotations

from datetime import datetime, timedelta
import time as clock
from zoneinfo import ZoneInfo

import pytest
from tankwise_model.reference import (
    WATER_KWH_PER_L_K,
    Reference,
    ReferenceHeater,
)

TZ = ZoneInfo("Europe/Berlin")
START = datetime(2026, 3, 23, 0, 0, tzinfo=TZ)  # a Monday
MINUTE = timedelta(minutes=1)
VOLUME = 100.0
TANK = {
    "volume_l": VOLUME,
    "power_w": 1500.0,
    "ua_w_per_k": 1.0,
    "ambient": 20.0,
    "setpoint": 60.0,
    "hysteresis": 5.0,
}


def _run(
    reference: Reference,
    start: datetime,
    minutes: int,
    *,
    buy: float | dict[int, float] = 0.20,
    real_w: float | dict[int, float] = 0.0,
    draws: list[tuple[datetime, float]] | None = None,
    surplus_w: float | None = None,
    surplus_value: float = 0.05,
    away: bool = False,
    step: int = 1,
    **changes: float,
) -> datetime:
    """Feed ``minutes`` of samples; prices and real power may go by hour."""
    now = start
    for _ in range(0, minutes, step):
        now += MINUTE * step
        hour = now.astimezone(TZ).hour
        price = buy[hour] if isinstance(buy, dict) else buy
        power = real_w.get(hour, 0.0) if isinstance(real_w, dict) else real_w
        energy = power / 1000 * step / 60
        reference.update(
            now,
            **{**TANK, **changes},
            mains=15.0,
            minimum=38.0,
            real_kwh=energy,
            real_cost=energy * price,
            draws=[item for item in draws or [] if item[0] <= now],
            buy_price=price,
            surplus_value=surplus_value,
            surplus_w=surplus_w,
            away=away,
        )
    return now


def _shower(day: datetime, hour: int, minute: int = 0, kwh: float = 1.5) -> tuple:
    return (day.replace(hour=hour, minute=minute), kwh)


# ---------------------------------------------------------------------------
# The tank
# ---------------------------------------------------------------------------


def test_energy_balance_of_a_day() -> None:
    heater = ReferenceHeater(60.0)
    before = heater.stored_kwh(VOLUME, 15.0)
    element = delivered = losses = 0.0
    for minute in range(24 * 60):
        if minute in (7 * 60, 19 * 60, 19 * 60 + 30):
            rest = heater.draw(2.0, volume_l=VOLUME, mains=15.0, minimum=38.0)
            delivered += 2.0 - rest
        losses += sum(
            TANK["ua_w_per_k"] / len(heater.layers) * (value - 20.0)
            for value in heater.layers
        ) * (1 / 60 / 1000)
        element += heater.step(60.0, **TANK)
    after = heater.stored_kwh(VOLUME, 15.0)
    assert delivered == pytest.approx(6.0)
    # What went in is what came out, was lost or stayed (the losses are
    # taken at the start of each minute: a small error of their own).
    assert element == pytest.approx(after - before + delivered + losses, abs=0.02)
    assert 6.5 < element < 8.0


def test_hysteresis() -> None:
    heater = ReferenceHeater(60.0)
    minutes_off = 0
    while heater.step(60.0, **TANK) == 0:
        minutes_off += 1
        assert minutes_off < 24 * 60
    # It waited for the whole hysteresis: about five kelvin of losses.
    assert heater.heating
    assert 54.5 < heater.sensor < 55.5
    assert minutes_off > 5 * 60
    minutes_on = 1
    while heater.heating:
        heater.step(60.0, **TANK)
        minutes_on += 1
    assert 59.9 <= heater.sensor < 60.5
    assert 15 < minutes_on < 40  # ~0.6 kWh at 1.5 kW
    # Never far above the setpoint.
    assert max(heater.layers) < 61.0


def test_a_draw_is_plug_flow_and_switches_the_element_on() -> None:
    heater = ReferenceHeater(60.0)
    # 40 litres of water at 60 °C.
    energy = 40 * WATER_KWH_PER_L_K * 45
    assert heater.draw(energy, volume_l=VOLUME, mains=15.0, minimum=38.0) == 0
    assert heater.layers[-1] == pytest.approx(60.0)
    assert heater.layers[0] == pytest.approx(15.0)
    assert heater.mean == pytest.approx(60.0 - 0.4 * 45)
    heater.step(60.0, **TANK)
    assert heater.heating
    # Heat rises: never a layer warmer than the one above.
    for _ in range(30):
        heater.step(60.0, **TANK)
        assert all(
            low <= high + 1e-9
            for low, high in zip(heater.layers, heater.layers[1:], strict=False)
        )


def test_a_draw_larger_than_the_tank_is_not_served_whole() -> None:
    heater = ReferenceHeater(60.0)
    whole = VOLUME * WATER_KWH_PER_L_K * 45
    rest = heater.draw(whole * 1.5, volume_l=VOLUME, mains=15.0, minimum=38.0)
    # About one tank is served (a little is lost mixing at the front).
    assert whole * 0.4 < rest < whole * 0.75
    assert heater.layers[-1] < 38.0


def test_the_number_of_layers_matters_little() -> None:
    day = START
    draws = [
        _shower(day + timedelta(days=offset), hour, minute, kwh)
        for offset in range(7)
        for hour, minute, kwh in (
            (7, 0, 1.2),
            (19, 0, 2.0),
            (19, 40, 2.0),
            (21, 0, 0.6),
        )
    ]
    results = {}
    for layers in (20, 50):
        reference = Reference(TZ, layers=layers)
        started = clock.perf_counter()
        _run(reference, START, 7 * 24 * 60, draws=draws)
        per_minute = (clock.perf_counter() - started) / (7 * 24 * 60)
        results[layers] = reference.total
        # Negligible next to the minute it runs in.
        assert per_minute < 0.002
    coarse, fine = results[20], results[50]
    assert coarse.reference_kwh == pytest.approx(fine.reference_kwh, rel=0.03)
    assert coarse.reference_cost == pytest.approx(fine.reference_cost, rel=0.03)
    assert coarse.unserved_kwh == pytest.approx(fine.unserved_kwh, abs=0.5)


# ---------------------------------------------------------------------------
# The comparison
# ---------------------------------------------------------------------------

DEAR_EVENING = {hour: (0.35 if 18 <= hour < 23 else 0.10) for hour in range(24)}


def test_the_sign_of_the_saving() -> None:
    """The same energy bought in the cheap hours saves; in the dear ones it costs."""
    draws = [_shower(START, 19), _shower(START, 19, 30)]

    def saving(real_hours: tuple[int, int]) -> tuple[float, Reference]:
        reference = Reference(TZ)
        _run(reference, START, 60)  # the first sample and a quiet hour
        probe = Reference(TZ)
        _run(probe, START, 24 * 60, buy=DEAR_EVENING, draws=draws)
        # The real heater takes the same energy, in two hours of its own.
        power = probe.total.reference_kwh / 2 * 1000
        reference = Reference(TZ)
        _run(
            reference,
            START,
            24 * 60,
            buy=DEAR_EVENING,
            draws=draws,
            real_w={real_hours[0]: power, real_hours[1]: power},
        )
        total = reference.total
        assert total.real_kwh == pytest.approx(total.reference_kwh, rel=0.01)
        return total.savings, reference

    cheap, reference = saving((3, 4))
    assert cheap > 0.3
    assert reference.total.percentage > 30
    dear, reference = saving((19, 20))
    assert dear < 0
    # The thermostat heats right after the showers, in the dear hours.
    assert reference.total.reference_cost > 0.8


def test_the_surplus_is_valued_as_surplus_only_for_what_it_covers() -> None:
    draws = [_shower(START, 12)]
    costs = {}
    for name, surplus_w in (("none", None), ("half", 750.0), ("all", 3000.0)):
        reference = Reference(TZ)
        _run(reference, START, 24 * 60, draws=draws, surplus_w=surplus_w)
        costs[name] = reference.total
    kwh = costs["none"].reference_kwh
    # No export sensor: everything is bought.
    assert costs["none"].reference_cost == pytest.approx(kwh * 0.20)
    assert costs["all"].reference_cost == pytest.approx(kwh * 0.05)
    assert costs["half"].reference_cost == pytest.approx(kwh * (0.20 + 0.05) / 2)


def test_starts_full_and_the_first_fill_is_free() -> None:
    reference = Reference(TZ)
    now = _run(reference, START, 3 * 60)
    assert reference.total.since == START + MINUTE
    assert reference.total.reference_kwh == 0
    assert reference.heater.mean > 58.0
    # Draws before the first sample are before the comparison.
    reference = Reference(TZ)
    _run(reference, now, 60, draws=[(now - timedelta(hours=1), 3.0)])
    assert reference.heater.mean > 59.0


def test_day_and_month_change() -> None:
    reference = Reference(TZ)
    start = datetime(2026, 3, 30, 12, 0, tzinfo=TZ)
    draws = [
        _shower(start + timedelta(days=offset), 19) for offset in range(3)
    ]  # 30 and 31 March, 1 April
    now = _run(reference, start, 12 * 60 - 1, draws=draws, real_w=100.0)
    today, month, total = reference.current(now)
    first_day = today.reference_kwh
    assert first_day > 1.0
    assert today.since == month.since == total.since == start + MINUTE

    now = _run(reference, now, 24 * 60, draws=draws, real_w=100.0)  # 31 March
    today, month, total = reference.current(now)
    assert today.since.astimezone(TZ).day == 31
    assert month.reference_kwh == pytest.approx(first_day + today.reference_kwh)
    assert today.real_kwh == pytest.approx(2.4, abs=0.01)

    now = _run(reference, now, 24 * 60, draws=draws, real_w=100.0)  # 1 April
    today, month, total = reference.current(now)
    assert month.since.astimezone(TZ).month == 4
    assert month.reference_kwh == pytest.approx(today.reference_kwh)
    assert total.reference_kwh > month.reference_kwh + first_day
    assert total.real_kwh == pytest.approx(0.1 * 60, abs=0.01)
    # Both sides of a period always start together.
    assert month.real_kwh == pytest.approx(today.real_kwh)


def test_a_restart_keeps_everything() -> None:
    draws = [_shower(START, 7), _shower(START, 19)]
    whole = Reference(TZ)
    _run(whole, START, 24 * 60, draws=draws, real_w=200.0)

    first = Reference(TZ)
    now = _run(first, START, 10 * 60, draws=draws, real_w=200.0)
    second = Reference.from_dict(first.as_dict(), TZ)
    assert second.as_dict() == first.as_dict()
    _run(second, now, 14 * 60, draws=draws, real_w=200.0)
    assert second.total.reference_kwh == pytest.approx(
        whole.total.reference_kwh, abs=0.01
    )
    assert second.total.real_kwh == pytest.approx(whole.total.real_kwh)
    # The shower of the morning is not taken twice.
    assert second.total.reference_kwh < 4.5


def _stall(real_kwh: float) -> tuple[Reference, dict, float]:
    """An hour of samples, then none for two hours with a shower in them."""
    reference = Reference(TZ)
    now = _run(reference, START, 60)
    before, mean = reference.total.as_dict(), reference.heater.mean
    shower = (now + 30 * MINUTE, 2.5)
    # The sample after the stall brings all the meter counted meanwhile;
    # the next one must not take the shower again.
    for step, energy in ((120 * MINUTE, real_kwh), (MINUTE, 0.0)):
        now += step
        reference.update(
            now,
            **TANK,
            mains=15.0,
            minimum=38.0,
            real_kwh=energy,
            real_cost=energy * 0.20,
            draws=[shower],
            buy_price=0.20,
            surplus_value=0.05,
            surplus_w=None,
            away=False,
        )
    return reference, before, mean


@pytest.mark.parametrize("real_kwh", [2.0, 0.0])
def test_a_stall_counts_both_sides(real_kwh: float) -> None:
    """Two hours without samples and no restart, whatever the real heater took."""
    reference, before, mean = _stall(real_kwh)
    total = reference.total
    assert total.gap_minutes == pytest.approx(120)
    assert total.real_kwh - before["real_kwh"] == pytest.approx(real_kwh)
    assert total.real_cost - before["real_cost"] == pytest.approx(real_kwh * 0.20)
    # The reference tank lived the two hours: the shower once, its losses
    # and the thermostat, at the price of the real energy of the stretch.
    taken = total.reference_kwh - before["reference_kwh"]
    assert total.unserved_kwh == 0
    assert len(reference.taken) == 1
    stored = VOLUME * WATER_KWH_PER_L_K * (reference.heater.mean - mean)
    loss = taken - 2.5 - stored
    # Two hours of losses, of a tank cooler than full after the shower.
    full = TANK["ua_w_per_k"] * (mean - TANK["ambient"]) * 2 / 1000
    assert 0.6 * full < loss < full
    # Never more than the element gives after the shower (91 minutes, with
    # the sample that follows the stall).
    assert 1.0 < taken <= TANK["power_w"] / 1000 * 91 / 60 + 1e-9
    assert total.reference_cost - before["reference_cost"] == pytest.approx(
        taken * 0.20
    )


def test_a_stall_while_away_counts_nothing() -> None:
    reference = Reference(TZ)
    now = _run(reference, START, 60)
    before, layers = reference.total.as_dict(), list(reference.heater.layers)
    _run(reference, now + timedelta(hours=2) - MINUTE, 1, real_w=1000.0, away=True)
    assert reference.total.as_dict() == before
    assert reference.heater.layers == layers


def test_a_restart_invents_nothing() -> None:
    reference = Reference(TZ)
    now = _run(reference, START, 60)
    layers = list(reference.heater.layers)
    reference = Reference.from_dict(reference.as_dict(), TZ)
    # Six hours off, and a draw inferred across them.
    later = now + timedelta(hours=6)
    _run(reference, later - MINUTE, 1, draws=[(now + MINUTE, 1.0)], real_w=0.0)
    total = reference.total
    assert total.gap_minutes == pytest.approx(360)
    assert total.reference_kwh == 0
    # The tank only gave the draw: no losses, no heating made up.
    assert reference.heater.mean < sum(layers) / len(layers)
    assert reference.heater.layers[-1] == pytest.approx(layers[-1], abs=0.001)
    _run(reference, later, 60)
    assert reference.total.gap_minutes == pytest.approx(360)


def test_a_probe_outage_treats_both_sides_alike() -> None:
    """The tank probe is out for four hours; the samples keep coming.

    The meters still read, so it is not a gap: the real heater is counted
    and the reference tank goes on (losses, thermostat) minute by minute.
    The draw of those hours is only known once the probe is back, with its
    start inside them: it is taken then, not lost.
    """
    reference = Reference(TZ)
    now = _run(reference, START, 60)
    before, mean = reference.total.as_dict(), reference.heater.mean
    assert before["reference_kwh"] == 0  # full, resting

    # The outage: the real heater takes 1 kWh in its first hour.
    outage = now
    now = _run(reference, outage, 60, real_w=1000.0, buy=0.25)
    now = _run(reference, now, 180, buy=0.25)
    during = reference.total
    assert during.gap_minutes == 0
    assert during.real_kwh - before["real_kwh"] == pytest.approx(1.0)
    assert during.real_cost - before["real_cost"] == pytest.approx(0.25)
    # The reference tank was not left as it was: it lost heat meanwhile.
    loss = TANK["ua_w_per_k"] * (mean - TANK["ambient"]) * 4 / 1000
    stored = VOLUME * WATER_KWH_PER_L_K * (mean - reference.heater.mean)
    assert stored == pytest.approx(loss, rel=0.05)

    # The probe is back: the model rebuilds the draw of the outage.
    rebuilt = [(outage + 90 * MINUTE, 2.0)]
    _run(reference, now, 180, draws=rebuilt, buy=0.25)
    after = reference.total
    assert after.gap_minutes == 0
    assert after.unserved_kwh == 0
    assert outage + 90 * MINUTE in reference.taken
    # The thermostat made up for the draw: it was not lost.
    assert after.reference_kwh > 2.0
    assert after.reference_cost == pytest.approx(after.reference_kwh * 0.25)
    # And the real side counted nothing but what the heater took.
    assert after.real_kwh - before["real_kwh"] == pytest.approx(1.0)


def test_away_both_sides_stand_still() -> None:
    reference = Reference(TZ)
    now = _run(reference, START, 60)
    before = reference.as_dict()
    away_draw = (now + timedelta(hours=2), 2.0)
    now = _run(reference, now, 24 * 60, away=True, real_w=500.0, draws=[away_draw])
    assert reference.total.as_dict() == before["total"]
    assert reference.heater.as_dict() == before["heater"]
    # Back home: it goes on from where it was, and the draw is not taken.
    _run(reference, now, 60, draws=[away_draw])
    assert reference.total.gap_minutes == 0
    assert reference.heater.mean > 58.0
    assert reference.total.unserved_kwh == 0


def test_unserved_water_is_counted() -> None:
    reference = Reference(TZ)
    now = _run(reference, START, 10)
    _run(reference, now, 10, draws=[(now + MINUTE, 8.0)])
    assert reference.total.unserved_kwh > 2.0


def test_an_invalid_state_is_refused() -> None:
    with pytest.raises(ValueError):
        Reference.from_dict({"heater": {"layers": [60.0]}}, TZ)
    with pytest.raises(ValueError):
        Reference.from_dict({"month": [2026]}, TZ)
    # Nothing stored (an older version): it starts now.
    assert Reference.from_dict({}, TZ).heater is None
