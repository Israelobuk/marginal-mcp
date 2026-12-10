"""Comparable CPU candidate pipelines fitted only on the training partition."""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier  # type: ignore[import-untyped]
from sklearn.linear_model import LogisticRegression  # type: ignore[import-untyped]
from sklearn.pipeline import make_pipeline  # type: ignore[import-untyped]
from sklearn.preprocessing import StandardScaler  # type: ignore[import-untyped]

from .features import FULL_FEATURES, REDUCED_FEATURES, extract


@dataclass(slots=True)
class Candidate:
    candidate_id: str
    features: tuple[str, ...]
    model: Any
    config: dict[str, Any]

    def matrix(self, rows: list[dict[str, Any]]) -> np.ndarray:
        return np.asarray(
            [[extract(row)[name] for name in self.features] for row in rows],
            dtype=np.float64,
        )

    def fit(self, train_rows: list[dict[str, Any]]) -> None:
        x = self.matrix(train_rows)
        y = np.asarray([row["label"] for row in train_rows], dtype=np.int8)
        self.model.fit(x, y)

    def predict_positive(self, rows: list[dict[str, Any]]) -> np.ndarray:
        probabilities = np.asarray(
            self.model.predict_proba(self.matrix(rows)), dtype=np.float64
        )
        return probabilities[:, 1]

    def predict_one(self, row: dict[str, Any]) -> float:
        x = np.asarray(
            [[extract(row)[name] for name in self.features]], dtype=np.float64
        )
        return float(self.model.predict_proba(x)[0, 1])


def build_candidates(seed: int) -> list[Candidate]:
    logistic_options: dict[str, Any] = {
        "class_weight": "balanced",
        "max_iter": 500,
        "random_state": seed,
    }
    regularization: dict[str, float] = {"C": 1.0}
    if "alpha" in inspect.signature(LogisticRegression).parameters:
        # scikit-learn 1.10+ renamed inverse regularization C to alpha.
        logistic_options["alpha"] = 1.0
        regularization = {"alpha": 1.0}
    else:
        logistic_options["C"] = 1.0
    logistic_config = {
        **regularization,
        "class_weight": "balanced",
        "max_iter": 500,
        "seed": seed,
        "preprocessing": "StandardScaler fitted on training rows",
    }
    return [
        Candidate(
            "logistic-full",
            FULL_FEATURES,
            make_pipeline(
                StandardScaler(),
                LogisticRegression(**logistic_options),
            ),
            {
                "estimator": "LogisticRegression",
                "features": list(FULL_FEATURES),
                **logistic_config,
            },
        ),
        Candidate(
            "logistic-reduced",
            REDUCED_FEATURES,
            make_pipeline(
                StandardScaler(),
                LogisticRegression(**logistic_options),
            ),
            {
                "estimator": "LogisticRegression",
                "features": list(REDUCED_FEATURES),
                **logistic_config,
            },
        ),
        Candidate(
            "hist-gradient-boosting-full",
            FULL_FEATURES,
            HistGradientBoostingClassifier(
                learning_rate=0.08,
                max_iter=100,
                max_leaf_nodes=15,
                l2_regularization=1.0,
                random_state=seed,
            ),
            {
                "estimator": "HistGradientBoostingClassifier",
                "features": list(FULL_FEATURES),
                "learning_rate": 0.08,
                "max_iter": 100,
                "max_leaf_nodes": 15,
                "l2_regularization": 1.0,
                "seed": seed,
            },
        ),
    ]
