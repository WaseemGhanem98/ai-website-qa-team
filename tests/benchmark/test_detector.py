"""Baseline detector: generic QA checks only, no oracle or defect knowledge."""

import ast
from pathlib import Path

import pytest

from benchmark.shop.app import create_shop
from benchmark.shop.defects import DEFECTS
from benchmark.shop.detector import BaselineDetector
from src.control_plane.models import Job, JobRequest, State
from src.verification.candidates import candidate_from_evidence
from tests.conftest import benchmark_server

JOB = "d" * 32
MISSED = {"search.drops_last_result", "cart.discount_applied_twice"}


def job(origin: str, journey: str) -> Job:
    return Job(
        id=JOB,
        request=JobRequest(target_url=origin, authorized=True, journey=journey),
        state=State.RUNNING,
        attempt=1,
        worker="baseline",
        error_code=None,
        result=None,
        trace=[],
    )


async def run(tmp_path: Path, journey: str, *defects: str):
    shop = create_shop(frozenset(defects))
    with benchmark_server(app=shop.app) as site:
        return await BaselineDetector(site, tmp_path).start(job(site, journey))


def test_detector_never_imports_hidden_knowledge():
    source = Path("benchmark/shop/detector.py").read_text()
    imported = {
        node.module
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert not imported & {
        "benchmark.shop.oracles",
        "benchmark.shop.defects",
        "benchmark.shop.manifest",
        "benchmark.shop.app",
        "benchmark.shop.scoring",
        "benchmark.shop.assertions",
    }


@pytest.mark.parametrize("journey", ["login", "search", "cart"])
async def test_clean_shop_has_no_findings(tmp_path, journey):
    result = await run(tmp_path, journey)
    assert result.findings == [], result.findings
    assert result.outcome == "passed" and result.journey == journey


@pytest.mark.parametrize("defect", sorted(DEFECTS))
async def test_detection_per_seeded_defect(tmp_path, defect):
    result = await run(tmp_path, DEFECTS[defect].journey, defect)
    if defect in MISSED:
        assert result.findings == []  # documented blind spot of generic checks
    else:
        assert result.findings, f"baseline missed {defect}"
        assert result.outcome == "bug_candidate"


async def test_findings_become_valid_candidates(tmp_path):
    result = await run(tmp_path, "cart", "cart.total_ignores_quantity")
    finding = result.findings[0]
    candidate = candidate_from_evidence(
        artifacts=tmp_path,
        job_id=JOB,
        attempt=1,
        finding_id=finding.finding_id,
        journey=finding.journey,
        title=finding.title,
        claim=finding.claim,
        evidence_ref=finding.evidence_ref,
    )
    assert candidate.action_ids
