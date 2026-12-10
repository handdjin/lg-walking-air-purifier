"""Run from the Airy repository root. All outputs go to --output."""
import argparse
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0, str(Path.cwd()))

import catboost
import joblib
import numpy as np
import pandas as pd
import sklearn
from catboost import CatBoostRegressor
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from ai.generate_data import generate_home
from ai.train_model import FEATURES, LABEL, load_split

THREADS = 2
# Activity start windows in minutes since midnight. These two profiles and
# their seeds are separate from the six checked-in training profiles.
NEW_PROFILES = {
    "midmorning_evening": [
        ("kitchen", "cooking", 630, 690), ("kitchen", "cooking", 1140, 1200),
        ("living_room", "cleaning", 660, 720), ("bedroom", "bedding", 480, 540),
    ],
    "early_afternoon_late": [
        ("kitchen", "cooking", 780, 840), ("kitchen", "cooking", 1250, 1310),
        ("living_room", "cleaning", 1080, 1140), ("bedroom", "bedding", 840, 900),
    ],
}

def encoded_pipeline(model, scale=False):
    prep = ColumnTransformer([
        ("room", OneHotEncoder(handle_unknown="error", sparse_output=False), ["room_id"]),
        ("numbers", StandardScaler() if scale else "passthrough", FEATURES[1:]),
    ])
    return Pipeline([("preprocessing", prep), ("model", model)])

def model_choices():
    return {
        "Ridge": {
            f"alpha={a}": encoded_pipeline(Ridge(alpha=a), scale=True)
            for a in (0.1, 1, 10)
        },
        "HistGradientBoosting": {
            f"max_leaf_nodes={n}": encoded_pipeline(
                HistGradientBoostingRegressor(max_leaf_nodes=n, max_iter=200,
                                              learning_rate=0.08, early_stopping=False,
                                              random_state=42)
            ) for n in (15, 31, 63)
        },
        "CatBoost": {
            f"depth={d}": CatBoostRegressor(
                depth=d, iterations=350, learning_rate=0.08,
                loss_function="RMSE", cat_features=["room_id"], thread_count=THREADS,
                random_seed=42, verbose=False, allow_writing_files=False,
            ) for d in (4, 6, 8)
        },
    }

def report_metrics(frame, prediction):
    actual = frame[LABEL].to_numpy()
    absolute = np.abs(actual - prediction)
    critical = actual >= 20
    critical_count = int(critical.sum())
    return {
        "rows": len(actual),
        "mae": float(absolute.mean()),
        "kitchen_mae": float(absolute[frame["room_id"].eq("kitchen")].mean()),
        "high_rows": critical_count,
        "high_mae": float(absolute[critical].mean()) if critical_count else None,
        "high_recall": float((prediction[critical] >= 20).mean()) if critical_count else None,
        "false_alarm_rate": float((prediction[~critical] >= 20).mean()),
    }

def fresh_profiles():
    with TemporaryDirectory(prefix="airy-independent-") as folder:
        for i, (name, windows) in enumerate(NEW_PROFILES.items()):
            print(f"Generating fresh synthetic profile {name}", flush=True)
            generate_home(name, windows, 7300 + i * 100, Path(folder))
        return pd.read_csv(Path(folder) / "test.csv")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    options.output.mkdir(parents=True, exist_ok=True)
    train = load_split("train", 1, 42)
    validation = load_split("validation", 43, 51)
    rf = joblib.load("ai/artifacts/uniform20_model.joblib")
    rf.named_steps["model"].n_jobs = THREADS
    selected = {"Random Forest (saved)": rf}
    selection_rows = []
    start = perf_counter()
    for family, candidates in model_choices().items():
        best_score = float("inf")
        for name, model in candidates.items():
            began = perf_counter()
            model.fit(train[FEATURES], train[LABEL])
            seconds = perf_counter() - began
            prediction = model.predict(validation[FEATURES])
            metrics = report_metrics(validation, prediction)
            selection_rows.append({"model": family, "setting": name, "fit_seconds": seconds, **metrics})
            print(f"{family} {name}: validation MAE {metrics['mae']:.5f}, fit {seconds:.1f}s", flush=True)
            if metrics["mae"] < best_score:
                selected[family] = model
                best_score = metrics["mae"]
        for row in selection_rows:
            if row["model"] == family:
                row["selected"] = row["mae"] == best_score
    pd.DataFrame(selection_rows).to_csv(options.output / "validation_candidates.csv", index=False)
    scores = []
    cases = []
    profile_scores = []
    for split, frame in [
        ("validation", validation), ("existing_test", load_split("test", 52, 60)),
        ("new_profiles_test", fresh_profiles()),
    ]:
        predictions = {"Last Reading": frame["last_measured_pm25"].to_numpy()}
        predictions.update((name, predictor.predict(frame[FEATURES])) for name, predictor in selected.items())
        detail = frame[["home_id", "scenario_day", "prediction_time", "room_id", LABEL]].copy()
        for name, prediction in predictions.items():
            detail[name] = prediction
            metrics = report_metrics(frame, prediction)
            row = {"split": split, "model": name, **metrics}
            scores.append(row)
            print(json.dumps(row), flush=True)
            for profile, indices in frame.groupby("home_id").indices.items():
                profile_scores.append({"split": split, "profile": profile, "model": name,
                                       **report_metrics(frame.iloc[indices], prediction[indices])})
        cases.append(detail.assign(split=split))
    pd.DataFrame(scores).to_csv(options.output / "scores.csv", index=False)
    pd.DataFrame(profile_scores).to_csv(options.output / "profile_scores.csv", index=False)
    pd.concat(cases).to_csv(options.output / "predictions.csv", index=False)
    metadata = {
        "scikit_learn": sklearn.__version__, "catboost": catboost.__version__,
        "pandas": pd.__version__, "numpy": np.__version__, "features": FEATURES,
        "label": LABEL, "fresh_profiles": NEW_PROFILES,
        "fresh_profile_seeds": [7300, 7400], "elapsed_seconds": perf_counter()-start,
    }
    (options.output / "experiment.json").write_text(json.dumps(metadata, indent=2))

if __name__ == "__main__":
    main()
