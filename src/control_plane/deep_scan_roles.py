"""Deep Scan product perspectives. Study and Solo prompts are defined elsewhere."""

from collections.abc import Mapping
from dataclasses import dataclass

from src.control_plane.models import Journey


@dataclass(frozen=True)
class Perspective:
    name: str
    responsibility: str | None
    priorities: Mapping[Journey, str]

    def objective(self, journey: Journey) -> str:
        identity = f"{self.name} ({self.responsibility})" if self.responsibility else self.name
        return (
            f"You are {identity}, independently testing the {journey} journey. "
            f"{self.priorities[journey]} "
            "Choose authorized controls and compare observations with the public properties. "
            "Report an exact assertion for a contradiction and cite its evidence action. "
            "Use a pass only for behavior you checked."
        )

    def identity(self) -> dict[str, str | None]:
        return {"name": self.name, "responsibility": self.responsibility}


PERSPECTIVES = (
    Perspective(
        "Explorer",
        "Functional Testing",
        {
            "login": "Start with valid sign-in and confirm the account becomes accessible.",
            "search": "Start with an ordinary query. Check that matching products and prices appear.",
            "cart": "Start with a normal shopping flow: add an item, change its quantity, and check totals.",
        },
    ),
    Perspective(
        "Challenger",
        "Edge Case Testing",
        {
            "login": "Prioritize invalid credentials. Check the rejection and try recovery with valid credentials.",
            "search": "Prioritize blank and unmatched queries. Check feedback and recovery with a valid query.",
            "cart": "Prioritize an empty cart and invalid quantities. Check how the cart handles boundary changes.",
        },
    ),
    Perspective(
        "Inspector",
        "Consistency Testing",
        {
            "login": "Compare account access before sign-in and through sign-out. Check that session state follows each transition.",
            "search": "Compare equivalent queries with different letter case. Revisit results to check stable product lists and prices.",
            "cart": "Compare quantities and totals across navigation. Reopen the cart after changes and check that state agrees.",
        },
    ),
)


def _legacy_tester(number: int, priority: str) -> Perspective:
    return Perspective(
        f"Independent Tester {number}",
        None,
        {"cart": priority, "login": priority, "search": priority},
    )


LEGACY_PERSPECTIVES = (
    _legacy_tester(1, "Start with the journey's core functionality."),
    _legacy_tester(
        2, "Pay particular attention to whether state stays consistent across controls."
    ),
    _legacy_tester(3, "Consider boundary cases available through the controls."),
)
