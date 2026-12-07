"""Fixed worker failure codes. Never carry exception text across the process boundary."""

from enum import StrEnum


class Diagnostic(StrEnum):
    PROCESS_FAILED = "worker_process_failed"
    SETUP_FAILED = "worker_setup_failed"
    EXECUTION_FAILED = "worker_execution_failed"
    RESULT_FAILED = "worker_result_invalid"
    DEPENDENCY_FAILED = "dependency_failed"
    PROVIDER_REQUEST_FAILED = "provider_request_failed"
    PROVIDER_REQUEST_REJECTED = "provider_request_rejected"
    PROVIDER_AUTHENTICATION = "provider_authentication_failed"
    PROVIDER_PERMISSION = "provider_permission_denied"
    PROVIDER_MODEL = "provider_model_unavailable"
    PROVIDER_QUOTA = "provider_quota_exhausted"
    PROVIDER_LIMIT = "provider_limit_exceeded"
    PROVIDER_RATE_LIMIT = "provider_rate_limited"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    PROVIDER_TIMEOUT = "provider_timeout"
    PROVIDER_RESPONSE_INVALID = "malformed_provider_response"
    PROVIDER_RESPONSE_INCOMPLETE = "provider_response_incomplete"
    PROVIDER_NO_TOOL_CALL = "provider_no_tool_call"
    PROVIDER_MULTIPLE_TOOL_CALLS = "provider_multiple_tool_calls"
    PROVIDER_MODEL_MISMATCH = "provider_model_mismatch"
    PROVIDER_RESPONSE_TOO_LARGE = "provider_response_too_large"
    PROVIDER_REQUEST_ID_INVALID = "invalid_provider_request_id"
    INSUFFICIENT_BUDGET = "insufficient_budget"
    TOTAL_BUDGET_INSUFFICIENT = "total_budget_insufficient"
    RUN_BUDGET_INSUFFICIENT = "run_budget_insufficient"
    COST_BUDGET_EXHAUSTED = "cost_budget_exhausted"
    BROKER_BUDGET_FAILED = "broker_budget_failed"
    MODEL_REQUEST_TOO_LARGE = "model_request_too_large"

    @property
    def job_error(self) -> str:
        if self in {
            self.PROVIDER_RESPONSE_INCOMPLETE,
            self.PROVIDER_NO_TOOL_CALL,
            self.PROVIDER_MULTIPLE_TOOL_CALLS,
            self.PROVIDER_MODEL_MISMATCH,
        }:
            # The attempt diagnostic and evaluation trace carry the specific reason.
            # Existing product job pages keep their stable provider-reply category.
            return self.PROVIDER_RESPONSE_INVALID.value
        if self in {
            self.PROCESS_FAILED,
            self.SETUP_FAILED,
            self.EXECUTION_FAILED,
            self.RESULT_FAILED,
        }:
            return "worker_failed"
        return self.value


class WorkerFailure(RuntimeError):
    def __init__(self, diagnostic: Diagnostic, returncode: int | None = None):
        super().__init__(diagnostic.value)
        self.diagnostic = diagnostic
        self.returncode = returncode
