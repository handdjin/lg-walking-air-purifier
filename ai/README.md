# LG Airy — AI Forecasting

Airy forecasts **PM2.5 in the living room, kitchen, and bedroom 30 minutes ahead**. The backend uses the saved Random Forest pipeline. In Auto Mode, a separate controller combines forecast concentrations with travel time to choose a destination. D\* Lite plans the route, and the purifier decides whether to start purification from its measurement on arrival. See the [project README](../README.md) for app and backend setup.

## Run a forecast

With a Python environment active, run from the repository root:

```bash
python -m pip install pandas numpy joblib 'scikit-learn==1.7.2'
python -m ai.predict
```

This example loads [the saved model](artifacts/uniform20_model.joblib) and prints the reference time, target time, status, and forecasts for all three rooms. Run `python -m ai.integration_demo` to inspect simulator observations, forecasts, and controller decisions together. The demo’s movement depends on the model predictions and the controller threshold.

## Synthetic data and labels

[The generator](generate_data.py) runs six synthetic household activity profiles for 60 virtual days each. It reuses the simulator’s pollution, natural decay, sensing, movement, and purification rules. Room concentrations are updated each virtual minute. The generator stores all three room concentrations at 10-minute boundaries, giving **155,520 records** (6 profiles × 60 days × 144 timestamps × 3 rooms).

The virtual purifier visits rooms on a scheduled patrol with basic, slow, or irregular arrival intervals that include travel time. It measures its current room on arrival and remeasures after 10 minutes without a new reading while it remains there. These simulated measurements produce **51,840 observation records**. At a 10-minute reference timestamp, the generator assembles each room’s inputs from the readings already available. The label is that room’s simulated concentration 30 minutes later, under the reference patrol and its measurement-based purification.

The generator excludes 3,528 candidate rows before all rooms have an initial reading and 3,240 whose target would fall on the next day. This leaves **148,752 examples**:

| Split | Days in each profile | Examples |
| --- | --- | ---: |
| Training | 1–42 | 104,148 |
| Validation | 43–51 | 22,284 |
| Existing test | 52–60 | 22,320 |

The [full concentration log](data/ground_truth.csv), [purifier observations](data/observations.csv), and [supervised examples](data/ai_dataset.csv) are stored separately. [Generation settings](data/config.json) and [air-quality rules](air_quality_rules.md) document the scenarios.

## Inputs and training

Training and inference use the following eight input features:

| Features | Meaning |
| --- | --- |
| `room_id`, `hour`, `minute` | Target room and forecast reference time. |
| `last_measured_pm25`, `minutes_since_measurement` | Latest measurement for that room and its age. |
| `days_observed`, `historical_mean`, `polluted_day_ratio` | Number of contributing days, mean of selected daily peaks, and fraction of those peaks at or above 20 µg/m³. |

The historical summary considers up to 14 previous calendar days. For each day with observations, it takes the highest measured value for that room within 15 minutes on either side of the target time of day. A 19:00 target uses past observations from 18:45 through 19:15. The three history fields are `0, -1, -1` when no day contributes. The generator uses earlier simulated sensor readings, and the live backend reads earlier measurements from SQLite for the same run. Both use the same summary function. The target `target_pm25_30min` comes from the full simulated concentration log and is kept separate from the inputs.

[Training](train_model.py) uses a scikit-learn pipeline that one-hot encodes the room and passes numerical features through to a `RandomForestRegressor`. The forest averages **120 trees**, uses a minimum of **three samples per leaf**, and uses seed **42**. The training script compares maximum depth **8** with **no explicit depth cap** and selects the latter by validation MAE. The preprocessing and model are saved together. CPU inference makes this a candidate for future on-device execution. Device memory, latency, and power still need measurement on the target hardware.

## Model comparison

[The comparison script](compare_models.py) loads the saved Random Forest and trains three candidate models on the same eight features and target. Each candidate’s setting is chosen by MAE on the 22,284 validation rows. Ridge compares `alpha` 0.1, 1, and 10 (selected 0.1). HistGradientBoosting compares maximum leaf counts 15, 31, and 63 (selected 63). CatBoost compares tree depths 4, 6, and 8 (selected 8).

The existing test uses the final nine dates of the original six profiles. The additional test uses **7,440 examples** from the final nine days of two new synthetic activity profiles generated with the same simulator rules. Those profiles are used only for testing. Last Reading uses the most recent measured value as the forecast.

| Model | Existing test MAE | New profiles MAE | New profiles high PM2.5 MAE |
| --- | ---: | ---: | ---: |
| **Random Forest (saved)** | **0.571** | **0.647** | **9.308** |
| HistGradientBoosting | 0.606 | 0.701 | 10.161 |
| CatBoost | 0.618 | 0.688 | 9.431 |
| Ridge | 0.859 | 0.918 | 10.670 |
| Last Reading | 1.397 | 1.429 | 20.482 |

MAE is the mean absolute prediction error in µg/m³. The high PM2.5 column covers cases with a target concentration of at least 20 µg/m³. Random Forest had the lowest overall, kitchen-only, and high PM2.5 MAE on both test sets under the settings compared. Its existing test MAE was **59.2% lower** than Last Reading. On the new profiles it predicted at least 20 µg/m³ for **58.3%** of the 247 high PM2.5 cases, so performance on these cases still has room to improve.

See [comparison scores](model_comparison/scores.csv), [saved model metrics](artifacts/metrics.json), and [individual test predictions for Random Forest](artifacts/test_predictions.csv). These tests use synthetic data. The separate [nine-day policy evaluation](policy_evaluation_report.md) compares Auto Mode with fixed patrol on simulated air quality and travel.

### Reproduce the comparison

From the repository root, using the Python environment above:

```bash
python -m pip install 'catboost==1.2.8'
python -m ai.compare_models --output ~/Desktop/airy_model_comparison
```

The script writes `scores.csv`, `validation_candidates.csv`, `profile_scores.csv`, `predictions.csv`, and `experiment.json` to the output directory. It creates the new profile data in a temporary directory and leaves the checked-in model and datasets in place.

### Regenerate data, retrain, or evaluate the control policy

```bash
python -m ai.generate_data
python -m ai.train_model
python -m ai.evaluate_policies
```

Data generation backs up an existing `ai/data/` directory before replacing it. Training rewrites the model, metrics, and test predictions in `ai/artifacts/`. Policy evaluation writes a new timestamped directory in `ai/evaluation_results/`. The comparison can be run directly with the checked-in data and model.

## Runtime integration

The backend requests forecasts at 10-minute virtual-time boundaries and returns separate predictions for the three rooms. Before the first readings are complete, it can return `initial_patrol_required`. A target on the next day returns `cross_day_horizon_not_supported`. New measurements update forecast inputs while the backend continues using the saved model. See the [forecast update verification](verify_prediction_update.py) and [SQLite integration notes](../backend/README_DB.md).

In Auto Mode the controller considers reachable rooms forecast at 20 µg/m³ or above. It scores candidates by forecast concentration minus travel minutes at the current weight of 1. The simulator starts purification when the measured concentration reaches 20 µg/m³ and stops it at 15 µg/m³ or below. See [controller logic](../simulation/controller.py) and [simulator behavior](../simulation/README.md).
