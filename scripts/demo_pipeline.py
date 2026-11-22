"""End-to-end pipeline demo: detector -> candidate -> verifier -> gate -> report.

    uv run python -m scripts.demo_pipeline [--out DIR]

The detector here is SCRIPTED (it activates fixed controls in order). It stands in for a
model so the demo runs offline and free; it is not evidence of agent quality. Two scenarios:

1. seeded: the shop has `cart.total_ignores_quantity`; the detector's claim is reproduced.
2. clean: the shop is healthy; the same kind of claim is rejected as not reproduced.
"""

import argparse
import asyncio
import socket
import tempfile
import threading
import time
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

import uvicorn
from fastapi import FastAPI

from benchmark.shop.app import create_shop
from benchmark.shop.controls import SHOP_CONTROLS
from benchmark.shop.oracles import SHOP_ORACLES
from src.browser.gateway import Scope
from src.browser.tools import gateway_factory
from src.reporting.report import build_report, render_markdown
from src.verification.candidates import candidate_from_evidence
from src.verification.gate import Gate, GateOutcome
from src.verification.verifier import VerdictSigner, Verifier

SECRETS = {"qa_password": "demo-password"}  # synthetic fixture credential


@contextmanager
def _serve(app: FastAPI) -> Iterator[str]:
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("server_failed_to_start")
            time.sleep(0.01)
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        listener.close()


async def _scenario(
    root: Path, defects: frozenset[str], controls: tuple[str, ...], title: str
) -> GateOutcome:
    shop = create_shop(defects)
    job = uuid4()
    with _serve(shop.admin) as admin, _serve(shop.app) as site:
        scope = Scope(origin=site)
        opened = gateway_factory(
            scope=scope,
            artifacts=root / "detector",
            secrets=SECRETS,
            controls=SHOP_CONTROLS["cart"],
        )
        assignment = type("Assignment", (), {"job_id": job, "attempt": 1, "origin": site})()
        last: dict[str, Any] = {}
        async with opened(assignment) as tools:
            for control in controls:
                last = await tools.activate(control)
                print(f"  detector: {control} -> {(last['text'] or '').splitlines()[0]}")
        candidate = candidate_from_evidence(
            artifacts=root / "detector",
            job_id=job.hex,
            attempt=1,
            finding_id="f1",
            journey="cart",
            title=title,
            claim=(last["text"] or "")[:200],
            evidence_ref=last["evidence_ref"],
        )

        def post_reset() -> None:
            # Reset through the admin port, exactly as an evaluation runner would.
            request = urllib.request.Request(f"{admin}/reset", method="POST")
            with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
                response.read()

        async def reset() -> None:
            await asyncio.to_thread(post_reset)

        signer = VerdictSigner.generate()
        verifier = Verifier(
            scope=scope,
            detector_artifacts=root / "detector",
            verifier_artifacts=root / "verifier",
            secrets=SECRETS,
            oracles=SHOP_ORACLES,
            reset=reset,
            signer=signer,
        )
        verdict = await verifier.verify(candidate)
        print(f"  verifier: {verdict.verdict} ({', '.join(verdict.oracles_run)})")
        return Gate(signer).publish(job.hex, [candidate], [verdict])


async def run_demo(out: Path) -> dict[str, dict[str, list[str]]]:
    summary: dict[str, dict[str, list[str]]] = {}
    cases = {
        "seeded": (
            frozenset({"cart.total_ignores_quantity"}),
            ("find_ceramic_mug", "add_ceramic_mug", "set_mug_quantity_two"),
            "Cart total ignores quantity",
        ),
        "clean": (
            frozenset(),
            ("find_ceramic_mug", "add_ceramic_mug", "set_mug_quantity_two"),
            "Cart total ignores quantity",
        ),
    }
    for name, (defects, controls, title) in cases.items():
        print(f"Scenario {name}: {len(defects)} seeded defect(s)")
        outcome = await _scenario(out / name, defects, controls, title)
        report = build_report(outcome, detector_artifacts=out / name / "detector")
        (out / f"{name}-report.md").write_text(render_markdown(report), encoding="utf-8")
        summary[name] = {
            "verified": [p.verdict.oracle_id or "" for p in outcome.verified],
            "unresolved": [u.reason for u in outcome.unresolved],
        }
        print(f"  gate: {summary[name]}\n  report: {out / f'{name}-report.md'}\n")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix="qa-demo-"))
    out.mkdir(parents=True, exist_ok=True)
    print("Detector is scripted (no model). Artifacts:", out)
    asyncio.run(run_demo(out))


if __name__ == "__main__":
    main()
