"""Local model workflow using explicitly synthetic students and mock labels."""
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

import numpy as np
from numpy.typing import NDArray

Vector = NDArray[np.float64]
Predict = Callable[[Vector], Vector]


@dataclass(frozen=True)
class SimulationSample:
    student_id: str
    stage: str
    cutoff: str
    observations: tuple[tuple[str, float], ...]
    label: int


def progress_at_cutoff(
    observations: tuple[tuple[str, float], ...], cutoff: str
) -> tuple[str, float] | None:
    return max((row for row in observations if row[0] <= cutoff), default=None)


def _features(samples: tuple[SimulationSample, ...]) -> Vector:
    scores = []
    for sample in samples:
        observation = progress_at_cutoff(sample.observations, sample.cutoff)
        assert observation is not None
        scores.append(observation[1] / 100)
    return np.asarray(scores, dtype=np.float64)


def _train_tree(x: Vector, y: Vector) -> Predict:
    """Fit a one-split decision tree by minimizing training classification error."""
    values = np.unique(x)
    thresholds = (values[:-1] + values[1:]) / 2
    best_error = len(y) + 1
    for threshold in thresholds:
        left = y[x < threshold]
        right = y[x >= threshold]
        left_label = float(left.mean() >= 0.5)
        right_label = float(right.mean() >= 0.5)
        error = int(np.count_nonzero(left != left_label) + np.count_nonzero(right != right_label))
        if error < best_error:
            best_error = error
            split, below, above = threshold, left_label, right_label

    def predict(scores: Vector) -> Vector:
        return np.where(scores < split, below, above)

    return predict


def _train_network(x: Vector, y: Vector) -> Predict:
    """Fit a binary classifier with two tanh hidden layers by backpropagation."""
    rng = np.random.default_rng(42)
    first, second, output = (rng.normal(0, 0.5, size) for size in ((1, 8), (8, 4), (4, 1)))
    first_bias, second_bias, output_bias = np.zeros(8), np.zeros(4), np.zeros(1)

    def forward(scores: Vector) -> tuple[Vector, Vector, Vector]:
        hidden = np.tanh(scores @ first + first_bias)
        deeper = np.tanh(hidden @ second + second_bias)
        probabilities = 1 / (1 + np.exp(-(deeper @ output + output_bias)))
        return hidden, deeper, probabilities

    inputs = (x[:, None] - 0.75) * 10
    for _ in range(300):
        hidden, deeper, probabilities = forward(inputs)
        error = (probabilities - y[:, None]) / len(y)
        deeper_error = (error @ output.T) * (1 - deeper**2)
        hidden_error = (deeper_error @ second.T) * (1 - hidden**2)
        output -= 0.15 * (deeper.T @ error)
        second -= 0.15 * (hidden.T @ deeper_error)
        first -= 0.15 * (inputs.T @ hidden_error)
        output_bias -= 0.15 * error.sum(axis=0)
        second_bias -= 0.15 * deeper_error.sum(axis=0)
        first_bias -= 0.15 * hidden_error.sum(axis=0)

    def predict(scores: Vector) -> Vector:
        return forward((scores[:, None] - 0.75) * 10)[2][:, 0]

    return predict


def run_simulation() -> tuple[
    dict[str, Predict], dict[str, tuple[SimulationSample, ...]], dict[str, dict[str, int]]
]:
    """Train on mock labels and count correct predictions on two student-level holdouts."""
    splits = {}
    for name, students in (
        ("train", range(12)), ("validation", range(12, 18)), ("test", range(18, 24))
    ):
        splits[name] = tuple(
            SimulationSample(
                f"模拟学生-{student}", stage, cutoff,
                ((cutoff, float(66 + 16 * (student % 2) + student % 3 + offset)),
                 ("2025-07-01", float(100 if student % 2 == 0 else 0))),
                student % 2,
            )
            for student in students
            for stage, cutoff, offset in (("培养中期", "2024-06-30", 0), ("论文评阅期", "2025-06-30", 1))
        )
    x = _features(splits["train"])
    y = np.asarray([sample.label for sample in splits["train"]], dtype=np.float64)
    models = {"decision_tree": _train_tree(x, y), "neural_network": _train_network(x, y)}
    results = {
        model: {
            name: int(np.count_nonzero(
                (predict(_features(splits[name])) >= 0.5) ==
                [sample.label for sample in splits[name]]
            ))
            for name in ("validation", "test")
        }
        for model, predict in models.items()
    }
    return models, splits, results


@cache
def simulation_models() -> dict[str, Predict]:
    return run_simulation()[0]


# ---------------------------------------------------------------------------
# Multi-feature (5-dim) explainable shallow decision tree + neural network
# ---------------------------------------------------------------------------

MULTIFEATURE_SPECS: tuple[tuple[str, str, str], ...] = (
    ("course_mean", "课程均分", "分"),
    ("progress_score", "培养进展分", "分"),
    ("on_time_rate", "节点按期率", "%"),
    ("research_score", "科研成果分", "分"),
    ("thesis_score", "论文评阅分", "分"),
)


@dataclass
class _TreeNode:
    feature_idx: int | None
    threshold: float | None
    left: "_TreeNode | None"
    right: "_TreeNode | None"
    prob: float
    samples: int


def _gini(y: Vector) -> float:
    if len(y) == 0:
        return 0.0
    p = float(y.mean())
    return 1.0 - p * p - (1.0 - p) * (1.0 - p)


def _fit_tree_node(X: NDArray[np.float64], y: Vector, depth: int, max_depth: int, min_samples: int = 4) -> _TreeNode:
    prob = float(y.mean()) if len(y) else 0.0
    if depth >= max_depth or len(y) < min_samples or prob in (0.0, 1.0):
        return _TreeNode(None, None, None, None, prob, len(y))
    best_gain = 0.0
    best_feat: int | None = None
    best_thr: float | None = None
    parent_gini = _gini(y)
    n = len(y)
    for f in range(X.shape[1]):
        vals = np.unique(X[:, f])
        if len(vals) < 2:
            continue
        thresholds = (vals[:-1] + vals[1:]) / 2.0
        for thr in thresholds:
            left_mask = X[:, f] < thr
            n_left = int(left_mask.sum())
            n_right = n - n_left
            if n_left < 2 or n_right < 2:
                continue
            gain = parent_gini - (n_left / n) * _gini(y[left_mask]) - (n_right / n) * _gini(y[~left_mask])
            if gain > best_gain:
                best_gain = gain
                best_feat = f
                best_thr = float(thr)
    if best_feat is None or best_thr is None:
        return _TreeNode(None, None, None, None, prob, len(y))
    left_mask = X[:, best_feat] < best_thr
    return _TreeNode(
        feature_idx=best_feat,
        threshold=best_thr,
        left=_fit_tree_node(X[left_mask], y[left_mask], depth + 1, max_depth, min_samples),
        right=_fit_tree_node(X[~left_mask], y[~left_mask], depth + 1, max_depth, min_samples),
        prob=prob,
        samples=n,
    )


def _predict_tree_row(node: _TreeNode, row: Vector) -> tuple[float, list[dict[str, object]]]:
    path: list[dict[str, object]] = []
    cur = node
    while cur.feature_idx is not None and cur.threshold is not None and cur.left and cur.right:
        key, label, unit = MULTIFEATURE_SPECS[cur.feature_idx]
        val = float(row[cur.feature_idx]) * 100.0
        thr = float(cur.threshold) * 100.0
        go_left = row[cur.feature_idx] < cur.threshold
        op = "<" if go_left else "≥"
        path.append(
            {
                "key": key,
                "label": label,
                "value": round(val, 1),
                "threshold": round(thr, 1),
                "op": op,
                "unit": unit,
                "text": f"{label} {val:.1f}{unit} {op} {thr:.1f}{unit}",
            }
        )
        cur = cur.left if go_left else cur.right
    return cur.prob, path


def _train_multifeature_network(X: NDArray[np.float64], y: Vector) -> Callable[[NDArray[np.float64]], Vector]:
    rng = np.random.default_rng(42)
    d = X.shape[1]
    w1 = rng.normal(0, 0.4, (d, 12))
    b1 = np.zeros(12)
    w2 = rng.normal(0, 0.4, (12, 6))
    b2 = np.zeros(6)
    w3 = rng.normal(0, 0.4, (6, 1))
    b3 = np.zeros(1)
    mean = X.mean(axis=0)
    std = np.where(X.std(axis=0) > 1e-6, X.std(axis=0), 1.0)

    def forward(raw: NDArray[np.float64]) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
        xn = (raw - mean) / std
        h1 = np.tanh(xn @ w1 + b1)
        h2 = np.tanh(h1 @ w2 + b2)
        probs = 1.0 / (1.0 + np.exp(-np.clip(h2 @ w3 + b3, -20, 20)))
        return h1, h2, probs

    xn_train = (X - mean) / std
    n = len(y)
    lr = 0.12
    l2 = 0.002
    for _ in range(450):
        h1, h2, probs = forward(X)
        err = (probs - y[:, None]) / n
        dh2 = (err @ w3.T) * (1.0 - h2**2)
        dh1 = (dh2 @ w2.T) * (1.0 - h1**2)
        w3 -= lr * (h2.T @ err + l2 * w3)
        b3 -= lr * err.sum(axis=0)
        w2 -= lr * (h1.T @ dh2 + l2 * w2)
        b2 -= lr * dh2.sum(axis=0)
        w1 -= lr * (xn_train.T @ dh1 + l2 * w1)
        b1 -= lr * dh1.sum(axis=0)

    def predict(raw: NDArray[np.float64]) -> Vector:
        return forward(raw)[2][:, 0]

    return predict


@cache
def multifeature_bundle() -> dict[str, object]:
    """Train explainable 5-feature shallow tree + MLP on a reproducible multi-factor synthetic cohort."""
    rng = np.random.default_rng(202506)
    n_students = 80
    course = rng.normal(84, 7.5, n_students).clip(55, 99)
    progress = rng.normal(81, 9.0, n_students).clip(50, 99)
    on_time = rng.choice([0.5, 0.75, 1.0], size=n_students, p=[0.12, 0.23, 0.65]) * 100.0
    research = rng.normal(76, 13.0, n_students).clip(35, 100)
    thesis = rng.normal(80, 9.0, n_students).clip(52, 98)

    # Multi-factor ground truth (non-linear: strong research + solid progress/thesis, penalized by overdue)
    latent = (
        0.18 * (course - 80)
        + 0.20 * (progress - 80)
        + 0.12 * (on_time - 85)
        + 0.32 * (research - 80)
        + 0.18 * (thesis - 80)
        + 0.08 * np.maximum(0.0, research - 85) * (on_time >= 100)
        + rng.normal(0, 1.8, n_students)
    )
    y_all = (latent >= 3.2).astype(np.float64)
    X_all = np.column_stack([course, progress, on_time, research, thesis]) / 100.0

    X_train, y_train = X_all[:56], y_all[:56]
    X_val, y_val = X_all[56:], y_all[56:]

    tree = _fit_tree_node(X_train, y_train, depth=0, max_depth=3, min_samples=5)
    net = _train_multifeature_network(X_train, y_train)

    # Global permutation importance on validation set
    base_acc = float(((net(X_val) >= 0.5) == y_val).mean())
    raw_imp: list[float] = []
    perm_rng = np.random.default_rng(7)
    for idx in range(X_val.shape[1]):
        drops = []
        for _ in range(12):
            X_perm = X_val.copy()
            X_perm[:, idx] = perm_rng.permutation(X_perm[:, idx])
            drops.append(max(0.0, base_acc - float(((net(X_perm) >= 0.5) == y_val).mean())))
        raw_imp.append(float(np.mean(drops)))
    total_imp = sum(raw_imp) or 1.0
    importance = sorted(
        [
            {
                "key": MULTIFEATURE_SPECS[i][0],
                "label": MULTIFEATURE_SPECS[i][1],
                "importance": round(raw_imp[i] / total_imp, 3),
            }
            for i in range(len(MULTIFEATURE_SPECS))
        ],
        key=lambda item: float(item["importance"]),
        reverse=True,
    )
    return {
        "tree": tree,
        "net": net,
        "importance": importance,
        "val_acc_net": round(base_acc, 3),
    }


def evaluate_multifeature_student(features_0_100: dict[str, float]) -> dict[str, object]:
    """Score a student on the 5-feature shallow tree and neural network with full explainability."""
    bundle = multifeature_bundle()
    row = np.asarray(
        [float(features_0_100.get(key, 75.0)) / 100.0 for key, _, _ in MULTIFEATURE_SPECS],
        dtype=np.float64,
    )
    tree: _TreeNode = bundle["tree"]  # type: ignore[assignment]
    net: Callable[[NDArray[np.float64]], Vector] = bundle["net"]  # type: ignore[assignment]
    tree_prob, tree_path = _predict_tree_row(tree, row)
    net_prob = float(net(row[None, :])[0])
    dt_rec = tree_prob >= 0.5
    nn_rec = net_prob >= 0.5
    return {
        "models": {"decision_tree": dt_rec, "neural_network": nn_rec},
        "scores": {"decision_tree": round(tree_prob, 3), "neural_network": round(net_prob, 3)},
        "disagreement": dt_rec != nn_rec,
        "recommended": dt_rec if dt_rec == nn_rec else None,
        "tree_path": tree_path,
        "feature_importance": bundle["importance"],
        "features": [
            {
                "key": key,
                "label": label,
                "value": round(float(features_0_100.get(key, 75.0)), 1),
                "unit": unit,
            }
            for key, label, unit in MULTIFEATURE_SPECS
        ],
    }
