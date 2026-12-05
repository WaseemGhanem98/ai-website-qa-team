"""Score gate reports against the hidden manifest. Used by evaluation only, never by workers.

Frozen matching rule: a verified finding detects a seeded defect when its gate-assigned
oracle id equals that defect's catalog oracle. Findings are deduplicated by oracle within a
scenario. A verified oracle with no active defect behind it is an incorrect report. A decoy
oracle (a public property no seeded defect breaks) is always an incorrect report, for the
journey in its id, which must be the journey of the finding that carries it.

Every report and score carries a credit basis, and bases never mix. "journey_oracle": the
verifier runs every oracle of the journey and credits the first failure, so a verified finding
proves the journey has that bug, not that the claim described it. "replay_assertion" (pilot):
the candidate's own public assertion failed on the state its own replayed steps produced.
See docs/EVALUATION_SCORING.md.
"""

from collections.abc import Iterable, Mapping
from typing import Any

from pydantic import ValidationError

from benchmark.shop.defects import DEFECTS
from benchmark.shop.manifest import Scenario
from benchmark.shop.oracles import DECOY_ORACLES
from src.control_plane.models import Journey, StrictModel
from src.reporting.report import Report
from src.verification.models import CreditBasis

_BY_ORACLE = {defect.oracle: defect for defect in DEFECTS.values()}
_REPORT_FIELDS = set(Report.model_fields)


class ScoringError(ValueError):
    pass


class ScenarioScore(StrictModel):
    scenario_id: str
    credit_basis: CreditBasis = "journey_oracle"
    journeys: tuple[Journey, ...]
    seeded: tuple[str, ...]
    eligible: tuple[str, ...]
    detected: tuple[str, ...]
    missed: tuple[str, ...]
    incorrect_oracles: tuple[str, ...]
    unique_reported: int
    duplicates: int
    candidates: int
    reproduced: int
    invalid: int

    @property
    def clean(self) -> bool:
        return not self.seeded

    @property
    def clean_false_positive(self) -> bool:
        return self.clean and self.unique_reported > 0


class Summary(StrictModel):
    credit_basis: CreditBasis = "journey_oracle"
    scenarios: int
    detected: int
    eligible: int
    correct_unique: int
    unique_reported: int
    clean_with_false_positive: int
    clean_scenarios: int
    reproduced: int
    candidates: int
    invalid: int
    recall: float | None
    post_gate_precision: float | None
    clean_false_positive_rate: float | None
    reproduction_rate: float | None


def _parse(raw: Mapping[str, Any]) -> tuple[Report, int]:
    try:
        parsed = Report.model_validate({k: v for k, v in raw.items() if k in _REPORT_FIELDS})
        invalid = len(raw.get("invalid_findings", []))
    except (ValidationError, TypeError) as error:
        raise ScoringError("invalid_report") from error
    return parsed, invalid


def score_scenario(
    scenario: Scenario,
    journeys: Iterable[Journey],
    reports: Iterable[Mapping[str, Any]],
    *,
    credit_basis: CreditBasis = "journey_oracle",
) -> ScenarioScore:
    scored = tuple(dict.fromkeys(journeys))
    oracles: list[str] = []
    candidates = reproduced = invalid = 0
    for raw in reports:
        parsed, bad = _parse(raw)
        if parsed.credit_basis != credit_basis:
            raise ScoringError("credit_basis_mismatch")
        invalid += bad
        candidates += len(parsed.verified) + len(parsed.unresolved)
        reproduced += len(parsed.verified)
        for item in parsed.verified:
            decoy = item.oracle_id in DECOY_ORACLES
            if not decoy and item.oracle_id not in _BY_ORACLE:
                raise ScoringError("unknown_oracle")
            # A decoy has no seeded defect. Its journey is the one in its id, and the verifier
            # only credits a property in its own journey, so the finding must be filed there.
            owner = item.oracle_id.split(".")[1] if decoy else _BY_ORACLE[item.oracle_id].journey
            misfiled = decoy and owner != item.journey
            if item.journey not in scored or owner not in scored or misfiled:
                raise ScoringError("journey_not_scored")
            oracles.append(item.oracle_id)
    unique = tuple(dict.fromkeys(oracles))
    active = {DEFECTS[d].oracle: d for d in scenario.defects}
    eligible = tuple(d for d in scenario.defects if DEFECTS[d].journey in scored)
    detected = tuple(active[o] for o in unique if o in active and active[o] in eligible)
    return ScenarioScore(
        scenario_id=scenario.id,
        credit_basis=credit_basis,
        journeys=scored,
        seeded=scenario.defects,
        eligible=eligible,
        detected=detected,
        missed=tuple(d for d in eligible if d not in detected),
        incorrect_oracles=tuple(o for o in unique if o not in active),
        unique_reported=len(unique),
        duplicates=len(oracles) - len(unique),
        candidates=candidates,
        reproduced=reproduced,
        invalid=invalid,
    )


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def summarize(scores: Iterable[ScenarioScore]) -> Summary:
    items = list(scores)
    ids = [s.scenario_id for s in items]
    if len(set(ids)) != len(ids):
        raise ScoringError("duplicate_scenario")
    bases = {s.credit_basis for s in items}
    if len(bases) > 1:
        raise ScoringError("mixed_credit_basis")
    detected = sum(len(s.detected) for s in items)
    eligible = sum(len(s.eligible) for s in items)
    correct = sum(s.unique_reported - len(s.incorrect_oracles) for s in items)
    reported = sum(s.unique_reported for s in items)
    clean = [s for s in items if s.clean]
    flagged = sum(s.clean_false_positive for s in clean)
    reproduced = sum(s.reproduced for s in items)
    candidates = sum(s.candidates for s in items)
    return Summary(
        credit_basis=bases.pop() if bases else "journey_oracle",
        scenarios=len(items),
        detected=detected,
        eligible=eligible,
        correct_unique=correct,
        unique_reported=reported,
        clean_with_false_positive=flagged,
        clean_scenarios=len(clean),
        reproduced=reproduced,
        candidates=candidates,
        invalid=sum(s.invalid for s in items),
        recall=_rate(detected, eligible),
        post_gate_precision=_rate(correct, reported),
        clean_false_positive_rate=_rate(flagged, len(clean)),
        reproduction_rate=_rate(reproduced, candidates),
    )
