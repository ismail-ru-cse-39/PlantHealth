from __future__ import annotations

from pathlib import Path

from .config import project_home
from .data_layout import (
    ensure_layout,
    load_split,
    moisture_samples,
    read_moisture_rows,
    refresh_calibration,
    update_split,
)
from .decide import final_decision
from .leaf_model import score_leaf, train_leaf
from .moisture_model import fit_moisture, load_moisture_model, predict_moisture, save_moisture_model


def train_project(home: Path | None = None, epochs: int = 6, pretrained: bool = True) -> None:
    home = home or project_home()
    ensure_layout(home)
    update_split(home)
    rows = read_moisture_rows(home)
    calibration = refresh_calibration(home, rows)
    samples = moisture_samples(home, rows, calibration)
    split = load_split(home)
    trainable = [sample for sample in samples if split["moisture"].get(sample["id"]) != "test"]
    moisture = fit_moisture(trainable)
    save_moisture_model(home, moisture)
    print(f"Moisture model: {moisture['kind']} from {len(trainable)} readings")
    from .data_layout import list_leaf_images

    if list_leaf_images(home):
        leaf = train_leaf(home, epochs=epochs, pretrained=pretrained)
        print(
            f"Leaf model saved. Validation macro F1 {leaf['val_macro_f1']:.3f}. "
            f"Healthy probability cutoff {leaf['healthy_threshold']:.2f}."
        )
    else:
        print("No leaf photographs yet. Add images under data/leaf/<class>/ and run train again.")


def _moisture_scores(samples: list[dict], model: dict) -> dict:
    if not samples:
        return {"count": 0, "accuracy": None, "per_class": {}}
    correct = 0
    per_class: dict[str, list[int]] = {}
    for sample in samples:
        guess, _ = predict_moisture(
            model,
            sample["percent"],
            sample["delta"],
            sample["air_temp_c"],
            sample["air_humidity_pct"],
        )
        per_class.setdefault(sample["label"], [0, 0])
        per_class[sample["label"]][1] += 1
        if guess == sample["label"]:
            correct += 1
            per_class[sample["label"]][0] += 1
    return {
        "count": len(samples),
        "accuracy": correct / len(samples),
        "per_class": {label: hits / total for label, (hits, total) in per_class.items()},
    }


def test_project(home: Path | None = None) -> None:
    home = home or project_home()
    ensure_layout(home)
    update_split(home)
    rows = read_moisture_rows(home)
    calibration = refresh_calibration(home, rows)
    samples = moisture_samples(home, rows, calibration)
    split = load_split(home)
    heldout = [sample for sample in samples if split["moisture"].get(sample["id"]) == "test"]
    moisture = _moisture_scores(heldout, load_moisture_model(home))
    try:
        leaf = score_leaf(home, "test")
    except FileNotFoundError as exc:
        print(exc)
        leaf = {"count": 0, "accuracy": None, "macro_f1": None, "per_class": {}}
    print(f"Leaf test photographs: {leaf['count']}")
    if leaf["count"]:
        print(f"Leaf accuracy {leaf['accuracy']:.3f}  macro F1 {leaf['macro_f1']:.3f}")
        for name, recall in leaf["per_class"].items():
            print(f"  {name} recall {recall:.3f}")
    print(f"Moisture test readings: {moisture['count']}")
    if moisture["count"]:
        print(f"Moisture accuracy {moisture['accuracy']:.3f}")
        for name, recall in moisture["per_class"].items():
            print(f"  {name} recall {recall:.3f}")
    fused_total = 0
    fused_correct = 0
    from .data_layout import data_file, read_leaf_image
    from .leaf_model import load_leaf_model, predict_leaf

    paired = [sample for sample in heldout if sample["image"] and sample["leaf_label"]]
    if paired:
        try:
            model, threshold = load_leaf_model(home)
        except FileNotFoundError as exc:
            print(exc)
            model = None
            threshold = 0.60
        moisture_model = load_moisture_model(home)
        if model is not None:
            for sample in paired:
                path = data_file(home, sample["image"])
                if not path.is_file():
                    print(f"Skipping {sample['image']}: photograph is missing.")
                    continue
                image = read_leaf_image(path)
                leaf_class, probability, _ = predict_leaf(model, image)
                moisture_class, _ = predict_moisture(
                    moisture_model,
                    sample["percent"],
                    sample["delta"],
                    sample["air_temp_c"],
                    sample["air_humidity_pct"],
                )
                decision = final_decision(
                    leaf_class,
                    probability,
                    moisture_class,
                    sample["percent"],
                    threshold,
                )
                expected = "Healthy" if sample["leaf_label"] == "Healthy" and sample["label"] == "Adequate" else "Not healthy"
                fused_total += 1
                fused_correct += int(decision.label == expected)
    print(f"Health decisions on held-out pairs: {fused_total}")
    if fused_total:
        print(f"Health accuracy {fused_correct / fused_total:.3f}")
