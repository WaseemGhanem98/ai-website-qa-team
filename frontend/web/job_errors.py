"""Plain-language reasons for the codes a job can end with.

The job page shows the code itself as well, so an unknown code is never hidden: it just gets
no sentence. Codes are fixed strings set by the control plane or a worker's harness, never
page or provider text.
"""

EXPLANATIONS: dict[str, str] = {
    # Set by the control plane (src/control_plane/engine.py and store.py).
    "worker_timeout": "The check ran past its time limit and was stopped.",
    "worker_failed": "The worker stopped with an error before it reported anything.",
    "worker_cancelled": "The check was cancelled before it finished.",
    "dispatcher_stopped": "The service was shutting down, so the check was stopped.",
    "attempt_limit_reached": "The check failed on every attempt it was allowed.",
    "lease_expired": "The worker stopped responding, so the check was ended.",
    # Reported by a model-backed worker's harness.
    "provider_request_failed": "The request to the AI provider failed.",
    "provider_timeout": "The AI provider did not answer in time.",
    "malformed_provider_response": "The AI provider's reply could not be read.",
    "provider_response_too_large": "The AI provider's reply was larger than allowed.",
    "invalid_provider_request_id": (
        "The AI provider's reply had no usable request ID, so its cost could not be tracked."
    ),
    "insufficient_budget": "Too little of the spending cap was left for another model call.",
    "run_budget_insufficient": (
        "Too little of the whole run's spending cap was left for another model call."
    ),
    "total_budget_insufficient": "The total Deep Scan spending limit cannot cover another call.",
    "cost_budget_exhausted": "The check reached its spending cap.",
    "broker_budget_failed": "The spending ledger failed while reserving the cost of a model call.",
    "model_request_too_large": (
        "The next request to the model was too large for its budget, so it was not sent."
    ),
    # Provider failure categories (#113).
    "provider_request_rejected": "The AI provider rejected the request as invalid.",
    "provider_authentication_failed": (
        "The AI provider did not accept the API key. Check the key the stack was started with."
    ),
    "provider_permission_denied": "The AI provider refused this key access to the request.",
    "provider_model_unavailable": "The AI provider could not find the model for this key.",
    "provider_quota_exhausted": "The AI provider account has no quota left.",
    "provider_limit_exceeded": "The AI provider refused the request because a limit was reached.",
    "provider_rate_limited": "The AI provider asked for fewer requests. Try again in a minute.",
    "provider_unavailable": "The AI provider had a server error.",
    "dependency_failed": "Something the worker needs was missing or failed to start.",
}


def explain(code: str | None) -> str | None:
    """The plain sentence for a known code, or None."""
    if code is None:
        return None
    return EXPLANATIONS.get(code)
