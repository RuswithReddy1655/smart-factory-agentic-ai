"""Machine telemetry simulator generating temperature, vibration, and RPM readings."""

from __future__ import annotations

import random
from dataclasses import dataclass

from backend.config import DEFAULT_MACHINE_ID
from backend.models import ScenarioType, SensorReading


@dataclass(frozen=True)
class ScenarioRanges:
    """Numeric min/max bounds for a simulated machine scenario."""

    temperature: tuple[float, float]
    vibration: tuple[float, float]
    rpm: tuple[float, float]


SCENARIO_RANGES: dict[ScenarioType, ScenarioRanges] = {
    ScenarioType.NORMAL: ScenarioRanges(
        temperature=(58.0, 74.0),
        vibration=(0.8, 2.8),
        rpm=(1440.0, 1560.0),
    ),
    ScenarioType.WARNING: ScenarioRanges(
        temperature=(83.0, 93.0),
        vibration=(4.6, 6.5),
        rpm=(1730.0, 1830.0),
    ),
    ScenarioType.CRITICAL: ScenarioRanges(
        temperature=(98.0, 115.0),
        vibration=(7.8, 11.5),
        rpm=(1890.0, 2100.0),
    ),
}


class MachineSimulator:
    """Generate realistic factory machine telemetry across operating scenarios."""

    def __init__(self, default_machine_id: str = DEFAULT_MACHINE_ID) -> None:
        self.default_machine_id = default_machine_id

    def generate_reading(
        self,
        scenario: ScenarioType | str = ScenarioType.NORMAL,
        machine_id: str | None = None,
        seed: int | None = None,
    ) -> SensorReading:
        """Generate a single SensorReading for the requested scenario.

        Args:
            scenario: One of 'normal', 'warning', or 'critical'.
            machine_id: Identifier of the simulated machine.
            seed: Optional RNG seed for deterministic test generation.

        Returns:
            A validated SensorReading model.
        """
        try:
            resolved_scenario = (
                scenario
                if isinstance(scenario, ScenarioType)
                else ScenarioType(scenario.lower())
            )
        except (ValueError, AttributeError) as exc:
            valid = ", ".join(item.value for item in ScenarioType)
            raise ValueError(
                f"Invalid scenario '{scenario}'. Expected one of: {valid}."
            ) from exc

        rng = random.Random(seed)
        ranges = SCENARIO_RANGES[resolved_scenario]

        temperature = round(rng.uniform(*ranges.temperature), 2)
        vibration = round(rng.uniform(*ranges.vibration), 2)
        rpm = round(rng.uniform(*ranges.rpm), 1)

        return SensorReading(
            machine_id=machine_id or self.default_machine_id,
            temperature=temperature,
            vibration=vibration,
            rpm=rpm,
            scenario=resolved_scenario,
        )
