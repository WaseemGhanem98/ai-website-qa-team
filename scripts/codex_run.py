"""Run the Codex CLI production harness once, live, on a fresh loopback shop (issue #5).

This spends real money. On 2026-12-04 Elad approved OpenAI `gpt-5.4-mini-2026-03-17` for this
harness: the loopback shop only, at most $1 per run and $3 in total, inside the project's $25.
The ledger enforces both caps before each request is sent.

Start it only through `scripts/codex_host.sh live`, which runs it in the Linux host container.
The key arrives on stdin and stays in this supervisor process. The Codex CLI runs in a
bubblewrap sandbox with no network, and reaches the provider only through the broker's Unix
socket. The broker holds the key, rewrites each request and checks each streamed item.

The receipt holds counts, codes, costs and verdicts. It holds no key, prompt, page text or
model output.
"""

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from benchmark.shop.app import create_shop
from benchmark.shop.assertions import SHOP_ASSERTIONS
from benchmark.shop.detector import SECRETS
from benchmark.shop.oracles import SHOP_ORACLES
from scripts.loopback import serve_loopback
from src.browser.gateway import Scope
from src.control_plane.budget import Account, BudgetLedger
from src.control_plane.engine import ControlPlane
from src.control_plane.models import JobRequest, State
from src.control_plane.store import Store
from src.harnesses import codex_cli as codex
from src.harnesses.codex_worker import LABEL, CodexProductionWorker
from src.verification.candidates import candidate_from_evidence
from src.verification.gate import Gate
from src.verification.verifier import VerdictSigner, Verifier

TENANT = "codexlive"
RUN = "codex-live-20261204"
JOB_CAP_MICROUSD = 1_000_000  # $1 per run
RUN_CAP_MICROUSD = 3_000_000  # $3 for every run of this harness
SEEDED = "cart.total_ignores_quantity"


def key_from_stdin() -> str:
    """One line on stdin, checked like `read_key_file` checks the key file's contents."""
    key = sys.stdin.readline().strip()
    if not key.isascii() or not 20 <= len(key) <= 400 or any(c.isspace() for c in key):
        raise SystemExit("ai_key_invalid")
    return key


async def run(*, seeded: bool, ledger_path: Path, upstream: codex.Upstream) -> dict[str, object]:
    binary = codex.CodexBinary(Path(os.environ["QA_CODEX_BINARY"]))
    ledger = BudgetLedger(str(ledger_path))
    started = time.time()
    with TemporaryDirectory(prefix="codex-run-") as scratch:
        root = Path(scratch)
        shop = create_shop(frozenset([SEEDED] if seeded else []))
        with serve_loopback(shop.app) as origin, serve_loopback(shop.admin) as admin:
            # One persistent file for jobs and ledger: an attempt-bound hold is checked against
            # the attempt row, and the $3 run cap must span every run.
            store = Store(str(ledger_path))
            job = store.create(
                JobRequest(target_url=origin, authorized=True, journey="cart", timeout_seconds=120)
            )
            account = Account(TENANT, job.id, RUN)
            ledger.configure(account, job_cap=JOB_CAP_MICROUSD, run_cap=RUN_CAP_MICROUSD)
            artifacts = root / "detector"
            worker = CodexProductionWorker(
                store=store,
                origin=origin,
                artifacts=artifacts,
                binary=binary,
                upstream=upstream,
                ledger=ledger,
                account_for=lambda _job: account,
            )
            plane = ControlPlane(store)
            plane.register(worker)
            finished = await plane.process_one()
            assert finished is not None

            verdicts: list[dict[str, object]] = []
            verified = 0
            result = finished.result
            if finished.state == State.COMPLETED and result is not None:
                assert result.detector_label == LABEL

                async def reset() -> None:
                    async with httpx.AsyncClient(trust_env=False, timeout=5) as client:
                        (await client.post(f"{admin}/reset")).raise_for_status()

                signer = VerdictSigner.generate()
                verifier = Verifier(
                    scope=Scope(origin=origin),
                    detector_artifacts=artifacts,
                    verifier_artifacts=root / "verifier",
                    secrets=SECRETS,
                    oracles=SHOP_ORACLES,
                    reset=reset,
                    signer=signer,
                    credit_basis="replay_assertion",
                    assertions=SHOP_ASSERTIONS,
                )
                candidates, signed = [], []
                for finding in result.findings:
                    candidate = candidate_from_evidence(
                        artifacts=artifacts,
                        job_id=job.id,
                        attempt=finished.attempt,
                        journey="cart",
                        finding_id=finding.finding_id,
                        title=finding.title,
                        claim=finding.claim,
                        evidence_ref=finding.evidence_ref,
                        assertion=finding.assertion,
                    )
                    verdict = await verifier.verify(candidate)
                    candidates.append(candidate)
                    signed.append(verdict)
                    verdicts.append({"verdict": verdict.verdict, "reason": verdict.reason})
                gated = Gate(signer, credit_basis="replay_assertion").publish(
                    job.id, candidates, signed
                )
                verified = len(gated.verified)

            usage = ledger.job_usage(account)
            _, run_total = ledger.totals(account)
            receipt = worker.receipt(job.id)
            return {
                "issue": 5,
                "harness": LABEL,
                "codex_cli": codex.CODEX_VERSION,
                "model": codex.MODEL,
                "shop": f"seeded: {SEEDED}" if seeded else "clean",
                "started": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(started)),
                "seconds": round(time.time() - started, 1),
                "job_state": finished.state.value,
                "job_error": finished.error_code,
                "worker_code": worker.failure_code(job.id),
                "cli_exit_code": receipt.exit_code if receipt else None,
                "provider_requests": usage.requests,
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "settled_microusd": usage.settled_microusd,
                "uncertain_microusd": usage.uncertain_microusd,
                "run_total_microusd": run_total,
                "steps": result.reproduction_steps if result else [],
                "findings": len(result.findings) if result else 0,
                "verdicts": verdicts,
                "verified": verified,
            }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("shop", choices=["seeded", "clean"])
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    upstream = codex.Upstream(key=key_from_stdin())
    receipt = asyncio.run(
        run(seeded=args.shop == "seeded", ledger_path=args.ledger, upstream=upstream)
    )
    text = json.dumps(receipt, indent=2)
    stamp = time.strftime("%Y%m%dT%H%M%S")
    (args.out / f"codex-{args.shop}-{stamp}.json").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
