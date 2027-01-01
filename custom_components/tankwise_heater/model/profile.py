"""Temperature profile of a stratified tank and the useful litres it holds.

A stratified tank is hot at the top and cold at the bottom. Its total energy
gives the mean temperature; the water leaving it (the outlet probe, or the
model's hot layer) gives the top. Between them the profile is taken as
linear: from the top temperature down to the mains water over the depth the
energy allows, and mains water below it; or, when the energy is too much for
that, linear from the top down to a warmer bottom. A mixed tank (top equal to
the mean) is uniform.

Only the layers hotter than a threshold are useful: the shower temperature
plus a margin for the pipe (a layer below it cannot give a shower at it).
Each litre of them gives ``(T - T_mains) / (T_shower - T_mains)`` litres at
the shower temperature (mixed with cold water). With the whole tank above the
threshold that is ``V * (T_mean - T_mains) / (T_shower - T_mains)``, the
litres of a full tank as before; a tepid tank holds little or nothing.

At rest the hot layer mixes with the water below it (conduction and slow
convection across the thermocline): its excess over the mean decays with
``TOP_MIXING_TAU``. On 1-2/12 a top at 49-54 °C over a 34 °C mean (after the
evening showers) gave 38-39 °C the next morning, 7.4 hours later: about 6 to
8 hours; the shorter one is the initial value (the safer side), then it is
learned from the outlet across quiet stretches (``TankModel.mixing_tau_hours``).

Right after a draw the tank is not a slope but a step: the cold water that
came in lies at the bottom and the hot water above it is as hot as before
(plug flow). When the litres drawn are counted (a hot water meter) the model
keeps that cold layer, and the functions ``layered_*`` work on the two
layers: a cold one of so many litres at its own temperature, and the hot one
above it. The linear profile stays for a tank whose cold layer is not known.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import math

TOP_MIXING_TAU = timedelta(hours=6)

# Published profile: one layer for about this many litres, within limits (a
# 50 L tank has 5 layers, a 100 L one 10, a 150 L one 15).
LAYER_LITERS = 10.0
MIN_LAYERS = 4
MAX_LAYERS = 30


def relaxed_top(
    mean: float, top: float, hours: float, tau_hours: float | None = None
) -> float:
    """Return the top temperature after ``hours`` of rest (mixing only).

    ``tau_hours``: the learned time constant (``TOP_MIXING_TAU`` without it).
    """
    if top <= mean or hours <= 0:
        return max(top, mean)
    tau = tau_hours or TOP_MIXING_TAU.total_seconds() / 3600
    return mean + (top - mean) * math.exp(-hours / tau)


def useful_liters(
    volume_l: float,
    mean: float,
    top: float,
    mains: float,
    threshold: float,
    shower: float,
) -> float:
    """Litres at the shower temperature held by the layers above ``threshold``.

    ``mean`` is the temperature of the energy (above the mains water), ``top``
    the temperature of the water at the top. No mixing loss is applied here
    (that is ``k_use``).
    """
    span = shower - mains
    if span <= 0 or volume_l <= 0 or mean <= mains:
        return 0.0
    top = max(top, mean)
    if top - mean < 1e-6:
        # Uniform: all of it or nothing.
        if mean <= threshold:
            return 0.0
        return volume_l * (mean - mains) / span
    depth, bottom = _linear_part(mean, top, mains)
    if top <= threshold:
        return 0.0
    # Share of the volume above the threshold, from the top down.
    share = depth if bottom >= threshold else depth * (top - threshold) / (top - bottom)
    lowest = top - (top - bottom) * share / depth
    average = (top + lowest) / 2
    return volume_l * share * (average - mains) / span


def _linear_part(mean: float, top: float, mains: float) -> tuple[float, float]:
    """Depth (share of the volume) of the linear part, and its bottom.

    For a profile that is not uniform: ``top`` above ``mean`` above ``mains``.
    """
    depth = 2 * (mean - mains) / (top - mains)
    if depth <= 1:
        return depth, mains
    return 1.0, 2 * mean - top


@dataclass(frozen=True, slots=True)
class Layer:
    """A horizontal slice of the tank: its volume and its mean temperature."""

    volume_l: float
    temperature: float


@dataclass(frozen=True, slots=True)
class TankProfile:
    """The temperature profile of the tank, in layers from the bottom up."""

    layers: tuple[Layer, ...]
    volume_l: float
    # Uniform at the mean temperature: a mixed tank, or a top that is unknown.
    uniform: bool
    comfort_temperature: float
    # Litres of the tank at or above the comfort temperature, and the height
    # of that boundary from the bottom (0: all of it above, 1: all below).
    liters_above_comfort: float
    comfort_boundary_height: float

    def energy_kwh(self, mains: float, kwh_per_liter_kelvin: float) -> float:
        """Energy of the layers above the mains water."""
        return sum(
            layer.volume_l * (layer.temperature - mains) * kwh_per_liter_kelvin
            for layer in self.layers
        )


def layer_count(volume_l: float) -> int:
    """Number of layers of the published profile of a tank of ``volume_l``."""
    return max(MIN_LAYERS, min(MAX_LAYERS, round(volume_l / LAYER_LITERS)))


def tank_profile(
    volume_l: float,
    mean: float,
    top: float | None,
    mains: float,
    comfort: float,
) -> TankProfile:
    """Return the profile :func:`useful_liters` works with, in layers.

    ``top``: the water at the top of a stratified tank; None for a mixed tank
    or when it is not known, which gives a uniform profile at ``mean``. Each
    layer holds the mean of the profile over its height, so the energy of the
    layers is the energy of the tank.
    """
    count = layer_count(volume_l)
    size = volume_l / count
    if top is None or top - mean < 1e-6 or mean <= mains:
        share = 1.0 if mean >= comfort else 0.0
        return TankProfile(
            layers=tuple(Layer(size, mean) for _ in range(count)),
            volume_l=volume_l,
            uniform=True,
            comfort_temperature=comfort,
            liters_above_comfort=volume_l * share,
            comfort_boundary_height=1.0 - share,
        )
    depth, bottom = _linear_part(mean, top, mains)
    start = 1.0 - depth  # height where the linear part begins

    def integral(height: float) -> float:
        """Integral of the temperature from the bottom up to ``height``."""
        linear = max(0.0, height - start)
        return bottom * height + (top - bottom) * linear * linear / (2 * depth)

    layers = tuple(
        Layer(
            size,
            (integral((index + 1) / count) - integral(index / count)) * count,
        )
        for index in range(count)
    )
    if bottom >= comfort:
        share = 1.0
    elif top <= comfort:
        share = 0.0
    else:
        share = depth * (top - comfort) / (top - bottom)
    return TankProfile(
        layers=layers,
        volume_l=volume_l,
        uniform=False,
        comfort_temperature=comfort,
        liters_above_comfort=volume_l * share,
        comfort_boundary_height=1.0 - share,
    )


def cold_layer(
    volume_l: float,
    mean: float,
    top: float,
    mains: float,
    cold_liters: float,
) -> tuple[float, float]:
    """Litres and temperature of the cold layer under a hot layer at ``top``.

    ``cold_liters`` are the litres counted into the bottom since the tank was
    last mixed. The energy (``mean``) gives their temperature; if it would be
    below the mains water there is more cold water than was counted, and the
    energy gives the litres instead, at the mains temperature. A tank whose
    top is at its mean has no cold layer.
    """
    if volume_l <= 0 or top - mean < 1e-6:
        return 0.0, mean
    liters = min(max(cold_liters, 0.0), volume_l)
    if liters > 0:
        cold = top - (top - mean) * volume_l / liters
        if cold >= mains:
            return liters, cold
    if top <= mains:
        return 0.0, mean
    return min(volume_l, volume_l * (top - mean) / (top - mains)), mains


def layered_useful_liters(
    volume_l: float,
    top: float,
    cold_liters: float,
    cold: float,
    mains: float,
    threshold: float,
    shower: float,
) -> float:
    """Litres at the shower temperature held by two layers above ``threshold``.

    The hot layer (``volume_l`` less ``cold_liters``, at ``top``) and the cold
    one (at ``cold``): each counts whole or not at all. No mixing loss is
    applied here (that is ``k_use``).
    """
    span = shower - mains
    if span <= 0 or volume_l <= 0:
        return 0.0
    liters = 0.0
    if top > threshold:
        liters += (volume_l - cold_liters) * (top - mains) / span
    if cold > threshold:
        liters += cold_liters * (cold - mains) / span
    return max(0.0, liters)


def layered_profile(
    volume_l: float,
    top: float,
    cold_liters: float,
    cold: float,
    comfort: float,
) -> TankProfile:
    """Return the profile of a tank in two layers, in published layers."""
    count = layer_count(volume_l)
    size = volume_l / count
    layers = []
    for index in range(count):
        low, high = index * size, (index + 1) * size
        in_cold = min(max(cold_liters - low, 0.0), size)
        layers.append(
            Layer(size, (in_cold * cold + (high - low - in_cold) * top) / size)
        )
    above = (volume_l - cold_liters if top >= comfort else 0.0) + (
        cold_liters if cold >= comfort else 0.0
    )
    if top < comfort:
        boundary = 1.0
    elif cold >= comfort:
        boundary = 0.0
    else:
        boundary = cold_liters / volume_l
    return TankProfile(
        layers=tuple(layers),
        volume_l=volume_l,
        uniform=cold_liters <= 0 or top - cold < 1e-6,
        comfort_temperature=comfort,
        liters_above_comfort=above,
        comfort_boundary_height=boundary,
    )


def uniform_mean_for(
    liters: float,
    *,
    volume_l: float,
    mains: float,
    threshold: float,
    shower: float,
    usable_factor: float,
) -> float:
    """Mean temperature of a uniform tank that holds ``liters`` useful litres.

    What a heating leaves (the water heated by the element rises and mixes
    above it): uniform, so nothing is useful below the threshold.
    """
    span = max(0.0, shower - mains)
    needed = mains + liters * span / (volume_l * usable_factor)
    return max(needed, threshold + 0.1) if liters > 0 else needed
