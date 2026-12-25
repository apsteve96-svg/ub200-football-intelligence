"""Leakage-safe temperature calibration for 1X2 probabilities."""
from __future__ import annotations

from math import isfinite, log
from typing import Iterable


ProbabilityTriple = tuple[float, float, float]
CalibrationRow = tuple[ProbabilityTriple, int]


def temperature_scale(
    probabilities: ProbabilityTriple, temperature: float
) -> ProbabilityTriple:
    """Apply scalar temperature scaling and return a normalized 1X2 triple."""
    if not isfinite(temperature) or temperature <= 0:
        raise ValueError("temperature must be finite and positive")
    if len(probabilities) != 3 or any(
        not isfinite(float(value)) or float(value) < 0 for value in probabilities
    ):
        raise ValueError("probabilities must contain three finite non-negative values")
    total_probability = sum(float(value) for value in probabilities)
    if total_probability <= 0:
        raise ValueError("probabilities must have a positive sum")
    normalized = [float(value) / total_probability for value in probabilities]
    powered = [max(1e-15, value) ** (1.0 / temperature) for value in normalized]
    total = sum(powered)
    return tuple(value / total for value in powered)


def fit_temperature(history: Iterable[CalibrationRow]) -> float:
    """Fit on past forecasts only; require 100 rows and retain at most 250."""
    rows = list(history)[-250:]
    if len(rows) < 100:
        return 1.0
    candidates = [step / 100.0 for step in range(60, 181, 5)]
    best_temperature = 1.0
    best_loss = float("inf")
    for temperature in candidates:
        loss = sum(
            -log(max(1e-15, temperature_scale(probabilities, temperature)[actual]))
            for probabilities, actual in rows
        ) / len(rows)
        if (loss, abs(temperature - 1.0)) < (
            best_loss, abs(best_temperature - 1.0)
        ):
            best_loss = loss
            best_temperature = temperature
    return best_temperature


BinaryCalibrationRow = tuple[float, int]


def binary_temperature_scale(probability: float, temperature: float) -> float:
    """Temperature-scale a binary probability through its logit."""
    if not isfinite(temperature) or temperature <= 0:
        raise ValueError("temperature must be finite and positive")
    if not isfinite(probability) or not 0.0 <= probability <= 1.0:
        raise ValueError("probability must be finite and between zero and one")
    clipped = min(1.0 - 1e-15, max(1e-15, probability))
    logit = log(clipped / (1.0 - clipped))
    scaled_logit = logit / temperature
    if scaled_logit >= 0:
        return 1.0 / (1.0 + __import__("math").exp(-scaled_logit))
    exp_value = __import__("math").exp(scaled_logit)
    return exp_value / (1.0 + exp_value)


def fit_binary_temperature(history: Iterable[BinaryCalibrationRow]) -> float:
    """Fit binary temperature on prior outcomes only; minimum 100, max 250."""
    rows = list(history)[-250:]
    if len(rows) < 100:
        return 1.0
    candidates = [step / 100.0 for step in range(60, 181, 5)]
    best_temperature = 1.0
    best_loss = float("inf")
    for temperature in candidates:
        loss = 0.0
        for probability, actual in rows:
            scaled = binary_temperature_scale(probability, temperature)
            selected = scaled if actual else 1.0 - scaled
            loss -= log(max(1e-15, selected))
        loss /= len(rows)
        if (loss, abs(temperature - 1.0)) < (
            best_loss, abs(best_temperature - 1.0)
        ):
            best_loss = loss
            best_temperature = temperature
    return best_temperature
