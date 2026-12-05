"""Stop rules R2, R4, R5 and R6 of docs/STUDY_3_PREREGISTRATION.md, section 5.

The runner asks them at each repetition boundary (`run_experiment(at_boundary=...)`) with the
committed counts of every arm. They read only spend, uncertain holds and the reliable and
infrastructure flags of finished trials, never a detection count. The first rule that fires,
in the order R2, R4, R5, R6, is the one recorded. Every comparison is in whole micro-dollars
or whole trials, so a value exactly at a threshold holds.

- R2, projected overrun: pilot spend + spend so far / trials so far x planned trials > cap.
- R4, infrastructure failures: in some arm, more than 10% of its trials so far.
- R5, unreliable trials: from the second boundary on, more than 30% of some arm's trials.
- R6, uncertain spend: uncertain holds more than 15% of the spend so far.

Spend is settled cost plus uncertain holds, as metric S8 counts it. An infrastructure
failure is the runner's own flag: a fixture or scoring failure, or a worker that timed out
or failed for an infrastructure reason. R1 (the spend cap) is the runner's, and R3 and R7
are not checked here.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.evaluation.runner import Boundary, Halt


@dataclass(frozen=True)
class StopRules:
    run_cap_microusd: int
    pilot_spend_microusd: int = 0

    def __post_init__(self) -> None:
        if (
            type(self.run_cap_microusd) is not int
            or type(self.pilot_spend_microusd) is not int
            or self.run_cap_microusd <= 0
            or self.pilot_spend_microusd < 0
        ):
            raise ValueError("invalid_stop_rules")

    def __call__(self, boundary: Boundary) -> Halt | None:
        return (
            self._projected_overrun(boundary)
            or self._infrastructure(boundary)
            or self._unreliable(boundary)
            or self._uncertain(boundary)
        )

    def _projected_overrun(self, boundary: Boundary) -> Halt | None:
        trials = sum(arm.attempted for arm in boundary.arms.values())
        spend = sum(arm.cost_microusd + arm.uncertain_microusd for arm in boundary.arms.values())
        if trials == 0:
            return None
        # pilot + spend / trials * planned > cap, multiplied through by trials.
        projected = self.pilot_spend_microusd * trials + spend * boundary.planned_trials
        if projected <= self.run_cap_microusd * trials:
            return None
        return Halt(
            "R2",
            {
                "pilot_spend_microusd": self.pilot_spend_microusd,
                "spend_microusd": spend,
                "trials": trials,
                "planned_trials": boundary.planned_trials,
                "projected_microusd": -(-projected // trials),
                "run_cap_microusd": self.run_cap_microusd,
            },
        )

    @staticmethod
    def _infrastructure(boundary: Boundary) -> Halt | None:
        for name, arm in boundary.arms.items():
            if 10 * arm.infrastructure > arm.attempted:
                return Halt(
                    "R4",
                    {"arm": name, "infrastructure": arm.infrastructure, "attempted": arm.attempted},
                )
        return None

    @staticmethod
    def _unreliable(boundary: Boundary) -> Halt | None:
        if boundary.repetition < 2:
            return None
        for name, arm in boundary.arms.items():
            unreliable = arm.attempted - arm.reliable
            if 10 * unreliable > 3 * arm.attempted:
                return Halt(
                    "R5", {"arm": name, "unreliable": unreliable, "attempted": arm.attempted}
                )
        return None

    @staticmethod
    def _uncertain(boundary: Boundary) -> Halt | None:
        uncertain = sum(arm.uncertain_microusd for arm in boundary.arms.values())
        spend = uncertain + sum(arm.cost_microusd for arm in boundary.arms.values())
        if 20 * uncertain <= 3 * spend:
            return None
        return Halt("R6", {"uncertain_microusd": uncertain, "spend_microusd": spend})
