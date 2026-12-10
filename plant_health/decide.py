from __future__ import annotations

from dataclasses import dataclass

from .config import HEALTHY_THRESHOLD_DEFAULT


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
