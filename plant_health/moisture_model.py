from __future__ import annotations

from pathlib import Path

import numpy as np

from .config import MOISTURE_CLASSES, SEED, model_dir
from .data_layout import save_json, load_json


def model_path(home: Path) -> Path:
    return model_dir(home) / "moisture_model.json"


def _features(sample: dict) -> list[float]:
    return [
        float(sample["percent"]),
        float(sample["delta"]),
        float(sample["air_temp_c"]),
        float(sample["air_humidity_pct"]),
    ]


def fit_moisture(samples: list[dict]) -> dict:
    labelled = [sample for sample in samples if sample.get("label")]
    present = [label for label in MOISTURE_CLASSES if any(sample["label"] == label for sample in labelled)]
    if len(present) < 2 or len(labelled) < 4:
        return {
            "kind": "thresholds",
            "classes": list(MOISTURE_CLASSES),
            "dry_below": 30.0,
            "wet_above": 70.0,
        }
    class_index = {label: index for index, label in enumerate(present)}
    features = np.asarray([_features(sample) for sample in labelled], dtype=np.float64)
    mean = features.mean(axis=0)
    std = features.std(axis=0)
    std[std < 1e-6] = 1.0
    scaled = (features - mean) / std
    targets = np.zeros((len(labelled), len(present)), dtype=np.float64)
    for row, sample in enumerate(labelled):
        targets[row, class_index[sample["label"]]] = 1.0
    rng = np.random.default_rng(SEED)
    weights = rng.normal(0.0, 0.01, size=(len(present), scaled.shape[1]))
    bias = np.zeros(len(present), dtype=np.float64)
    learning_rate = 0.2
    penalty = 1e-2
    for _ in range(600):
        logits = scaled @ weights.T + bias
        logits -= logits.max(axis=1, keepdims=True)
        exp_scores = np.exp(logits)
        probs = exp_scores / exp_scores.sum(axis=1, keepdims=True)
        gradient = (probs - targets) / len(labelled)
        weights -= learning_rate * (gradient.T @ scaled + penalty * weights)
        bias -= learning_rate * gradient.sum(axis=0)
    return {
        "kind": "logistic",
        "classes": present,
        "mean": mean.tolist(),
        "std": std.tolist(),
        "weights": weights.tolist(),
        "bias": bias.tolist(),
    }


def save_moisture_model(home: Path, payload: dict) -> None:
    model_dir(home).mkdir(parents=True, exist_ok=True)
    save_json(model_path(home), payload)


def load_moisture_model(home: Path) -> dict:
    payload = load_json(model_path(home), None)
    if not payload:
        return {"kind": "thresholds", "classes": list(MOISTURE_CLASSES), "dry_below": 30.0, "wet_above": 70.0}
    return payload


def predict_moisture(payload: dict, percent: float, delta: float = 0.0, air_temp_c: float = 0.0, air_humidity_pct: float = 0.0):
    if payload.get("kind") != "logistic":
        dry_below = float(payload.get("dry_below", 30.0))
        wet_above = float(payload.get("wet_above", 70.0))
        if percent < dry_below:
            label = "Dry"
        elif percent > wet_above:
            label = "Wet"
        else:
            label = "Adequate"
        return label, 1.0
    mean = np.asarray(payload["mean"], dtype=np.float64)
    std = np.asarray(payload["std"], dtype=np.float64)
    std = np.where(np.abs(std) < 1e-6, 1.0, std)
    weights = np.asarray(payload["weights"], dtype=np.float64)
    bias = np.asarray(payload["bias"], dtype=np.float64)
    features = (np.asarray([percent, delta, air_temp_c, air_humidity_pct], dtype=np.float64) - mean) / std
    logits = weights @ features + bias
    logits -= logits.max()
    exp_scores = np.exp(logits)
    probs = exp_scores / exp_scores.sum()
    index = int(probs.argmax())
    return payload["classes"][index], float(probs[index])
