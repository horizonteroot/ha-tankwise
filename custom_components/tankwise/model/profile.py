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

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from datetime import timedelta
import math

TOP_MIXING_TAU = timedelta(hours=6)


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
    # Depth (share of the volume) of the linear part, and its bottom.
    depth = 2 * (mean - mains) / (top - mains)
    if depth <= 1:
        bottom = mains
    else:
        depth = 1.0
        bottom = 2 * mean - top
    if top <= threshold:
        return 0.0
    # Share of the volume above the threshold, from the top down.
    share = depth if bottom >= threshold else depth * (top - threshold) / (top - bottom)
    lowest = top - (top - bottom) * share / depth
    average = (top + lowest) / 2
    return volume_l * share * (average - mains) / span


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
