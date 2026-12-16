from __future__ import annotations

import csv
import json
import random
from pathlib import Path

from .config import CSV_FIELDS, LEAF_CLASSES, MOISTURE_CLASSES, SEED, data_dir

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
LEAF_CANON = {name.lower(): name for name in LEAF_CLASSES}
MOISTURE_CANON = {name.lower(): name for name in MOISTURE_CLASSES}


def canonical_leaf(name: str) -> str:
    key = name.strip().lower()
    if key not in LEAF_CANON:
        expected = ", ".join(LEAF_CLASSES)
        raise ValueError(f"Unknown leaf class {name!r}. Use one of: {expected}.")
    return LEAF_CANON[key]


def canonical_moisture(name: str) -> str:
    key = name.strip().lower()
    if key not in MOISTURE_CANON:
        expected = ", ".join(MOISTURE_CLASSES)
        raise ValueError(f"Unknown moisture class {name!r}. Use one of: {expected}.")
    return MOISTURE_CANON[key]


def ensure_layout(home: Path) -> None:
    root = data_dir(home)
    for label in LEAF_CLASSES:
        (root / "leaf" / label).mkdir(parents=True, exist_ok=True)
    (root / "moisture").mkdir(parents=True, exist_ok=True)
    (root / "live" / "images").mkdir(parents=True, exist_ok=True)
    csv_path = moisture_csv(home)
    if not csv_path.exists():
        with csv_path.open("w", newline="") as handle:
            csv.DictWriter(handle, fieldnames=CSV_FIELDS, lineterminator="\n").writeheader()
    split_path(home).parent.mkdir(parents=True, exist_ok=True)


def moisture_csv(home: Path) -> Path:
    return data_dir(home) / "moisture" / "readings.csv"


def calibration_path(home: Path) -> Path:
    return data_dir(home) / "moisture" / "calibration.json"


def split_path(home: Path) -> Path:
    return data_dir(home) / "split.json"


def rel_to_data(home: Path, path: Path) -> str:
    return path.resolve().relative_to(data_dir(home).resolve()).as_posix()


def list_leaf_images(home: Path) -> list[tuple[str, str]]:
    """Return (relative path, class) for every image under data/leaf."""
    found: list[tuple[str, str]] = []
    leaf_root = data_dir(home) / "leaf"
    if not leaf_root.exists():
        return found
    for folder in sorted(leaf_root.iterdir()):
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        label = canonical_leaf(folder.name)
        for path in sorted(folder.rglob("*")):
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
                found.append((rel_to_data(home, path), label))
    return found


def read_moisture_rows(home: Path) -> list[dict[str, str]]:
    path = moisture_csv(home)
    if not path.exists():
        return []
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def write_moisture_rows(home: Path, rows: list[dict[str, str]]) -> None:
    ensure_layout(home)
    path = moisture_csv(home)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: "" if row.get(key) is None else row.get(key, "") for key in CSV_FIELDS})


def fill_moisture_percents(home: Path) -> None:
    calibration = load_calibration(home)
    if calibration is None:
        return
    rows = read_moisture_rows(home)
    changed = False
    for row in rows:
        raw = _raw(row)
        if raw is None:
            continue
        percent = raw_to_percent(raw, calibration)
        if percent is None:
            continue
        text = f"{percent:.4f}"
        if row.get("moisture_pct") != text:
            row["moisture_pct"] = text
            changed = True
    if changed:
        write_moisture_rows(home, rows)


def append_moisture_row(home: Path, row: dict[str, str]) -> None:
    ensure_layout(home)
    path = moisture_csv(home)
    _upgrade_moisture_csv(home)
    with path.open("a", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, lineterminator="\n")
        writer.writerow({key: "" if row.get(key) is None else row.get(key, "") for key in CSV_FIELDS})


def _upgrade_moisture_csv(home: Path) -> None:
    path = moisture_csv(home)
    with path.open(newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        rows = list(reader)
    if all(name in fieldnames for name in CSV_FIELDS):
        return
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: "" if row.get(key) is None else row.get(key, "")
                for key in CSV_FIELDS
            })


def load_json(path: Path, default):
    if not path.exists():
        return default
    with path.open() as handle:
        return json.load(handle)


def save_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")


def load_split(home: Path) -> dict:
    saved = load_json(split_path(home), {"leaf": {}, "moisture": {}})
    saved.setdefault("leaf", {})
    saved.setdefault("moisture", {})
    return saved


def save_split(home: Path, split: dict) -> None:
    save_json(split_path(home), split)


def _assign(items: list[str], rng: random.Random) -> dict[str, str]:
    ordered = sorted(items)
    rng.shuffle(ordered)
    count = len(ordered)
    if count == 0:
        return {}
    if count == 1:
        return {ordered[0]: "train"}
    if count == 2:
        return {ordered[0]: "train", ordered[1]: "test"}
    n_test = max(1, round(count * 0.15))
    n_val = max(1, round(count * 0.15))
    if n_test + n_val >= count:
        n_test, n_val = 1, 1
    assigned = {}
    for index, item in enumerate(ordered):
        if index < n_test:
            assigned[item] = "test"
        elif index < n_test + n_val:
            assigned[item] = "val"
        else:
            assigned[item] = "train"
    return assigned


def row_identity(row: dict[str, str], index: int) -> str:
    text = (row.get("id") or "").strip()
    return text or f"row-{index}"


def indexed_row_ids(rows: list[dict[str, str]]) -> list[str]:
    """Give every CSV row its own id. A repeated id keeps the first and suffixes the rest."""
    seen: set[str] = set()
    chosen: list[str] = []
    for index, row in enumerate(rows, start=1):
        base = row_identity(row, index)
        candidate = base
        while candidate in seen:
            candidate = f"{base}-{index}"
        seen.add(candidate)
        chosen.append(candidate)
    return chosen


def read_leaf_image(path: Path):
    from PIL import Image

    try:
        image = Image.open(path)
        image = image.convert("RGB")
        image.load()
        return image
    except Exception as exc:
        raise ValueError(f"Cannot read photograph {path.name}: {exc}") from exc


def data_file(home: Path, relative: str) -> Path:
    root = data_dir(home).resolve()
    path = (root / relative).resolve()
    if path != root and root not in path.parents:
        raise ValueError(f"Image path {relative!r} is outside the data folder.")
    return path


def update_split(home: Path) -> dict:
    """Keep earlier train, val, and test assignments. Only new files are split."""
    split = load_split(home)
    rng = random.Random(SEED)
    by_class: dict[str, list[str]] = {label: [] for label in LEAF_CLASSES}
    for relative, label in list_leaf_images(home):
        by_class[label].append(relative)
    for paths in by_class.values():
        fresh = [path for path in paths if path not in split["leaf"]]
        split["leaf"].update(_assign(fresh, rng))
    plain: list[str] = []
    moisture_rows = read_moisture_rows(home)
    for row, row_id in zip(moisture_rows, indexed_row_ids(moisture_rows)):
        if row_id in split["moisture"]:
            continue
        image = (row.get("image") or "").strip()
        if image and image in split["leaf"]:
            split["moisture"][row_id] = split["leaf"][image]
        else:
            plain.append(row_id)
    split["moisture"].update(_assign(plain, rng))
    save_split(home, split)
    return split


def load_calibration(home: Path) -> dict | None:
    payload = load_json(calibration_path(home), None)
    if not payload:
        return None
    if "dry_raw" not in payload or "wet_raw" not in payload:
        return None
    return {"dry_raw": float(payload["dry_raw"]), "wet_raw": float(payload["wet_raw"])}


def save_calibration(home: Path, calibration: dict) -> None:
    save_json(calibration_path(home), calibration)


def median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return float((ordered[mid - 1] + ordered[mid]) / 2)


def refresh_calibration(home: Path, rows: list[dict[str, str]]) -> dict | None:
    dry = [_raw(row) for row in rows if (row.get("moisture_label") or "").strip().lower() == "dry"]
    wet = [_raw(row) for row in rows if (row.get("moisture_label") or "").strip().lower() == "wet"]
    dry = [value for value in dry if value is not None]
    wet = [value for value in wet if value is not None]
    if not dry or not wet or abs(median(dry) - median(wet)) < 1e-6:
        return load_calibration(home)
    calibration = {"dry_raw": median(dry), "wet_raw": median(wet)}
    save_calibration(home, calibration)
    return calibration


def raw_to_percent(raw: float, calibration: dict | None) -> float | None:
    if calibration is None:
        return None
    span = calibration["dry_raw"] - calibration["wet_raw"]
    if abs(span) < 1e-6:
        return None
    percent = (calibration["dry_raw"] - raw) / span * 100.0
    return float(min(100.0, max(0.0, percent)))


def _number(text: str, label: str) -> float | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError as exc:
        raise ValueError(f"{label} value {text!r} is not a number.") from exc


def _raw(row: dict[str, str]) -> float | None:
    try:
        return _number(row.get("moisture_raw") or "", "Moisture raw")
    except ValueError as exc:
        raise ValueError(f"{exc} Row {row.get('id') or ''}.") from exc


def _optional_float(text: str) -> float | None:
    return _number(text, "Moisture")


def moisture_samples(home: Path, rows: list[dict[str, str]], calibration: dict | None):
    """Rows that have a moisture label, with percent recomputed from the latest calibration."""
    samples = []
    paired = list(zip(indexed_row_ids(rows), rows))
    ordered = sorted(paired, key=lambda item: (item[1].get("timestamp") or "") or item[0])
    previous_percent = None
    for row_id, row in ordered:
        label_text = (row.get("moisture_label") or "").strip()
        raw = _raw(row)
        percent = raw_to_percent(raw, calibration) if raw is not None else None
        if percent is None:
            percent = _optional_float(row.get("moisture_pct") or "")
        delta = 0.0 if previous_percent is None or percent is None else percent - previous_percent
        if percent is not None:
            previous_percent = percent
        if not label_text or percent is None:
            continue
        samples.append(
            {
                "id": row_id,
                "image": row.get("image") or "",
                "percent": percent,
                "delta": delta,
                "air_temp_c": _optional_float(row.get("air_temp_c") or "") or 0.0,
                "air_humidity_pct": _optional_float(row.get("air_humidity_pct") or "") or 0.0,
                "label": canonical_moisture(label_text),
                "leaf_label": canonical_leaf(row["leaf_label"]) if (row.get("leaf_label") or "").strip() else "",
            }
        )
    return samples
