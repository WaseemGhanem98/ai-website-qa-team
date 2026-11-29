"""Authenticated evidence from a separately trusted broker, not a provider invoice."""

import hashlib
import hmac
import json
from dataclasses import asdict, dataclass

from src.control_plane.policy_db import identifier, nonnegative


@dataclass(frozen=True)
class UsageReceipt:
    reservation: str
    tenant: str
    job: str
    run: str
    attempt: int
    approval: str
    provider: str
    model: str
    rate_version: str
    project: str
    upstream_id: str
    input_tokens: int
    output_tokens: int

    def __post_init__(self) -> None:
        for label in (
            self.reservation,
            self.tenant,
            self.job,
            self.run,
            self.approval,
            self.provider,
            self.model,
            self.rate_version,
            self.project,
            self.upstream_id,
        ):
            identifier(label)
        for quantity in (self.attempt, self.input_tokens, self.output_tokens):
            nonnegative(quantity)
        if self.attempt == 0:
            raise ValueError("invalid_receipt_attempt")

    def _canonical(self) -> bytes:
        payload = json.dumps(asdict(self), sort_keys=True, separators=(",", ":")).encode("ascii")
        return b"qa-provider-usage:v1\0" + payload

    def sign(self, key: bytes) -> str:
        if len(key) < 32:
            raise ValueError("receipt_key_too_short")
        return hmac.digest(key, self._canonical(), "sha256").hex()

    def digest(self) -> str:
        return hashlib.sha256(self._canonical()).hexdigest()
