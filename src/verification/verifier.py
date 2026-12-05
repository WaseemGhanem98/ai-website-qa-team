"""Independent reproduction of detector candidates.

The verifier never trusts the detector's words. It checks that cited evidence is intact
and belongs to the detector's attempt, resets the target, replays the cited gateway
actions in a fresh browser, then runs the journey's oracles, each in its own fresh browser.
Verdicts are HMAC-signed so the publish gate can reject anything the verifier did not write.
"""

import hashlib
import hmac
import secrets
import uuid
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

from playwright.async_api import Error as PlaywrightError
from pydantic import ValidationError

from src.browser.gateway import ActionRequest, EvidenceRef, Gateway, Scope
from src.control_plane.evidence import EvidenceError, read_attempt_actions
from src.verification.models import (
    AssertionSuite,
    Candidate,
    CreditBasis,
    OracleSuite,
    OracleVerdict,
    Verdict,
)

_REPLAYABLE = ("kind", "path", "locator", "value", "secret_ref", "key", "label")


class VerdictSigner:
    def __init__(self, key: bytes):
        if len(key) < 32:
            raise ValueError("signing key too short")
        self._key = key

    @classmethod
    def generate(cls) -> "VerdictSigner":
        return cls(secrets.token_bytes(32))

    def _digest(self, verdict: Verdict) -> str:
        payload = verdict.model_dump_json(exclude={"signature"}).encode()
        return hmac.new(self._key, payload, hashlib.sha256).hexdigest()

    def sign(self, verdict: Verdict) -> Verdict:
        return verdict.model_copy(update={"signature": self._digest(verdict)})

    def valid(self, verdict: Verdict) -> bool:
        return bool(verdict.signature) and hmac.compare_digest(
            verdict.signature, self._digest(verdict)
        )


class _Rejected(Exception):
    pass


class Verifier:
    def __init__(
        self,
        *,
        scope: Scope,
        detector_artifacts: Path,
        verifier_artifacts: Path,
        secrets: Mapping[str, str],
        oracles: OracleSuite,
        reset: Callable[[], Awaitable[None]],
        signer: VerdictSigner,
        credit_basis: CreditBasis = "journey_oracle",
        assertions: AssertionSuite | None = None,
    ):
        if credit_basis == "replay_assertion" and assertions is None:
            raise ValueError("assertion_suite_required")
        self.credit_basis = credit_basis
        self.assertions = assertions
        self.scope = scope
        self.detector_root = detector_artifacts.resolve()
        self.verifier_root = verifier_artifacts.resolve()
        if self.verifier_root == self.detector_root:
            raise ValueError("verifier artifacts must be separate from detector artifacts")
        self.secrets = dict(secrets)
        self.oracles = oracles
        self.reset = reset
        self.signer = signer

    async def verify(self, candidate: Candidate) -> Verdict:
        verifier_job = uuid.uuid4().hex
        base: dict[str, object] = {
            "job_id": candidate.job_id,
            "attempt": candidate.attempt,
            "finding_id": candidate.finding_id,
            "verifier_job_id": verifier_job,
        }
        if self.credit_basis == "replay_assertion":
            base.update(
                credit_basis=self.credit_basis,
                assertion=candidate.assertion,
                candidate_sha256=candidate.replay_digest(),
            )
        try:
            actions = self._checked_actions(candidate)
        except (OSError, RuntimeError):
            return self._signed(base, verdict="rejected_evidence", reason="evidence_unreadable")
        except _Rejected as rejection:
            return self._signed(base, verdict="rejected_evidence", reason=str(rejection))
        if self.credit_basis == "replay_assertion":
            return await self._verify_assertion(candidate, actions, base, verifier_job)

        evidence: list[EvidenceRef] = []
        runs: list[OracleVerdict] = []
        try:
            await self.reset()
            replay_status = await self._replay(actions, verifier_job, evidence)
            for number, oracle in enumerate(self.oracles.for_journey(candidate.journey), start=2):
                await self.reset()
                async with self._gateway(verifier_job, number) as browser:
                    result = await self.oracles.run(oracle, browser)
                    if result.status == "fail":
                        shot = await browser.perform(
                            ActionRequest(kind="screenshot", label="oracle-failure")
                        )
                        if shot.evidence is not None:
                            evidence.append(shot.evidence)
                runs.append(result)
        except (PlaywrightError, OSError, RuntimeError):
            return self._signed(
                base,
                verdict="infra_error",
                reason="verification_infrastructure_failed",
                oracles_run=_summary(runs),
                evidence=tuple(evidence),
            )

        failed = [run for run in runs if run.status == "fail"]
        if failed:
            first = failed[0]
            return self._signed(
                base,
                verdict="reproduced",
                oracle_id=first.oracle,
                severity=self.oracles.severity(first.oracle),
                expected=first.expected,
                observed=first.observed,
                oracles_run=_summary(runs),
                replay_status=replay_status,
                evidence=tuple(evidence),
            )
        if any(run.status == "inconclusive" for run in runs) or not runs:
            kind = "inconclusive"
        else:
            kind = "not_reproduced"
        return self._signed(
            base,
            verdict=kind,
            oracles_run=_summary(runs),
            replay_status=replay_status,
            evidence=tuple(evidence),
        )

    async def _verify_assertion(
        self,
        candidate: Candidate,
        actions: list[ActionRequest],
        base: Mapping[str, object],
        verifier_job: str,
    ) -> Verdict:
        """Credit only the candidate's own assertion, probed read-only on its replayed state."""
        assertion = candidate.assertion
        suite = self.assertions
        assert suite is not None
        if assertion is None or not suite.supports(candidate.journey, assertion.property):
            return self._signed(base, verdict="inconclusive", reason="unsupported_assertion")
        evidence: list[EvidenceRef] = []
        try:
            await self.reset()
            async with self._gateway(verifier_job, 1) as browser:
                diverged = False
                for action in actions:
                    diverged = diverged or (await browser.perform(action)).outcome != "ok"
                seen = await browser.perform(ActionRequest(kind="observe"))
                shot = await browser.perform(ActionRequest(kind="screenshot", label="assertion"))
                if shot.evidence is not None:
                    evidence.append(shot.evidence)
        except (PlaywrightError, OSError, RuntimeError):
            return self._signed(
                base, verdict="infra_error", reason="verification_infrastructure_failed"
            )
        replayed = {"replay_status": "replay_diverged" if diverged else "replayed"}
        recorded = {**base, **replayed, "evidence": tuple(evidence)}
        if diverged:
            return self._signed(recorded, verdict="inconclusive", reason="replay_diverged")
        if seen.truncated:
            return self._signed(recorded, verdict="inconclusive", reason="observation_truncated")
        check = suite.probe(assertion, seen.text, actions)
        if check.status == "inconclusive":
            return self._signed(recorded, verdict="inconclusive", reason=check.reason)
        if check.status == "pass":
            return self._signed(
                recorded, verdict="not_reproduced", expected=check.expected, observed=check.observed
            )
        oracle = suite.oracle_for(assertion.property)
        return self._signed(
            recorded,
            verdict="reproduced",
            oracle_id=oracle,
            severity=self.oracles.severity(oracle),
            expected=check.expected,
            observed=check.observed,
        )

    def _checked_actions(self, candidate: Candidate) -> list[ActionRequest]:
        attempt_dir = self.detector_root / candidate.job_id / str(candidate.attempt)
        for ref in candidate.evidence:
            if ref.job_id != candidate.job_id or ref.attempt != candidate.attempt:
                raise _Rejected("evidence_provenance_mismatch")
            path = (self.detector_root / ref.path).resolve()
            if not path.is_relative_to(attempt_dir):
                raise _Rejected("evidence_outside_attempt")
            if not path.is_file():
                raise _Rejected("evidence_missing")
            if hashlib.sha256(path.read_bytes()).hexdigest() != ref.sha256:
                raise _Rejected("evidence_modified")
        try:
            entries = read_attempt_actions(self.detector_root, candidate.job_id, candidate.attempt)
        except EvidenceError:
            raise _Rejected("invalid_action_log") from None
        if any(action_id not in entries for action_id in candidate.action_ids):
            raise _Rejected("unknown_action")
        requests: list[ActionRequest] = []
        for action_id in sorted(set(candidate.action_ids)):
            entry = entries[action_id]
            if entry.get("kind") in {"observe", "screenshot"}:
                continue
            fields = {key: entry[key] for key in _REPLAYABLE if entry.get(key) is not None}
            try:
                requests.append(ActionRequest.model_validate(fields))
            except ValidationError:
                raise _Rejected("unreplayable_action") from None
        return requests

    async def _replay(
        self, actions: list[ActionRequest], verifier_job: str, evidence: list[EvidenceRef]
    ) -> str:
        diverged = False
        async with self._gateway(verifier_job, 1) as browser:
            for action in actions:
                result = await browser.perform(action)
                diverged = diverged or result.outcome != "ok"
            shot = await browser.perform(ActionRequest(kind="screenshot", label="replay"))
            if shot.evidence is not None:
                evidence.append(shot.evidence)
        return "replay_diverged" if diverged else "replayed"

    def _gateway(self, verifier_job: str, attempt: int) -> Gateway:
        return Gateway(
            self.scope,
            job_id=verifier_job,
            attempt=attempt,
            artifacts=self.verifier_root,
            secrets=self.secrets,
        )

    def _signed(self, base: Mapping[str, object], **fields: object) -> Verdict:
        verdict = Verdict.model_validate({**base, **fields, "utc": datetime.now(UTC).isoformat()})
        return self.signer.sign(verdict)


def _summary(runs: list[OracleVerdict]) -> tuple[str, ...]:
    return tuple(f"{run.oracle}:{run.status}" for run in runs)
