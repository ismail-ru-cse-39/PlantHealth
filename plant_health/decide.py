from __future__ import annotations

from dataclasses import dataclass
import csv
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import HEALTHY_THRESHOLD_DEFAULT, data_dir


@dataclass(frozen=True)
class Decision:
    label: str
    leaf_class: str
    leaf_probability: float
    moisture_class: str
    moisture_percent: float | None

    def render(self) -> str:
        if self.moisture_percent is None:
            moisture = self.moisture_class
        else:
            moisture = f"{self.moisture_class}, {self.moisture_percent:.0f}%"
        return (
            f"{self.label}\n"
            f"Leaf: {self.leaf_class} ({self.leaf_probability:.2f})\n"
            f"Moisture: {moisture}"
        )


@dataclass(frozen=True)
class StateResult:
    label: str
    reason: str
    override_active: bool = False


class StateEngine:
    """Priority-ordered plant state with hysteresis and timed manual override."""

    def __init__(
        self,
        moisture_stale_seconds: float = 15,
        leaf_stale_seconds: float = 660,
        hysteresis: int = 3,
        override_seconds: float = 30,
    ):
        self.moisture_stale_seconds = moisture_stale_seconds
        self.leaf_stale_seconds = leaf_stale_seconds
        self.hysteresis = hysteresis
        self.override_seconds = override_seconds
        self.current = "UNKNOWN"
        self._candidate: str | None = None
        self._candidate_count = 0
        self._override_state: str | None = None
        self._override_until = 0.0

    @property
    def override_active(self) -> bool:
        return self._override_state is not None and time.time() < self._override_until

    def set_override(self, state: str, now: float | None = None) -> bool:
        if state not in ("HEALTHY", "NEEDS_ATTENTION", "UNKNOWN"):
            return False
        now = time.time() if now is None else now
        self._override_state = state
        self._override_until = now + self.override_seconds
        if state != self.current:
            self.current = state
            self._candidate = None
            self._candidate_count = 0
        return True

    def evaluate(
        self,
        moisture_class: str | None,
        moisture_timestamp: float | None,
        leaf_class: str | None,
        leaf_probability: float | None,
        leaf_timestamp: float | None,
        healthy_threshold: float = HEALTHY_THRESHOLD_DEFAULT,
        now: float | None = None,
    ) -> StateResult:
        now = time.time() if now is None else now
        if self._override_state is not None and now < self._override_until:
            return StateResult(self._override_state, "Manual override active", True)
        if self._override_state is not None:
            self._override_state = None
            self._override_until = 0.0

        if (
            moisture_class is None
            or moisture_timestamp is None
            or now - moisture_timestamp > self.moisture_stale_seconds
            or leaf_class is None
            or leaf_probability is None
            or leaf_timestamp is None
            or now - leaf_timestamp > self.leaf_stale_seconds
        ):
            desired = "UNKNOWN"
            reason = "Required reading missing or stale"
            self.current = desired
            self._candidate = None
            self._candidate_count = 0
            return StateResult(desired, reason)
        elif moisture_class in ("Dry", "Wet"):
            desired = "NEEDS_ATTENTION"
            reason = f"Moisture is {moisture_class}"
        elif leaf_probability < healthy_threshold:
            desired = "UNKNOWN"
            reason = "Leaf probability is below cutoff"
        elif leaf_class != "Healthy":
            desired = "NEEDS_ATTENTION"
            reason = f"Leaf is {leaf_class}"
        else:
            desired = "HEALTHY"
            reason = "Leaf is Healthy and moisture is Adequate"

        if desired == self.current:
            self._candidate = None
            self._candidate_count = 0
            return StateResult(desired, reason)

        if desired == self._candidate:
            self._candidate_count += 1
        else:
            self._candidate = desired
            self._candidate_count = 1
        if self._candidate_count >= self.hysteresis:
            self.current = desired
            self._candidate = None
            self._candidate_count = 0
        return StateResult(self.current, f"{reason}; confirming change")

    def log_change(self, home: Path, result: StateResult) -> None:
        path = data_dir(home) / "live" / "state_log.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        new_file = not path.exists()
        with path.open("a", newline="") as handle:
            fields = ("timestamp", "state", "reason", "override")
            writer = csv.DictWriter(handle, fieldnames=fields)
            if new_file:
                writer.writeheader()
            writer.writerow({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "state": result.label,
                "reason": result.reason,
                "override": str(result.override_active).lower(),
            })


def final_decision(
    leaf_class: str,
    leaf_probability: float,
    moisture_class: str,
    moisture_percent: float | None = None,
    healthy_threshold: float = HEALTHY_THRESHOLD_DEFAULT,
) -> Decision:
    """Healthy only when the leaf is confidently Healthy and the soil is Adequate."""
    confident_healthy = leaf_class == "Healthy" and leaf_probability >= healthy_threshold
    shown_leaf = "Uncertain" if leaf_class == "Healthy" and not confident_healthy else leaf_class
    label = "Healthy" if confident_healthy and moisture_class == "Adequate" else "Not healthy"
    return Decision(label, shown_leaf, leaf_probability, moisture_class, moisture_percent)
