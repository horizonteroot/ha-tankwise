"""0.25: the two layers of the tank in the entities, and the upgrade."""

from __future__ import annotations

import copy
from typing import Any
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.tankwise_heater.const import DOMAIN
from custom_components.tankwise_heater.model import planning
from custom_components.tankwise_heater.model.tank import ACCURACY_BASIS, SOURCE_OUTLET

from .conftest import entry_in_new_domain, store_in_new_domain
from .test_compat_0_16 import NOW, NOW_OF, _read, _start

RELEASE = "compat_0_22_0_immersion"  # probe in the sheath, meter, outlet probe
TANK = "sensor.tankwise_tank_temperature"
ACCURACY = "sensor.tankwise_model_accuracy"
# The one sample of the real installation (17/12), as 0.24 saved it.
SAMPLE = {
    "time": "2026-12-17T19:54:05+00:00",
    "predicted_l": 157.4,
    "measured_l": 66.9,
    "error_l": 90.5,
    "exact": False,
    "top": 60.6,
}


async def _upgrade(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    tank: dict[str, Any],
) -> MockConfigEntry:
    config, saved = _read("config_entry.json", RELEASE), _read("store.json", RELEASE)
    saved = copy.deepcopy(saved)
    saved["data"]["tank"].update(tank)
    store_in_new_domain(hass_storage, saved, config["entry_id"])
    freezer.move_to(NOW_OF.get(RELEASE, NOW))
    entry = entry_in_new_domain(config)
    await _start(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def test_old_accuracy_samples_are_discarded_with_a_note(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    entity_registry_enabled_by_default: None,
    caplog: pytest.LogCaptureFixture,
) -> None:
    entry = await _upgrade(hass, hass_storage, freezer, {"accuracy": [SAMPLE]})
    coordinator = entry.runtime_data
    assert coordinator.model.accuracy_samples == []
    assert hass.states.get(ACCURACY).state == "unknown"
    assert hass.states.get(ACCURACY).attributes["samples"] == 0
    assert "1 sample(s) taken before 0.25.0 were discarded" in caplog.text

    # Saved with the new basis: said once, and what is learned next stays.
    await coordinator.async_save_now()
    stored = hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]["tank"]
    assert stored["accuracy_basis"] == ACCURACY_BASIS
    assert stored["accuracy"] == []


async def test_the_layers_are_published(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    entity_registry_enabled_by_default: None,
) -> None:
    entry = await _upgrade(hass, hass_storage, freezer, {})
    coordinator = entry.runtime_data
    # Followed from the next reading on, from the stored energy.
    freezer.tick(60)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    attributes = hass.states.get(TANK).attributes
    assert attributes["thermocline_liters"] is not None
    # 0.27: the lower layer, the same as the hot one in a tank of one layer.
    assert attributes["lower_layer_temperature"] is not None
    assert attributes["lower_layer_temperature"] <= attributes["hot_layer_temperature"]
    assert attributes["reconcile_source"] in ("none", "outlet", "sheath")

    # 68 L at 51 °C over 32 L of cold water, the top measured at the outlet.
    model = coordinator.model
    volume = coordinator.tank_params.volume_l
    mains = coordinator.tank_params.mains_temperature
    cold = 0.32 * volume
    model._outlet_margins = [11.0, 11.2, 11.4]
    model._outlet_configured = True
    model._hot = 51.0
    model._equivalent = (cold * mains + (volume - cold) * 51.0) / volume
    model._cold_liters = cold
    model._hot_source, model._hot_anchored = SOURCE_OUTLET, model._last_valid_time
    params = coordinator.tank_params
    state = model._state(model._last_valid_time, params, available=True)
    assert state.thermocline_liters == pytest.approx(cold, abs=0.1)
    assert state.hot_layer_temperature == pytest.approx(51.0)
    assert state.lower_layer_temperature == pytest.approx(mains, abs=0.1)
    assert state.reconcile_source == SOURCE_OUTLET
    assert state.profile.liters_above_comfort == pytest.approx(volume - cold, abs=0.1)


async def test_the_plan_counts_the_litres_of_the_sensor(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    entity_registry_enabled_by_default: None,
) -> None:
    """0.25.1: the layers go into the plan, which then holds the same litres."""
    entry = await _upgrade(hass, hass_storage, freezer, {})
    coordinator = entry.runtime_data
    freezer.tick(60)
    await coordinator.async_refresh()
    model = coordinator.model
    volume = coordinator.tank_params.volume_l
    mains = coordinator.tank_params.mains_temperature
    cold = 0.32 * volume
    model._outlet_margins = [11.0, 11.2, 11.4]
    model._outlet_configured = True
    model._hot = 51.0
    model._equivalent = (cold * mains + (volume - cold) * 51.0) / volume
    model._cold_liters = cold
    model._hot_source, model._hot_anchored = SOURCE_OUTLET, model._last_valid_time
    with (
        patch.object(
            planning, "build_plan_input", wraps=planning.build_plan_input
        ) as build,
        patch("custom_components.tankwise_heater.planner.build_plan_input", build),
    ):
        freezer.tick(60)
        await coordinator.async_refresh()
        await coordinator.async_replan("test")
        await hass.async_block_till_done()
    assert build.called
    passed = build.call_args.kwargs
    tank = coordinator.data.tank
    assert tank.reconcile_source == SOURCE_OUTLET
    assert passed["cold_liters"] == pytest.approx(tank.thermocline_liters)
    assert passed["cold_liters"] == pytest.approx(cold, abs=1.0)
    assert passed["usable_factor_now"] == tank.usable_factor_now
    assert passed["usable_curve_measured"] == tank.usable_curve_measured
    assert 2.9 < passed["hot_measured_hours"] <= 3.0
    plan = coordinator.planner.plan
    assert plan is not None
    assert tank.liters_available > 5
    assert plan.slots[0].useful_liters == pytest.approx(tank.liters_available, abs=2)
