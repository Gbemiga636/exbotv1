"""Time-ordered models with a held-out tail.

Training refuses small samples. A model that does not beat the base-rate
Brier score stays a candidate and cannot be promoted.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.config import BACKEND_ROOT
from app.intelligence.indicators import add_indicators
from app.intelligence.regime import detect_regime

FEATURES = ["rsi_14", "adx_14", "atr_14", "macd_hist", "roc_10", "bb_width", "stoch_rsi", "return_1"]
HORIZON = 6


class ModelError(Exception):
    pass


def _matrix(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    frame = add_indicators(df)
    future = frame["close"].shift(-HORIZON) / frame["close"] - 1
    labeled = frame[FEATURES].copy()
    labeled["y"] = (future > 0).astype(float)
    labeled = labeled.dropna()
    if len(labeled) > HORIZON:
        labeled = labeled.iloc[:-HORIZON]
    return labeled[FEATURES], labeled["y"].astype(int)


def _brier_baseline(y_true: np.ndarray) -> float:
    base = float(np.mean(y_true))
    return float(np.mean((y_true - base) ** 2))


def _fit_candidate(name: str, estimator, x_train, y_train, x_test, y_test) -> dict:
    splits = 3 if len(x_train) >= 120 else 2
    model = CalibratedClassifierCV(estimator, method="sigmoid", cv=TimeSeriesSplit(n_splits=splits))
    model.fit(x_train, y_train)
    proba = model.predict_proba(x_test)[:, 1]
    brier = float(brier_score_loss(y_test, proba))
    baseline = _brier_baseline(y_test.to_numpy())
    accuracy = float(np.mean((proba >= 0.5) == y_test.to_numpy()))
    return {
        "name": name,
        "model": model,
        "brier": brier,
        "baseline_brier": baseline,
        "beats_baseline": brier < baseline,
        "accuracy": accuracy,
        "log_loss": float(log_loss(y_test, np.clip(proba, 1e-6, 1 - 1e-6), labels=[0, 1])),
    }


def train_models(df: pd.DataFrame, symbol: str, timeframe: str) -> dict:
    if len(df) < 400:
        raise ModelError("Refusing to train on fewer than 400 bars.")
    features, target = _matrix(df)
    if len(features) < 300:
        raise ModelError("Fewer than 300 labeled rows after the horizon purge. Training stopped.")
    split = int(len(features) * 0.7)
    x_train, x_test = features.iloc[:split], features.iloc[split:]
    y_train, y_test = target.iloc[:split], target.iloc[split:]
    if y_train.nunique() < 2 or y_test.nunique() < 2:
        raise ModelError("The time split does not contain both outcomes. Training stopped.")

    logistic = Pipeline(
        [
            ("scaler", StandardScaler()),
            ("model", LogisticRegression(max_iter=400)),
        ]
    )
    forest = RandomForestClassifier(n_estimators=200, max_depth=4, min_samples_leaf=20, random_state=7)
    candidates = [
        _fit_candidate("logistic_regression", logistic, x_train, y_train, x_test, y_test),
    ]
    try:
        candidates.append(_fit_candidate("random_forest", forest, x_train, y_train, x_test, y_test))
    except Exception as exc:
        candidates.append({"name": "random_forest", "error": str(exc), "brier": 1.0, "beats_baseline": False})

    optional_errors = []
    for module_name, builder in _optional_estimators():
        try:
            candidates.append(_fit_candidate(module_name, builder(), x_train, y_train, x_test, y_test))
        except Exception as exc:
            optional_errors.append({"algorithm": module_name, "error": str(exc)})

    usable = [item for item in candidates if item.get("model") is not None]
    if not usable:
        raise ModelError("No model fitted.")
    best = min(usable, key=lambda item: item["brier"])
    importance = _importance(best["model"], x_train, y_train)

    regime_report = _regime_persistence(df)

    return {
        "algorithm": best["name"],
        "model": best["model"],
        "metrics": {
            "test_rows": int(len(x_test)),
            "train_rows": int(len(x_train)),
            "horizon_bars": HORIZON,
            "positive_rate_test": float(y_test.mean()),
            "brier": best["brier"],
            "baseline_brier": best["baseline_brier"],
            "beats_baseline": best["beats_baseline"],
            "accuracy": best["accuracy"],
            "log_loss": best["log_loss"],
            "candidates": [
                {key: value for key, value in item.items() if key != "model"}
                for item in candidates
            ],
            "optional_errors": optional_errors,
            "regime_model": regime_report,
            "symbol": symbol,
            "timeframe": timeframe,
            "note": "Out-of-sample scores on the final 30% of the time-ordered sample. Not a forecast of profit.",
        },
        "feature_importance": importance,
    }


def _optional_estimators():
    builders = []
    try:
        from xgboost import XGBClassifier

        builders.append(("xgboost", lambda: XGBClassifier(
            n_estimators=120, max_depth=3, learning_rate=0.05, random_state=7, n_jobs=1, eval_metric="logloss"
        )))
    except Exception:
        pass
    try:
        from lightgbm import LGBMClassifier

        builders.append(("lightgbm", lambda: LGBMClassifier(
            n_estimators=120, max_depth=3, learning_rate=0.05, random_state=7, verbose=-1
        )))
    except Exception:
        pass
    return builders


def _importance(model, x_train, y_train) -> dict:
    simple = Pipeline([
        ("scaler", StandardScaler()),
        ("model", LogisticRegression(max_iter=400)),
    ])
    simple.fit(x_train, y_train)
    coefs = simple.named_steps["model"].coef_[0]
    pairs = sorted(
        ({"feature": feature, "coefficient": float(coef)} for feature, coef in zip(FEATURES, coefs)),
        key=lambda item: abs(item["coefficient"]),
        reverse=True,
    )
    return {"logistic_coefficients": pairs, "model": type(model).__name__}


def _regime_persistence(df: pd.DataFrame) -> dict:
    frame = add_indicators(df)
    labels = []
    for i in range(210, len(frame) - 10, 8):
        current = detect_regime(frame.iloc[: i + 1]).primary
        future = detect_regime(frame.iloc[: i + 11]).primary
        labels.append((current, future))
        if len(labels) >= 80:
            break
    if len(labels) < 80:
        return {"status": "insufficient_history"}
    future = [item[1] for item in labels]
    majority = max(set(future), key=future.count)
    baseline = future.count(majority) / len(future)
    persisted = sum(1 for current, nxt in labels if current == nxt) / len(labels)
    return {
        "status": "ok",
        "samples": len(labels),
        "persistence_rate": persisted,
        "majority_baseline": baseline,
        "beats_majority": persisted > baseline,
        "note": "How often the rule-based regime is unchanged 10 bars later. This is not a tradable signal by itself.",
    }


def save_artifact(model, model_id: str) -> str:
    import joblib

    directory = BACKEND_ROOT / "data" / "models"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{model_id}.joblib"
    joblib.dump(model, path)
    return str(path)


def drift_report(metrics: dict, recent_accuracy: float | None) -> dict:
    notes = []
    drifted = False
    if recent_accuracy is not None and metrics.get("accuracy") is not None:
        if metrics["accuracy"] - recent_accuracy > 0.15:
            drifted = True
            notes.append("Recent accuracy is more than 15 points below the validation accuracy")
    if not metrics.get("beats_baseline"):
        notes.append("Validation Brier score did not beat predicting the base rate")
    if not notes:
        notes.append("No drift rule has fired. This does not mean the model has an edge.")
    return {"drift_flag": drifted, "notes": notes}


def dumps(payload: dict) -> str:
    return json.dumps(payload, default=str)
