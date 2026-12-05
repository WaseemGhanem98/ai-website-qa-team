"""What one isolated detector attempt may do. Trusted code fixes it per journey.

The broker composes every prompt from this: the first message is the objective, the tools
offer exactly these controls and assertion properties, and the turn, action and time limits
bound the attempt. The sandboxed worker is told the same through its config, but nothing it
sends can widen any of it.
"""

from dataclasses import dataclass

from benchmark.shop.controls import SHOP_CONTROLS, Control
from src.harnesses.detector_ipc import (
    CART_ASSERTION,
    CART_OBJECTIVE,
    MAX_ISOLATED_TURNS,
    MAX_TURNS,
)
from src.harnesses.live_shop import TEST_PLANS

# The in-process live harness's limits (live_shop.live_factory). The evaluation's isolated
# detector must be the same detector, so a test pins the two together.
EVALUATION_TURNS = 16
EVALUATION_ACTIONS = 14
EVALUATION_SECONDS = 120.0


@dataclass(frozen=True)
class IsolatedJourney:
    journey: str
    objective: str
    controls: tuple[str, ...]
    assertions: tuple[str, ...] = ()
    max_turns: int = MAX_TURNS
    max_actions: int = MAX_TURNS - 1
    max_seconds: float = 60.0

    def __post_init__(self) -> None:
        offered = SHOP_CONTROLS.get(self.journey)
        if offered is None:
            raise ValueError("isolated_journey_denied")
        if (
            not self.controls
            or len(set(self.controls)) != len(self.controls)
            or not set(self.controls) <= offered.keys()
        ):
            raise ValueError("isolated_control_denied")
        if self.assertions not in ((), (CART_ASSERTION,)) or (
            self.assertions and self.journey != "cart"
        ):
            raise ValueError("isolated_assertion_denied")
        if (
            not 1 <= len(self.objective) <= 500
            or not 1 <= self.max_actions < self.max_turns <= MAX_ISOLATED_TURNS
            or not 0 < self.max_seconds <= 120
        ):
            raise ValueError("invalid_isolated_journey")

    def shop_controls(self) -> dict[str, Control]:
        """The gateway's action sequences for exactly this journey's controls."""
        offered = SHOP_CONTROLS[self.journey]
        return {name: offered[name] for name in self.controls}


def cart_journey(controls: tuple[str, ...]) -> IsolatedJourney:
    """The original isolated Cart attempt: the team objective and the public assertion."""
    return IsolatedJourney("cart", CART_OBJECTIVE, controls, (CART_ASSERTION,))


def evaluation_journey(journey: str) -> IsolatedJourney:
    """One journey of the AI-model evaluation: its test plan and all its shop controls."""
    if journey not in TEST_PLANS:
        raise ValueError("isolated_journey_denied")
    return IsolatedJourney(
        journey,
        TEST_PLANS[journey],
        tuple(SHOP_CONTROLS[journey]),
        max_turns=EVALUATION_TURNS,
        max_actions=EVALUATION_ACTIONS,
        max_seconds=EVALUATION_SECONDS,
    )
