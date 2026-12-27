"""Run a matched comparison of agent widths with a real model as the detector.

    uv run --offline --no-sync python -m scripts.run_model_eval ~/qa-private/manifest.json \\
        ~/qa-private/model-eval --key-file var/openai-api-key \\
        --ledger ~/qa-private/model-eval-ledger.sqlite3 --run-cap-usd 9.00 --repetitions 3

    uv run --offline --no-sync python -m scripts.run_model_eval <public manifest> <out> --dry-run

Two width pairs are preregistered, each in its own run. Both arms of a pair use the same
model, test plans, verifier and trial budget, split equally among the workers:

- `--widths 1,3` (docs/MODEL_EVALUATION.md, the default): one worker runs Login, Search and
  Cart one after another, against three specialists, one per journey, at the same time;
- `--widths 5,7` (docs/MODEL_EVALUATION_WIDE.md): rotating specialists. Worker i takes
  journey i mod 3, so width five runs Login, Search, Cart, Login, Search and width seven
  adds Cart and Login. A defect two workers find counts once.

A paid run sends requests to OpenAI `gpt-5.4-mini`, or the approved model `--model` names, through the ledger-capped live worker
(ADR-012). Every request is reserved against the run cap before it is sent, so the run
stops spending at the cap. `--dry-run` replaces the provider with a scripted mock in this
process and never touches the network.

`--credit-basis replay_assertion` credits a finding only when its own public assertion
(`benchmark.shop.assertions`) failed on the state its replayed steps produced. The default,
`journey_oracle`, credits the first failing oracle of the finding's journey.

If the ledger refuses a call because the run's cap is spent, the run stops. The match group
in progress is void (its spend is still reported), later groups are counted as not run, and
the command exits 2 (stop rule R1).

After every repetition but the last, stop rules R2, R4, R5 and R6 of Study 3's
preregistration are checked (`src/evaluation/stop_rules.py`). R2 projects the spend over the
run's trials and adds `--pilot-spend-usd`, the pilot's spend. A rule that fires ends the run
there: later trials are not run, `halted` names the rule and the repetition, and the command
exits 2.

`run.json` records the commit, the hashes of the plans, controls and property catalog
(`src/evaluation/pins.py`), the image digest given with `--image-digest`, and the UTC start
and end. `analysis.json` carries them too, and per arm the scorer's precision counts as
`runner_metrics`.

`--isolated` (Linux with bubblewrap only) runs each journey's detector in a fresh sandbox
with no key, no key path and no environment. This process alone reads the key and calls the
model, through a broker that reserves each request in the ledger before sending it. On
`replay_assertion` the broker offers each journey's public properties, as the in-process
harness does. Without
the flag, a paid run's detector is a child process that reads the key file itself.

Only aggregate counts, public defect names and hashes are printed. Scenario identities stay
in this process's memory. The trial receipts and `claims.json` under the output directory
are label-bearing and private: keep them outside the repository and never commit them.
"""

import argparse
import asyncio
import hashlib
import json
import math
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

import httpx

from benchmark.shop.defects import DEFECTS
from benchmark.shop.manifest import REPOSITORY, ManifestError, load_manifest, manifest_hash
from scripts.run_baseline import flake_upper_95
from src.control_plane.budget import BudgetLedger
from src.control_plane.isolated_team import detector_sandbox_available
from src.control_plane.models import Job, Journey, Result
from src.control_plane.store import Store
from src.evaluation.model_session import (
    JOB_SECONDS,
    Isolated,
    JourneyRecord,
    SpendCapWatch,
    WorkerFactory,
    isolated_worker,
    model_shop,
    process_worker,
)
from src.evaluation.pins import image_digest, study_pins
from src.evaluation.runner import (
    DEFAULT_WORKER_LEASE_SECONDS,
    Arms,
    Boundary,
    Budget,
    Experiment,
    Halt,
    TrialVerdict,
    check_worker_lease_seconds,
    run_experiment,
)
from src.evaluation.stop_rules import (
    LedgerSpend,
    StopRules,
    infrastructure_failure,
    with_infrastructure,
)
from src.harnesses.agent import listed_items
from src.harnesses.base import Worker
from src.harnesses.live_openai import DEFAULT_MODEL, LIVE_MODELS, LiveOpenAIModel
from src.harnesses.live_shop import TENANT, TEST_PLANS, live_factory, property_offers
from src.verification.models import CreditBasis

JOURNEYS: tuple[Journey, ...] = ("login", "search", "cart")
WIDTHS = (1, 3)
WIDTH_PAIRS: dict[str, tuple[int, int]] = {"1,3": (1, 3), "5,7": (5, 7)}
SEED = 20261203
TRIAL_SECONDS = 600.0
# Per-journey ceilings: the live worker's 16 turns, each reserving 32,000 input and 2,048
# output tokens, and up to 14 control activations of at most two gateway steps plus the
# gateway's own bookkeeping. They cannot bind before the worker's own limits do.
_JOURNEY = {"actions": 64, "input": 16 * 32_000, "output": 16 * 2_048, "cost": 200_000}
BUDGET = Budget(
    actions=3 * _JOURNEY["actions"],
    input_tokens=3 * _JOURNEY["input"],
    output_tokens=3 * _JOURNEY["output"],
    cost_microusd=3 * _JOURNEY["cost"],
    seconds=TRIAL_SECONDS,
)
# Widths five and seven are matched on dollars: the same $0.60 per trial, split equally.
# Their action and token ceilings cover a whole journey for every worker, up to seven, so
# they never bind before the worker's own limits, as the 1-vs-3 design intended. The pilot
# showed that three journeys' ceilings split seven ways (27 actions) discard finished
# Login and Cart journeys (docs/MODEL_EVALUATION_WIDE.md, deviation).
WIDE_BUDGET = Budget(
    actions=7 * _JOURNEY["actions"],
    input_tokens=7 * _JOURNEY["input"],
    output_tokens=7 * _JOURNEY["output"],
    cost_microusd=BUDGET.cost_microusd,
    seconds=TRIAL_SECONDS,
)
# One run's cap may not exceed Elad's $15 ceiling on all new model spend (2026-12-05). The
# ledger keeps one run account per cap value, so this does not bound the sum over runs:
# the operator keeps every run's cap, added together, within the ceiling.
MAX_RUN_CAP = Decimal("15.00")


def _configuration(
    credit_basis: CreditBasis = "journey_oracle",
    model: str = DEFAULT_MODEL,
    mix: Mapping[Journey, str] | None = None,
) -> dict[str, object]:
    pricing = LiveOpenAIModel.pricing
    plans = json.dumps(TEST_PLANS, sort_keys=True).encode()
    return {
        "detector": "team harness, live model (src.harnesses.live_shop)",
        "plans_sha256": hashlib.sha256(plans).hexdigest(),
        "reasoning_effort": "low",
        "max_input_tokens": pricing.max_input_tokens,
        "max_output_tokens": pricing.max_output_tokens,
        "limits": {"turns": 16, "actions": 14},
        "job_seconds": JOB_SECONDS,
        "rate_card": LIVE_MODELS[model].rate_card.version
        if mix is None
        else {journey: LIVE_MODELS[name].rate_card.version for journey, name in mix.items()},
        "credit_basis": credit_basis,
    }


# --- the zero-cost dry run --------------------------------------------------------------

_MOCK_STEPS: dict[str, list[tuple[str, dict[str, object]]]] = {
    "login": [
        ("activate", {"control": "open_login"}),
        ("activate", {"control": "enter_username"}),
        ("activate", {"control": "enter_password"}),
        ("activate", {"control": "submit_login"}),
        ("report", {"outcome": "passed", "evidence_action": 4}),
    ],
    "search": [
        ("activate", {"control": "search_mug"}),
        ("report", {"outcome": "passed", "evidence_action": 1}),
    ],
    "cart": [
        ("activate", {"control": "find_ceramic_mug"}),
        ("activate", {"control": "add_ceramic_mug"}),
        ("activate", {"control": "set_mug_quantity_two"}),
        ("report", {"outcome": "bug_candidate", "evidence_action": 3}),
    ],
}


# On `replay_assertion` the mock commits its Cart finding to the public property it breaks.
_MOCK_CART_ASSERTION = (
    "report_assertion",
    {
        "evidence_action": 3,
        "property": "cart.line_quantity_total",
        "item": "Ceramic Mug",
        "quantity": 2,
    },
)


# `--plant-cases` (dry run on `replay_assertion` only) plants check D4's cases of the Study 3
# preregistration. Login commits a decoy and Search a property its own steps cannot decide
# (`inconclusive`, reason `subject_mismatch`). Cart keeps its claim: credited on its defect,
# `not_reproduced` elsewhere. `_plant_invalid` forges every second Search finding's evidence
# reference, so the service refuses it before verification (`invalid`).
_PLANTED: dict[str, tuple[str, dict[str, object]]] = {
    "login": (
        "report_assertion",
        {"evidence_action": 4, "property": "login.signed_out_account_shows_login"},
    ),
    "search": (
        "report_assertion",
        {"evidence_action": 1, "property": "search.empty_query_prompts"},
    ),
}


def _mock_provider(
    credit_basis: CreditBasis = "journey_oracle", *, plant: bool = False
) -> httpx.MockTransport:
    """A scripted stand-in for the Responses endpoint: the plan names the journey."""
    by_plan = {plan: journey for journey, plan in TEST_PLANS.items()}
    steps = dict(_MOCK_STEPS)
    if credit_basis == "replay_assertion":
        steps["cart"] = [*_MOCK_STEPS["cart"][:-1], _MOCK_CART_ASSERTION]
    if plant:
        for journey, report in _PLANTED.items():
            steps[journey] = [*_MOCK_STEPS[journey][:-1], report]

    def handle(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        items = payload["input"]
        journey = by_plan[items[0]["content"]]
        done = sum(item.get("type") == "function_call" for item in items)
        name, arguments = steps[journey][done]
        # A control that found nothing comes back without evidence (a seeded defect can do
        # that). Stop there and cite the last action that had evidence, as a tester would.
        # With nothing evidenced yet no report could be accepted, so the script goes on.
        results = [
            json.loads(item["output"])
            for item in items
            if item.get("type") == "function_call_output"
        ]
        pages = {r["action_id"]: r["untrusted_observation"] for r in results if r["has_evidence"]}
        if pages and any(not result["has_evidence"] for result in results):
            cited = max(pages)
            name, arguments = steps[journey][-1]
            if name == "report" and credit_basis == "replay_assertion":
                # Offered properties: a bug goes through report_assertion. Any of the journey's
                # properties that takes no operands will do for a mock.
                free = next(offer for offer in property_offers(journey) if not offer.operands)
                name = "report_assertion"
                arguments = {"evidence_action": cited, "property": free.name}
            elif name == "report":
                arguments = {"outcome": "bug_candidate", "evidence_action": cited}
            elif "item" not in arguments or arguments["item"] in listed_items(pages[cited]):
                arguments = {**arguments, "evidence_action": cited}
            else:
                # The cited page does not list the item, so no assertion about it can stand.
                name, arguments = "report", {"outcome": "passed", "evidence_action": cited}
        return httpx.Response(
            200,
            headers={"x-request-id": f"req_{uuid4().hex}"},
            json={
                "model": payload["model"],
                "status": "completed",
                "output": [
                    {
                        "type": "function_call",
                        "id": f"fc_{done}",
                        "call_id": f"call_{done}",
                        "name": name,
                        "arguments": json.dumps(arguments),
                    }
                ],
                "usage": {"input_tokens": 900, "output_tokens": 20},
            },
        )

    return httpx.MockTransport(handle)


def _mock_worker(
    key_file: Path,
    credit_basis: CreditBasis = "journey_oracle",
    *,
    plant: bool = False,
    model: str = DEFAULT_MODEL,
) -> WorkerFactory:
    def build(origin: str, artifacts: Path, ledger: str, job_cap: int, run_cap: int):  # type: ignore[no-untyped-def]
        return live_factory(
            origin=origin,
            artifacts=str(artifacts),
            key_file=str(key_file),
            ledger=ledger,
            job_cap_microusd=str(job_cap),
            run_cap_microusd=str(run_cap),
            transport=_mock_provider(credit_basis, plant=plant),
            credit_basis=credit_basis,
            model=model,
        )

    return build


class _ForgedEvidence:
    """A dry-run detector that forges every second Search finding's evidence reference, as a
    misbehaving detector could. `seen` counts Search findings across the whole run."""

    def __init__(self, worker: Worker, seen: Counter[str]):
        self._worker = worker
        self._seen = seen
        self.name = worker.name

    async def start(self, task: Job) -> Result:
        result = await self._worker.start(task)
        if task.request.journey != "search" or not result.findings:
            return result
        self._seen["search"] += 1
        if self._seen["search"] % 2:
            return result
        forged = [f.model_copy(update={"evidence_ref": "forged.png"}) for f in result.findings]
        return result.model_copy(update={"findings": forged})

    async def status(self, job_id: str) -> str:
        return await self._worker.status(job_id)

    async def cancel(self, job_id: str) -> None:
        await self._worker.cancel(job_id)

    async def resume(self, job_id: str) -> None:
        await self._worker.resume(job_id)


def _plant_invalid(worker: WorkerFactory | Isolated) -> WorkerFactory | Isolated:
    seen: Counter[str] = Counter()
    if isinstance(worker, Isolated):
        inner = worker.build

        def isolated(
            store: Store, origin: str, artifacts: Path, ledger: str, job_cap: int, run_cap: int
        ) -> Worker:
            return _ForgedEvidence(inner(store, origin, artifacts, ledger, job_cap, run_cap), seen)

        return Isolated(isolated, worker.credit_basis)
    factory = worker

    def build(origin: str, artifacts: Path, ledger: str, job_cap: int, run_cap: int) -> Worker:
        return _ForgedEvidence(factory(origin, artifacts, ledger, job_cap, run_cap), seen)

    return build


class _ByJourney:
    """The mixed-model check: hands each job to the worker of its journey's own model."""

    def __init__(self, workers: Mapping[Journey, Worker]):
        self._workers = workers
        self._jobs: dict[str, Worker] = {}
        self.name = "ai-model"

    async def start(self, task: Job) -> Result:
        worker = self._jobs[task.id] = self._workers[task.request.journey]
        return await worker.start(task)

    async def status(self, job_id: str) -> str:
        return await self._jobs[job_id].status(job_id)

    async def cancel(self, job_id: str) -> None:
        await self._jobs[job_id].cancel(job_id)

    async def resume(self, job_id: str) -> None:
        await self._jobs[job_id].resume(job_id)


def _mixed_worker(factories: Mapping[Journey, WorkerFactory]) -> WorkerFactory:
    def build(origin: str, artifacts: Path, ledger: str, job_cap: int, run_cap: int) -> Worker:
        return _ByJourney(
            {
                journey: factory(origin, artifacts, ledger, job_cap, run_cap)
                for journey, factory in factories.items()
            }
        )

    return build


def _mix(text: str) -> dict[Journey, str]:
    """`login=<model>,search=<model>,cart=<model>`: every journey once, approved models only."""
    pairs = [item.partition("=") for item in text.split(",")]
    named = {journey: model for journey, _, model in pairs}
    if (
        len(pairs) != len(JOURNEYS)
        or set(named) != set(JOURNEYS)
        or not set(named.values()) <= set(LIVE_MODELS)
    ):
        raise SystemExit("invalid_mix")
    return {journey: named[journey] for journey in JOURNEYS}


# --- the trusted-side analysis ----------------------------------------------------------


def paired(pairs: Sequence[tuple[bool, bool]], widths: tuple[int, int] = WIDTHS) -> dict[str, int]:
    """Matched seeded trials: did the narrower and the wider arm each find the defect?"""
    first, second = widths
    return {
        "both": sum(a and b for a, b in pairs),
        f"only_agents_{first}": sum(a and not b for a, b in pairs),
        f"only_agents_{second}": sum(b and not a for a, b in pairs),
        "neither": sum(not a and not b for a, b in pairs),
    }


def mcnemar_exact(only_first: int, only_second: int) -> float:
    """Two-sided exact McNemar test on the discordant pairs."""
    n = only_first + only_second
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(only_first, only_second) + 1)) / 2**n
    return min(1.0, 2 * tail)


def claim_rows(arm: str, record: JourneyRecord, defects: Sequence[str]) -> list[dict[str, object]]:
    """One `claims.json` row per finding of a journey: its receipt, its trial, worker slot and
    journey run, joined to the defects seeded on that journey and whether the trial's scenario
    seeds any. A row names no scenario."""
    seeded = sorted(d for d in defects if DEFECTS[d].journey == record.journey)
    oracles = {DEFECTS[d].oracle for d in seeded}
    return [
        {
            "arm": arm,
            "trial": record.trial_id,
            "slot": record.slot,
            "journey_run": f"{record.trial_id}/{record.slot}/{record.journey}",
            "journey": record.journey,
            "seeded": seeded,
            "scenario_seeded": bool(defects),
            "oracle": finding.oracle,
            "verified": list(record.verified),
            "claim": finding.claim,
            "property": finding.property,
            "decoy": finding.decoy,
            "verdict": finding.verdict,
            "reason": finding.reason,
            "credited": finding.verdict == "reproduced" and finding.oracle in oracles,
        }
        for finding in record.findings
    ]


def finding_tallies(claims: Sequence[dict[str, object]]) -> dict[str, object]:
    """Check D4's counters over `claims.json` rows. On a correct system `decoy_reproduced`,
    `wrong_publications`, `clean_false_positives` and `published_without_defect` stay at zero.

    Publications are de-duplicated by oracle within a trial, as the scorer does, so
    `credited` matches its `detected` and S3 is over unique publications. S3 counts seeded
    scenarios only; a clean trial's publication is S2's (`clean_false_positives`, trials),
    and `published_without_defect` counts journey runs that hold no seeded defect (S13)."""
    published = [row for row in claims if row["verdict"] == "reproduced"]
    unique = {(row["trial"], row["oracle"]): row for row in published}.values()
    seeded = [row for row in unique if row["scenario_seeded"]]
    return {
        "findings": len(claims),
        "credited": sum(bool(row["credited"]) for row in unique),
        "unique_published_seeded": len(seeded),
        "wrong_publications": sum(not row["credited"] for row in seeded),
        "clean_false_positives": len(
            {row["trial"] for row in unique if not row["scenario_seeded"]}
        ),
        "published_without_defect": len(
            {row["journey_run"] for row in published if not row["seeded"]}
        ),
        "decoy_claims": sum(bool(row["decoy"]) for row in claims),
        "decoy_reproduced": sum(bool(row["decoy"]) for row in published),
        "verdicts": dict(Counter(str(row["verdict"]) for row in claims)),
        "inconclusive_reasons": dict(
            Counter(row["reason"] for row in claims if row["verdict"] == "inconclusive")
        ),
    }


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def attribution_aggregates(
    verdicts: Sequence[TrialVerdict],
    records: Sequence[JourneyRecord],
    scenarios: dict[str, tuple[str, ...]],
    arms: Sequence[str],
) -> dict[str, dict[str, object]]:
    """S9 and S13 per arm (Study 3 preregistration, section 4), joined on the trusted side.

    S9, the attribution gap: (seeded trials with a finding on a journey that holds a seeded
    defect - seeded trials credited) / seeded trials assigned. S13: journey runs that hold no
    seeded defect and published a finding / journey runs that hold no seeded defect."""
    by_trial: dict[str, list[JourneyRecord]] = {}
    for record in records:
        by_trial.setdefault(record.trial_id, []).append(record)
    counts = {arm: Counter[str]() for arm in arms}
    for verdict in verdicts:
        count = counts[verdict.arm]
        defects = scenarios[verdict.scenario_id]
        journeys = {DEFECTS[d].journey for d in defects}
        runs = by_trial.get(verdict.trial_id, [])
        if defects:
            detected = set(verdict.score.detected) if verdict.score is not None else set()
            count["seeded_trials"] += 1
            count["credited"] += bool(detected & set(defects))
            count["found"] += any(r.findings for r in runs if r.journey in journeys)
        for run in runs:
            if run.journey not in journeys:
                count["journeys"] += 1
                count["published"] += any(f.verdict == "reproduced" for f in run.findings)
    return {
        arm: {
            "attribution_gap": {
                "seeded_trials": c["seeded_trials"],
                "with_finding_on_seeded_journey": c["found"],
                "credited_trials": c["credited"],
                "rate": _ratio(c["found"] - c["credited"], c["seeded_trials"]),
            },
            "published_without_defect": {
                "journeys": c["journeys"],
                "with_published": c["published"],
                "rate": _ratio(c["published"], c["journeys"]),
            },
        }
        for arm, c in counts.items()
    }


@dataclass
class _Arm:
    attempted: int = 0
    reliable: int = 0
    detected: int = 0
    eligible: int = 0
    clean_trials: int = 0
    clean_false_positive: int = 0
    seeded_journeys: int = 0
    seeded_candidates: int = 0
    unseeded_journeys: int = 0
    unseeded_candidates: int = 0
    requests: int = 0
    duplicates: int = 0

    def __post_init__(self) -> None:
        self.per_defect: dict[str, Counter[str]] = {}
        self.failures: Counter[str] = Counter()


_RUNNER_METRICS = (
    "candidates",
    "correct_unique",
    "post_gate_precision",
    "reproduced",
    "reproduction_rate",
    "unique_reported",
)


def _analyse(
    result: dict[str, object],
    verdicts: list[TrialVerdict],
    records: list[JourneyRecord],
    scenarios: dict[str, tuple[str, ...]],
    widths: tuple[int, int] = WIDTHS,
) -> tuple[dict[str, object], list[dict[str, object]]]:
    by_trial: dict[str, list[JourneyRecord]] = {}
    for record in records:
        by_trial.setdefault(record.trial_id, []).append(record)
    first, second = widths
    arms = {f"agents-{w}": _Arm() for w in widths}
    found: dict[tuple[str, str], list[bool]] = {}
    claims: list[dict[str, object]] = []
    for verdict in verdicts:
        arm = arms[verdict.arm]
        defects = scenarios[verdict.scenario_id]
        seeded_journeys = {DEFECTS[d].journey for d in defects}
        score = verdict.score
        arm.attempted += 1
        arm.reliable += verdict.reliable
        arm.eligible += len(defects)
        detected = set(score.detected) if score is not None else set()
        arm.detected += len(detected & set(defects))
        arm.duplicates += score.duplicates if score is not None else 0
        for defect in defects:
            counts = arm.per_defect.setdefault(defect, Counter())
            counts["trials"] += 1
            counts["detected"] += defect in detected
        if defects:
            found.setdefault((verdict.scenario_id, verdict.arm), []).append(
                bool(defects) and set(defects) <= detected
            )
        else:
            arm.clean_trials += 1
            arm.clean_false_positive += bool(score is not None and score.unique_reported)
        for record in by_trial.get(verdict.trial_id, []):
            arm.requests += record.requests
            if record.failure is not None:
                arm.failures[record.failure] += 1
            if record.state != "COMPLETED":
                continue
            raised = record.candidates > 0
            if record.journey in seeded_journeys:
                arm.seeded_journeys += 1
                arm.seeded_candidates += raised
            else:
                arm.unseeded_journeys += 1
                arm.unseeded_candidates += raised
            claims.extend(claim_rows(verdict.arm, record, defects))
    pairs = [
        (narrow, wide)
        for (scenario, arm_name), runs in found.items()
        if arm_name == f"agents-{first}"
        for narrow, wide in zip(runs, found.get((scenario, f"agents-{second}"), []), strict=False)
    ]
    counts = paired(pairs, widths)
    attribution = attribution_aggregates(verdicts, records, scenarios, list(arms))
    runner_arms = result["arms"]
    assert isinstance(runner_arms, dict)
    summary_arms: dict[str, object] = {}
    for name, arm in arms.items():
        runner = runner_arms[name]
        scorer = runner["metrics"]
        summary_arms[name] = {
            "attempted_trials": arm.attempted,
            "voided_trials": runner["voided_trials"],
            "not_run_trials": runner["not_run_trials"],
            "reliable_trials": arm.reliable,
            "flake_rate_upper_95": flake_upper_95(arm.attempted - arm.reliable, arm.attempted),
            "detected": arm.detected,
            "eligible": arm.eligible,
            "clean_trials": arm.clean_trials,
            "clean_with_verified_false_positive": arm.clean_false_positive,
            "seeded_journeys": {
                "journeys": arm.seeded_journeys,
                "with_candidate": arm.seeded_candidates,
            },
            "unseeded_journeys": {
                "journeys": arm.unseeded_journeys,
                "with_candidate": arm.unseeded_candidates,
            },
            **attribution[name],
            "per_defect": {
                defect: {"detected": c["detected"], "trials": c["trials"]}
                for defect, c in sorted(arm.per_defect.items())
            },
            "journey_failures": dict(arm.failures),
            "duplicate_verified_findings": arm.duplicates,
            "requests": arm.requests,
            "cost_microusd": runner["cost_microusd"],
            "uncertain_microusd": runner["uncertain_microusd"],
            "p50_seconds": runner["p50_seconds"],
            "p95_seconds": runner["p95_seconds"],
            # The scorer's precision counts, as Studies 1 and 2 committed them (metric S3).
            "runner_metrics": {key: scorer[key] for key in _RUNNER_METRICS},
        }
    halted = result["halted"]
    if not isinstance(halted, dict):
        stopped = ""
    elif halted["reason"] == "spend_cap":
        stopped = f"HALTED at the run's spend cap in match group {halted['match_group']}; "
    else:
        stopped = f"HALTED by stop rule {halted['rule']} after repetition {halted['repetition']}; "
    summary: dict[str, object] = {
        "label": (f"{stopped}partial result. " if stopped else "")
        + f"AI model detector, matched widths {first} and {second}, "
        + (
            "assertion-level credit"
            if result["credit_basis"] == "replay_assertion"
            else "journey-level credit"
        ),
        "mode": result["mode"],
        "provider": result["provider"],
        "model": result["model"],
        "credit_basis": result["credit_basis"],
        "halted": result["halted"],
        "manifest_sha256": result["manifest_sha256"],
        "configuration_sha256": result["configuration_sha256"],
        "pins": result.get("pins"),
        "started_utc": result["started_utc"],
        "finished_utc": result["finished_utc"],
        "run_id": result["run_id"],
        "seed": result["seed"],
        "repetitions": result["repetitions"],
        "trial_budget": result["aggregate_trial_budget"],
        "arms": summary_arms,
        "paired_seeded": counts,
        "paired_mcnemar_exact_p": mcnemar_exact(
            counts[f"only_agents_{first}"], counts[f"only_agents_{second}"]
        ),
        **({"isolated": True} if result.get("isolated") else {}),
    }
    return summary, claims


# --- running ----------------------------------------------------------------------------


def _outside_repository(path: Path, error: str) -> Path:
    resolved = path.expanduser().resolve()
    if resolved.is_relative_to(REPOSITORY):
        raise SystemExit(error)
    return resolved


def _cap(text: str) -> int:
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise SystemExit("invalid_run_cap") from None
    if not value.is_finite() or not Decimal("0.01") <= value <= MAX_RUN_CAP:
        raise SystemExit("invalid_run_cap")
    return int(value * 1_000_000)


def _pilot_spend(text: str) -> int:
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise SystemExit("invalid_pilot_spend") from None
    if not value.is_finite() or not Decimal(0) <= value <= MAX_RUN_CAP:
        raise SystemExit("invalid_pilot_spend")
    return int(value * 1_000_000)


def experiment(
    manifest: Path,
    widths: tuple[int, int],
    *,
    repetitions: int,
    seed: int,
    live: bool,
    isolated: bool = False,
    credit_basis: CreditBasis = "journey_oracle",
    worker_lease_seconds: float = DEFAULT_WORKER_LEASE_SECONDS,
    model: str = DEFAULT_MODEL,
    mix: Mapping[Journey, str] | None = None,
) -> Experiment:
    """Widths one and three keep the original layout; five and seven rotate specialists."""
    return Experiment(
        manifest=manifest,
        journeys=JOURNEYS,
        repetitions=repetitions,
        seed=seed,
        budget=WIDE_BUDGET if widths == (5, 7) else BUDGET,
        provider="openai" if live else "mock",
        model=LIVE_MODELS[model].model_id
        if mix is None
        else "mixed: " + ",".join(f"{journey}={name}" for journey, name in mix.items()),
        configuration=_configuration(credit_basis, model, mix),
        arms=Arms(widths=widths),
        specialize_three=widths == (1, 3),
        rotate_specialists=widths == (5, 7),
        mode="live_model" if live else "offline_fixture",
        isolated=isolated,
        credit_basis=credit_basis,
        worker_lease_seconds=worker_lease_seconds,
    )


def _ledger_check(
    spend: Callable[[], tuple[int, int]], result: dict[str, object]
) -> dict[str, object]:
    """Check D7: the run's own ledger total beside the sum of its receipts, voided included."""
    settled, uncertain = spend()
    arms = result["arms"]
    assert isinstance(arms, dict)
    receipts = sum(arm["cost_microusd"] + arm["uncertain_microusd"] for arm in arms.values())
    return {
        "settled_microusd": settled,
        "uncertain_microusd": uncertain,
        "receipts_microusd": receipts,
        "matches_receipts": settled + uncertain == receipts,
    }


async def evaluate(
    manifest: Path,
    output: Path,
    *,
    repetitions: int,
    seed: int,
    ledger: Path,
    run_cap_microusd: int,
    worker: WorkerFactory | Isolated,
    live: bool,
    widths: tuple[int, int] = WIDTHS,
    isolated: bool = False,
    credit_basis: CreditBasis = "journey_oracle",
    pilot_spend_microusd: int = 0,
    image: str | None = None,
    worker_lease_seconds: float = DEFAULT_WORKER_LEASE_SECONDS,
    model: str = DEFAULT_MODEL,
    reliability_stops: bool = True,
    mix: Mapping[Journey, str] | None = None,
) -> dict[str, object]:
    digest = manifest_hash(manifest)
    pins = study_pins(image)
    scenarios = {s.id: s.defects for s in load_manifest(manifest).scenarios}
    verdicts: list[TrialVerdict] = []
    records: list[JourneyRecord] = []
    watch = SpendCapWatch()
    # R2 and R6 read spend from the run's ledger account (model_session's), which keeps the
    # holds of an interrupted worker; R4 adds the journeys that failed for infrastructure.
    spend = LedgerSpend(BudgetLedger(str(ledger)), TENANT, f"live-{run_cap_microusd}")
    rules = StopRules(
        run_cap_microusd, pilot_spend_microusd, spend=spend, reliability=reliability_stops
    )

    def at_boundary(boundary: Boundary) -> Halt | None:
        failed = {r.trial_id for r in records if infrastructure_failure(r.failure)}
        counts = Counter(v.arm for v in verdicts if v.infrastructure or v.trial_id in failed)
        return rules(with_infrastructure(boundary, counts))

    def observe(verdict: TrialVerdict) -> None:
        verdicts.append(verdict)
        print(f"trials finished: {len(verdicts)}", file=sys.stderr, flush=True)

    plan = experiment(
        manifest,
        widths,
        repetitions=repetitions,
        seed=seed,
        live=live,
        isolated=isolated,
        credit_basis=credit_basis,
        worker_lease_seconds=worker_lease_seconds,
        model=model,
        mix=mix,
    )
    _outside_repository(Path(tempfile.gettempdir()), "scratch_inside_repository")
    with tempfile.TemporaryDirectory(prefix="qa-model-eval-") as directory:
        scratch = _outside_repository(Path(directory), "scratch_inside_repository")
        prepare = model_shop(
            scratch,
            ledger=ledger,
            run_cap_microusd=run_cap_microusd,
            worker=worker,
            log=records,
            credit_basis=credit_basis,
            watch=watch,
            worker_lease_seconds=worker_lease_seconds,
        )
        result = await run_experiment(
            plan,
            prepare,
            output,
            on_trial=observe,
            spend_cap_hit=lambda: watch.hit,
            at_boundary=at_boundary,
            pins=pins,
        )
    if result["manifest_sha256"] != digest:
        raise RuntimeError("manifest_changed")
    summary, claims = _analyse(result, verdicts, records, scenarios, widths)
    summary["ledger"] = _ledger_check(spend, result)
    summary["reliability_stops"] = reliability_stops
    run = output / str(result["run_id"])
    for name, payload in (("claims.json", claims), ("analysis.json", summary)):
        with (run / name).open("x", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
    return summary


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the matched AI-model evaluation.")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--key-file", type=Path)
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--run-cap-usd", default="1.00")
    parser.add_argument(
        "--worker-lease-seconds",
        type=float,
        default=DEFAULT_WORKER_LEASE_SECONDS,
        help="evaluation worker lease after each renewal (default: %(default)s seconds)",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--model",
        choices=list(LIVE_MODELS),
        default=DEFAULT_MODEL,
        help="the detector's model (docs/MODEL_COMPARISON.md); each needs its own approval",
    )
    parser.add_argument(
        "--mix",
        help="each journey on its own model: login=<model>,search=<model>,cart=<model>",
    )
    parser.add_argument(
        "--no-reliability-stops",
        action="store_true",
        help="measure reliability instead of halting on it: stop rules R5 and R6 never fire",
    )
    parser.add_argument("--widths", choices=list(WIDTH_PAIRS), default="1,3")
    parser.add_argument(
        "--isolated",
        action="store_true",
        help="run each detector under bubblewrap with no key; the key stays in this process",
    )
    parser.add_argument(
        "--credit-basis", choices=["journey_oracle", "replay_assertion"], default="journey_oracle"
    )
    parser.add_argument("--plant-cases", action="store_true", help="dry run: plant check D4")
    parser.add_argument(
        "--pilot-spend-usd",
        default="0",
        help="the pilot's spend, added to the projection of stop rule R2",
    )
    parser.add_argument(
        "--image-digest",
        help="the Linux host image's digest (sha256:...), recorded in run.json",
    )
    args = parser.parse_args(argv)
    try:
        check_worker_lease_seconds(args.worker_lease_seconds)
    except ValueError:
        parser.error("--worker-lease-seconds must be a finite positive number")
    mix = None if args.mix is None else _mix(args.mix)
    if mix is not None and (args.isolated or args.plant_cases or args.model != DEFAULT_MODEL):
        raise SystemExit("invalid_mix")
    if args.isolated and args.model != DEFAULT_MODEL:
        raise SystemExit("isolated_model_not_supported")
    if args.plant_cases and not args.dry_run:
        raise SystemExit("plant_cases_requires_dry_run")
    if args.plant_cases and args.credit_basis != "replay_assertion":
        raise SystemExit("plant_cases_requires_replay_assertion")
    try:
        image = None if args.image_digest is None else image_digest(args.image_digest)
    except ValueError:
        raise SystemExit("invalid_image_digest") from None
    pilot = _pilot_spend(args.pilot_spend_usd)
    # Refuse before anything is written: the isolated path never falls back to a keyed child.
    if args.isolated and not detector_sandbox_available():
        raise SystemExit("isolated_sandbox_unavailable")
    output = _outside_repository(args.output, "output_inside_repository")
    cap = _cap(args.run_cap_usd)
    try:
        manifest = args.manifest.expanduser().resolve()
        load_manifest(manifest)
    except ManifestError as error:
        raise SystemExit(f"manifest_error: {error}") from None
    with tempfile.TemporaryDirectory(prefix="qa-model-dry-") as dry:
        if args.dry_run:
            key = Path(dry) / "mock-key"
            key.write_text("sk-mock-dry-run-not-a-real-key-000000\n")
            key.chmod(0o600)
            ledger = Path(dry) / "ledger.sqlite3"
            plant = args.plant_cases
            worker: WorkerFactory | Isolated = (
                isolated_worker(
                    LiveOpenAIModel(key, transport=_mock_provider(args.credit_basis, plant=plant)),
                    args.credit_basis,
                )
                if args.isolated
                else _mock_worker(key, args.credit_basis, plant=plant, model=args.model)
            )
            worker = _plant_invalid(worker) if plant else worker
            if mix is not None:
                worker = _mixed_worker(
                    {j: _mock_worker(key, args.credit_basis, model=m) for j, m in mix.items()}
                )
        else:
            if args.key_file is None or not args.key_file.expanduser().is_file():
                raise SystemExit("key_file_missing")
            if args.ledger is None:
                raise SystemExit("ledger_required")
            # Refuse a missing, shared or malformed key file before any trial starts.
            model = LiveOpenAIModel(args.key_file.expanduser().resolve(), model=args.model)
            ledger = _outside_repository(args.ledger, "ledger_inside_repository")
            # Isolated: this process's model is the only holder of the key. Otherwise each
            # journey's child process is given the key file's path and reads it itself.
            worker = (
                isolated_worker(model, args.credit_basis)
                if args.isolated
                else process_worker(
                    args.key_file.expanduser().resolve(), args.credit_basis, args.model
                )
            )
            if mix is not None:
                path = args.key_file.expanduser().resolve()
                worker = _mixed_worker(
                    {j: process_worker(path, args.credit_basis, m) for j, m in mix.items()}
                )
        try:
            summary = asyncio.run(
                evaluate(
                    manifest,
                    output,
                    repetitions=args.repetitions,
                    seed=args.seed,
                    ledger=ledger,
                    run_cap_microusd=cap,
                    worker=worker,
                    live=not args.dry_run,
                    widths=WIDTH_PAIRS[args.widths],
                    isolated=args.isolated,
                    credit_basis=args.credit_basis,
                    pilot_spend_microusd=pilot,
                    image=image,
                    worker_lease_seconds=args.worker_lease_seconds,
                    model=args.model,
                    reliability_stops=not args.no_reliability_stops,
                    mix=mix,
                )
            )
        except Exception as error:
            # A message could carry a scenario or defect id: print the exception type only.
            raise SystemExit(f"model_eval_failed: {type(error).__name__}") from None
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 2 if summary.get("halted") is not None else 0


if __name__ == "__main__":
    sys.exit(main())
