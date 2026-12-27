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

Spend is settled cost plus uncertain holds, as metric S8 counts it. With `spend` given
(`LedgerSpend`), R2 and R6 read it from the run's ledger account, which keeps the holds of a
worker the runner interrupted; its receipt says it spent nothing. Without it they sum the
receipts.

A trial is an infrastructure failure (R4) when the runner flagged it (a fixture or scoring
failure, or a worker interrupted by the trial deadline, a raise, a cancel or a budget breach)
or when one of its journeys failed with a code that `infrastructure_failure` does not class
as model side. Model side, as section 5 defines it: the harness refused the model's output,
or the model ran out of turns, actions, budget or journey time. Every other code, an unknown
one included, is infrastructure: a provider error or timeout before a reply, the broker, the
ledger, the key, the sandbox or a launch. R1 (the spend cap) is the runner's, and R3 and R7
are not checked here.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from time import time

from src.control_plane.budget import BudgetLedger
from src.evaluation.runner import Boundary, Halt

# Journey failure codes that are the model's own: refused output, or out of turns, actions,
# budget or time. A journey that ran out of time ends `worker_timeout` (the job's deadline)
# or `attempt_deadline_exceeded`.
MODEL_SIDE: frozenset[str] = frozenset(
    {
        "action_budget_exhausted",
        "assertion_item_not_observed",
        "assertion_not_offered",
        "assertion_operand_missing",
        "assertion_operand_not_taken",
        "attempt_deadline_exceeded",
        "browser_action_denied",
        "control_character",
        "cost_budget_exhausted",
        "duplicate_keys",
        "duplicate_operand",
        "insufficient_budget",
        "invalid_report",
        "invalid_report_evidence",
        "invalid_report_evidence_action",
        "invalid_report_item",
        "invalid_report_outcome",
        "invalid_report_property",
        "invalid_report_quantity",
        "malformed_provider_response",
        "malformed_tool_arguments",
        "model_request_too_large",
        "model_turn_budget_exhausted",
        "provider_multiple_tool_calls",
        "provider_no_tool_call",
        "provider_response_incomplete",
        "refusal",
        "report_requires_assertion",
        "run_budget_insufficient",
        "target_out_of_scope",
        "unknown_tool",
        "worker_timeout",
    }
)


def infrastructure_failure(code: str | None) -> bool:
    """Whether a failed journey's code is an infrastructure failure. None: no failure."""
    return code is not None and code not in MODEL_SIDE


def with_infrastructure(boundary: Boundary, counts: Mapping[str, int]) -> Boundary:
    """The boundary with each arm's infrastructure trials replaced by `counts` (0 if absent)."""
    return replace(
        boundary,
        arms={
            name: replace(arm, infrastructure=counts.get(name, 0))
            for name, arm in boundary.arms.items()
        },
    )


class LedgerSpend:
    """Settled and uncertain spend on a run's ledger account since this object was made.

    The ledger keeps one run account per cap value, so earlier runs at the same cap share
    it; only reservations made from now on count."""

    def __init__(self, ledger: BudgetLedger, tenant: str, run: str) -> None:
        self._ledger, self._tenant, self._run = ledger, tenant, run
        self._since = time()

    def __call__(self) -> tuple[int, int]:
        usage = self._ledger.run_usage(self._tenant, self._run, since=self._since)
        return usage.settled_microusd, usage.uncertain_microusd


@dataclass(frozen=True)
class StopRules:
    run_cap_microusd: int
    pilot_spend_microusd: int = 0
    # (settled, uncertain) spend so far, from the ledger. None: sum the receipts.
    spend: Callable[[], tuple[int, int]] | None = None
    # False: R5 and R6 never fire. For a comparison of models, where reliability is a result.
    reliability: bool = True

    def __post_init__(self) -> None:
        if (
            type(self.run_cap_microusd) is not int
            or type(self.pilot_spend_microusd) is not int
            or self.run_cap_microusd <= 0
            or self.pilot_spend_microusd < 0
        ):
            raise ValueError("invalid_stop_rules")

    def __call__(self, boundary: Boundary) -> Halt | None:
        if self.spend is not None:
            settled, uncertain = self.spend()
        else:
            settled = sum(arm.cost_microusd for arm in boundary.arms.values())
            uncertain = sum(arm.uncertain_microusd for arm in boundary.arms.values())
        halt = self._projected_overrun(boundary, settled + uncertain) or self._infrastructure(
            boundary
        )
        if halt is not None or not self.reliability:
            return halt
        return self._unreliable(boundary) or self._uncertain(settled, uncertain)

    def _projected_overrun(self, boundary: Boundary, spend: int) -> Halt | None:
        trials = sum(arm.attempted for arm in boundary.arms.values())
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
    def _uncertain(settled: int, uncertain: int) -> Halt | None:
        spend = settled + uncertain
        if 20 * uncertain <= 3 * spend:
            return None
        return Halt("R6", {"uncertain_microusd": uncertain, "spend_microusd": spend})
