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
