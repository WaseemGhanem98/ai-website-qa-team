"""Fan-in gate: the only path from a detector candidate to a published, verified finding."""

from collections import Counter
from collections.abc import Sequence

from src.control_plane.models import StrictModel
from src.verification.models import Candidate, CreditBasis, Verdict
from src.verification.verifier import VerdictSigner


class Published(StrictModel):
    candidate: Candidate
    verdict: Verdict


class Unresolved(StrictModel):
    candidate: Candidate
    verdict: Verdict | None
    reason: str


class GateOutcome(StrictModel):
    job_id: str
    verified: tuple[Published, ...]
    unresolved: tuple[Unresolved, ...]
    credit_basis: CreditBasis = "journey_oracle"


class Gate:
    def __init__(self, signer: VerdictSigner, *, credit_basis: CreditBasis = "journey_oracle"):
        self._signer = signer
        self.credit_basis = credit_basis

    def publish(
        self, job_id: str, candidates: Sequence[Candidate], verdicts: Sequence[Verdict]
    ) -> GateOutcome:
        verified: list[Published] = []
        unresolved: list[Unresolved] = []
        identities = Counter((item.job_id, item.attempt, item.finding_id) for item in candidates)
        for candidate in candidates:
            if candidate.job_id != job_id:
                unresolved.append(Unresolved(candidate=candidate, verdict=None, reason="wrong_job"))
                continue
            if identities[(candidate.job_id, candidate.attempt, candidate.finding_id)] != 1:
                unresolved.append(
                    Unresolved(
                        candidate=candidate, verdict=None, reason="duplicate_finding_identity"
                    )
                )
                continue
            matching = [
                v
                for v in verdicts
                if (v.job_id, v.attempt, v.finding_id)
                == (candidate.job_id, candidate.attempt, candidate.finding_id)
            ]
            if not matching:
                unresolved.append(
                    Unresolved(candidate=candidate, verdict=None, reason="not_verified")
                )
                continue
            signed = [v for v in matching if self._signer.valid(v)]
            if not signed:
                unresolved.append(
                    Unresolved(
                        candidate=candidate,
                        verdict=matching[-1],
                        reason="invalid_verdict_signature",
                    )
                )
                continue
            verdict = signed[-1]
            if verdict.credit_basis != self.credit_basis:
                reason = "credit_basis_mismatch"
                unresolved.append(Unresolved(candidate=candidate, verdict=verdict, reason=reason))
                continue
            if verdict.assertion != candidate.assertion:
                reason = "assertion_mismatch"
                unresolved.append(Unresolved(candidate=candidate, verdict=verdict, reason=reason))
                continue
            if (
                self.credit_basis == "replay_assertion"
                and verdict.candidate_sha256 != candidate.replay_digest()
            ):
                unresolved.append(
                    Unresolved(candidate=candidate, verdict=verdict, reason="candidate_mismatch")
                )
                continue
            if verdict.verdict == "reproduced":
                verified.append(Published(candidate=candidate, verdict=verdict))
            else:
                unresolved.append(
                    Unresolved(candidate=candidate, verdict=verdict, reason=verdict.verdict)
                )
        return GateOutcome(
            job_id=job_id,
            verified=tuple(verified),
            unresolved=tuple(unresolved),
            credit_basis=self.credit_basis,
        )
