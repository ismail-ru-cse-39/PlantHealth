from __future__ import annotations

from pathlib import Path

import torch
import torch.nn as nn
from PIL import Image
from torch.utils.data import DataLoader, Dataset
from torchvision import models, transforms

from .config import (
    HEALTHY_THRESHOLD_DEFAULT,
    IMAGENET_MEAN,
    IMAGENET_STD,
    IMAGE_SIZE,
    LEAF_CLASSES,
    SEED,
    model_dir,
)
from .data_layout import data_dir, read_leaf_image


def checkpoint_path(home: Path) -> Path:
    return model_dir(home) / "leaf_mobilenetv2.pt"


def device():
    if torch.cuda.is_available():
        return torch.device("cuda")
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


def eval_transform():
    return transforms.Compose(
        [
            transforms.Resize((IMAGE_SIZE, IMAGE_SIZE)),
            transforms.ToTensor(),
            transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
        ]
    )


def train_transform():
    return transforms.Compose(
        [
            transforms.Resize((256, 256)),
            transforms.RandomHorizontalFlip(),
            transforms.RandomRotation(20),
            transforms.ColorJitter(brightness=0.1, contrast=0.1, saturation=0.1),
            transforms.Resize((IMAGE_SIZE, IMAGE_SIZE)),
            transforms.ToTensor(),
            transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
        ]
    )


class LeafDataset(Dataset):
    def __init__(self, samples: list[tuple[Path, int]], transform):
        self.samples = samples
        self.transform = transform

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, index):
        path, label = self.samples[index]
        return self.transform(read_leaf_image(path)), label


def build_model(pretrained: bool) -> nn.Module:
    weights = models.MobileNet_V2_Weights.IMAGENET1K_V1 if pretrained else None
    model = models.mobilenet_v2(weights=weights)
    model.classifier[1] = nn.Linear(model.last_channel, len(LEAF_CLASSES))
    return model


def _state_dict(payload):
    if isinstance(payload, dict) and "state_dict" in payload:
        return payload["state_dict"], payload
    return payload, {}


def load_leaf_model(home: Path, use_device=None):
    path = checkpoint_path(home)
    if not path.exists():
        raise FileNotFoundError(
            "The leaf model is not trained yet. Collect photographs into data/leaf "
            "and run: ./run.sh train"
        )
    saved = torch.load(path, map_location="cpu")
    state, meta = _state_dict(saved)
    model = build_model(pretrained=False)
    try:
        model.load_state_dict(state)
    except RuntimeError:
        own = model.state_dict()
        matched = {key: value for key, value in state.items() if key in own and own[key].shape == value.shape}
        own.update(matched)
        model.load_state_dict(own)
    chosen = use_device or device()
    model.to(chosen)
    model.eval()
    threshold = float(meta.get("healthy_threshold", HEALTHY_THRESHOLD_DEFAULT))
    return model, threshold


def save_leaf_model(home: Path, model: nn.Module, healthy_threshold: float, val_f1: float) -> None:
    model_dir(home).mkdir(parents=True, exist_ok=True)
    torch.save(
        {
            "state_dict": model.state_dict(),
            "classes": list(LEAF_CLASSES),
            "healthy_threshold": healthy_threshold,
            "val_macro_f1": val_f1,
        },
        checkpoint_path(home),
    )


def predict_leaf(model: nn.Module, image: Image.Image, use_device=None):
    chosen = use_device or next(model.parameters()).device
    tensor = eval_transform()(image.convert("RGB")).unsqueeze(0).to(chosen)
    with torch.inference_mode():
        probs = torch.softmax(model(tensor), dim=1)[0]
    index = int(probs.argmax().item())
    return LEAF_CLASSES[index], float(probs[index].item()), probs.detach().cpu().tolist()


def macro_f1(truth: list[int], predicted: list[int], class_count: int) -> float:
    scores = []
    for label in range(class_count):
        tp = sum(t == label and p == label for t, p in zip(truth, predicted))
        fp = sum(t != label and p == label for t, p in zip(truth, predicted))
        fn = sum(t == label and p != label for t, p in zip(truth, predicted))
        if tp + fp + fn == 0:
            continue
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        scores.append(0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall))
    if not scores:
        return 0.0
    return sum(scores) / len(scores)


def _loader(samples: list[tuple[Path, int]], transform, shuffle: bool) -> DataLoader | None:
    if not samples:
        return None
    generator = torch.Generator()
    generator.manual_seed(SEED)
    return DataLoader(
        LeafDataset(samples, transform),
        batch_size=min(16, len(samples)),
        shuffle=shuffle,
        num_workers=0,
        generator=generator if shuffle else None,
    )


def _run_epoch(model, loader, criterion, optimizer=None) -> tuple[float, list[int], list[int]]:
    training = optimizer is not None
    model.eval()
    if training:
        model.classifier.train()
    total_loss = 0.0
    seen = 0
    truth: list[int] = []
    predicted: list[int] = []
    for images, labels in loader:
        images = images.to(next(model.parameters()).device)
        labels = labels.to(images.device)
        if training:
            optimizer.zero_grad()
        with torch.set_grad_enabled(training):
            logits = model(images)
            loss = criterion(logits, labels)
            if training:
                loss.backward()
                optimizer.step()
        total_loss += float(loss.item()) * len(labels)
        seen += len(labels)
        truth.extend(labels.detach().cpu().tolist())
        predicted.extend(logits.argmax(dim=1).detach().cpu().tolist())
    return (total_loss / seen if seen else 0.0), truth, predicted


def choose_healthy_threshold(model, samples: list[tuple[Path, int]]) -> float:
    if not samples:
        return HEALTHY_THRESHOLD_DEFAULT
    healthy_index = LEAF_CLASSES.index("Healthy")
    truths = []
    probs = []
    model.eval()
    for path, label in samples:
        _, _, distribution = predict_leaf(model, read_leaf_image(path))
        truths.append(label)
        probs.append(distribution[healthy_index])
    best_threshold = HEALTHY_THRESHOLD_DEFAULT
    best_f1 = -1.0
    for step in range(50, 96, 5):
        threshold = step / 100
        pred_positive = [prob >= threshold for prob in probs]
        true_positive = [label == healthy_index for label in truths]
        tp = sum(p and t for p, t in zip(pred_positive, true_positive))
        fp = sum(p and not t for p, t in zip(pred_positive, true_positive))
        fn = sum((not p) and t for p, t in zip(pred_positive, true_positive))
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 0.0 if precision + recall == 0 else 2 * precision * recall / (precision + recall)
        if f1 > best_f1:
            best_f1 = f1
            best_threshold = threshold
    return best_threshold


def train_leaf(home: Path, epochs: int = 6, pretrained: bool = True) -> dict:
    torch.manual_seed(SEED)
    use_device = device()
    index_of = {label: i for i, label in enumerate(LEAF_CLASSES)}
    from .data_layout import list_leaf_images, load_split

    split = load_split(home)
    groups = {"train": [], "val": [], "test": []}
    for relative, label in list_leaf_images(home):
        part = split["leaf"].get(relative, "train")
        groups[part].append((data_dir(home) / relative, index_of[label]))
    if not groups["train"]:
        raise RuntimeError(
            "There are no training photographs. Put images in data/leaf/Healthy, "
            "data/leaf/Damaged, data/leaf/Wilting, or data/leaf/Yellowing, or run collect."
        )
    for part in groups.values():
        for path, _label in part:
            read_leaf_image(path)
    model = build_model(pretrained=pretrained and not checkpoint_path(home).exists())
    if checkpoint_path(home).exists():
        previous, _ = load_leaf_model(home, use_device=torch.device("cpu"))
        model.load_state_dict(previous.state_dict())
    for parameter in model.parameters():
        parameter.requires_grad = False
    for parameter in model.classifier.parameters():
        parameter.requires_grad = True
    model.to(use_device)
    optimizer = torch.optim.Adam(
        (parameter for parameter in model.classifier.parameters() if parameter.requires_grad),
        lr=3e-4,
        weight_decay=1e-4,
    )
    criterion = nn.CrossEntropyLoss()
    train_loader = _loader(groups["train"], train_transform(), shuffle=True)
    val_loader = _loader(groups["val"], eval_transform(), shuffle=False)
    best_state = {key: value.detach().cpu().clone() for key, value in model.state_dict().items()}
    best_f1 = -1.0
    for epoch in range(1, epochs + 1):
        train_loss, _, _ = _run_epoch(model, train_loader, criterion, optimizer)
        if val_loader is None:
            score = 0.0
            best_state = {key: value.detach().cpu().clone() for key, value in model.state_dict().items()}
            best_f1 = score
        else:
            _, truth, predicted = _run_epoch(model, val_loader, criterion)
            score = macro_f1(truth, predicted, len(LEAF_CLASSES))
            if score >= best_f1:
                best_f1 = score
                best_state = {key: value.detach().cpu().clone() for key, value in model.state_dict().items()}
        print(f"Leaf epoch {epoch}/{epochs}  train loss {train_loss:.4f}  val macro F1 {score:.3f}")
    model.to("cpu")
    model.load_state_dict(best_state)
    model.to(use_device)
    threshold = choose_healthy_threshold(model, groups["val"])
    save_leaf_model(home, model, threshold, best_f1 if best_f1 >= 0 else 0.0)
    return {"val_macro_f1": best_f1 if best_f1 >= 0 else 0.0, "healthy_threshold": threshold, "train_images": len(groups["train"])}


def score_leaf(home: Path, part: str = "test") -> dict:
    from .data_layout import list_leaf_images, load_split

    model, threshold = load_leaf_model(home)
    index_of = {label: i for i, label in enumerate(LEAF_CLASSES)}
    split = load_split(home)
    samples = []
    for relative, label in list_leaf_images(home):
        if split["leaf"].get(relative) == part:
            samples.append((data_dir(home) / relative, index_of[label]))
    if not samples:
        return {"count": 0, "macro_f1": None, "accuracy": None, "per_class": {}}
    truth = []
    predicted = []
    for path, label in samples:
        guess, _, _ = predict_leaf(model, read_leaf_image(path))
        truth.append(label)
        predicted.append(index_of[guess])
    per_class = {}
    for label, name in enumerate(LEAF_CLASSES):
        total = sum(item == label for item in truth)
        if total == 0:
            continue
        correct = sum(t == label and p == label for t, p in zip(truth, predicted))
        per_class[name] = correct / total
    accuracy = sum(t == p for t, p in zip(truth, predicted)) / len(truth)
    return {
        "count": len(samples),
        "macro_f1": macro_f1(truth, predicted, len(LEAF_CLASSES)),
        "accuracy": accuracy,
        "per_class": per_class,
        "healthy_threshold": threshold,
    }
