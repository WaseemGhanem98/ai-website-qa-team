"""Public defect catalog. Which defects are active in an evaluation lives in the hidden manifest."""

from dataclasses import dataclass
from typing import Literal

Journey = Literal["login", "search", "cart"]


@dataclass(frozen=True)
class Defect:
    id: str
    journey: Journey
    oracle: str
    summary: str


DEFECTS: dict[str, Defect] = {
    d.id: d
    for d in (
        Defect(
            "login.valid_rejected",
            "login",
            "login.valid_credentials_grant_access",
            "Valid credentials are rejected.",
        ),
        Defect(
            "login.wrong_password_accepted",
            "login",
            "login.invalid_password_rejected",
            "Any password is accepted for a known user.",
        ),
        Defect(
            "login.logout_keeps_session",
            "login",
            "login.logout_ends_session",
            "Logging out leaves the session signed in.",
        ),
        Defect(
            "search.case_sensitive",
            "search",
            "search.case_insensitive_match",
            "Search only matches the exact letter case.",
        ),
        Defect(
            "search.drops_last_result",
            "search",
            "search.returns_all_matches",
            "Search omits the last matching product.",
        ),
        Defect(
            "search.empty_query_error",
            "search",
            "search.empty_query_prompts",
            "An empty query returns a server error instead of a prompt.",
        ),
        Defect(
            "search.no_results_message_missing",
            "search",
            "search.no_results_message",
            "A query with no matches shows no message.",
        ),
        Defect(
            "cart.total_ignores_quantity",
            "cart",
            "cart.total_reflects_quantity",
            "The cart total ignores item quantities.",
        ),
        Defect(
            "cart.remove_wrong_item",
            "cart",
            "cart.remove_removes_selected_item",
            "Removing an item removes a different item.",
        ),
        Defect(
            "cart.negative_quantity_accepted",
            "cart",
            "cart.rejects_non_positive_quantity",
            "Zero or negative quantities are accepted.",
        ),
        Defect(
            "cart.not_persisted",
            "cart",
            "cart.persists_across_pages",
            "The cart empties after visiting another page.",
        ),
        Defect(
            "cart.discount_applied_twice",
            "cart",
            "cart.discount_applied_once",
            "The discount code is applied twice.",
        ),
    )
}
