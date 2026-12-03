# LG Airy — AI Forecasting

The AI module forecasts PM2.5 concentrations 30 minutes ahead for the living room, kitchen, and bedroom. The backend sends these forecasts to the Auto Mode controller, which selects a destination using predicted pollution and travel time. The [simulation module](../simulation/README.md) handles movement, D\* Lite pathfinding, and purification.

For app and backend setup, see the [project README](../README.md).

## Run a forecast

From the repository root, activate a Python environment and run:

```bash
python -m pip install pandas numpy joblib 'scikit-learn==1.7.2'
python -m ai.predict
```

The example loads the checked-in [model artifact](artifacts/uniform20_model.joblib) and prints JSON containing the reference time, target time, status, and forecasts for the three rooms. The recorded scikit-learn version is 1.7.2. To run a controlled simulator demonstration with the same model:

```bash
python -m ai.integration_demo
```

## How we generated the data

[The data generator](generate_data.py) reuses the project simulator’s pollution, movement, measurement, and purification rules. It runs **six synthetic household activity profiles for 60 virtual days each**. The simulator computes all three room concentrations, while the observation log records readings available to the virtual purifier during its scheduled patrols. Patrol cases use basic, slow, or irregular arrival intervals and account for travel time.

The full concentration log contains **155,520 records** (`6 profiles × 60 days × 144 ten-minute timestamps × 3 rooms`). At each eligible time, a supervised example pairs one room’s available inputs with that room’s simulated PM2.5 **30 minutes later**. Examples before all three rooms receive an initial reading, or with a target on the next day, are excluded. The final dataset contains **148,752 examples**.

| Data file | Purpose |
| --- | --- |
| [`ground_truth.csv`](data/ground_truth.csv) | Full simulated concentrations used to look up future labels. |
| [`observations.csv`](data/observations.csv) | Simulated sensor readings collected by the virtual purifier. |
| [`ai_dataset.csv`](data/ai_dataset.csv) | Forecasting inputs paired with `target_pm25_30min`. |
| [`config.json`](data/config.json) | Household profiles and generation settings. |

See the [air-quality and dataset rules](air_quality_rules.md) for details. Concentrations used as labels reflect the reference patrol and its measurement-based purification.

## Inputs and model

Training and inference use the same eight input features. Measured concentrations and forecasts are expressed in µg/m³.

| Inputs | Meaning |
| --- | --- |
| `room_id`, `hour`, `minute` | Which room to forecast and the reference time. |
| `last_measured_pm25`, `minutes_since_measurement` | The latest available reading for that room and its age. |
| `days_observed`, `historical_mean`, `polluted_day_ratio` | Number of contributing previous days, mean of their selected daily peaks, and proportion of peaks at or above 20 µg/m³. |

Historical features use observed readings from up to **14 previous calendar days**. For each contributing day, the model input uses that day’s highest observed reading within **15 minutes on either side of the target time of day**. The backend reads this history from SQLite for the current run. The model combines those summaries with the latest same-day observations. The simulator’s hidden current values and its future concentrations are kept out of the feature columns.

[Training](train_model.py) uses a scikit-learn `Pipeline` to one-hot encode `room_id` and fit a `RandomForestRegressor`. The model averages **120 trees**, with a minimum of **three samples per leaf** and a fixed random seed of **42**. Validation compared depth **8** with no explicit depth limit and selected the latter. The saved pipeline includes both preprocessing and the trained model.

## Evaluation

Dates are split chronologically within each household profile.

| Split | Virtual days | Examples |
| --- | --- | ---: |
| Training | 1–42 | 104,148 |
| Validation | 43–51 | 22,284 |
| Final test | 52–60 | 22,320 |

| Test forecast | MAE (µg/m³) |
| --- | ---: |
| Latest reading carried forward 30 minutes | 1.397 |
| Random Forest | 0.571 |

The saved results show **59.2% lower mean absolute error (MAE)** than the latest-reading baseline on held-out dates within the same six synthetic profiles. The evaluation measures forecast performance in the simulator. The separate [policy evaluation](policy_evaluation_report.md) compares room air quality and purifier travel for Auto Mode and fixed patrol over nine paired simulated days. See [model metrics](artifacts/metrics.json) and [individual test predictions](artifacts/test_predictions.csv).

## Reproduce the training and evaluation

From the repository root, using the environment above:

```bash
python -m ai.generate_data
python -m ai.train_model
python -m ai.evaluate_policies
```

Generation backs up an existing `ai/data/` directory before replacing it. Training rewrites the model, metrics, and test prediction files in `ai/artifacts/`. The policy evaluation saves a new timestamped folder in `ai/evaluation_results/`. The app and backend can use the checked-in model without running these steps.

## Backend integration

The backend requests scheduled forecasts at 10-minute virtual-time boundaries. A valid response contains all three room predictions at the same reference time. During the initial patrol, missing readings produce `initial_patrol_required`. Forecasts that cross midnight return `cross_day_horizon_not_supported`. A newly measured value updates the inputs to the next forecast. The saved model is reused for each prediction. See the [database integration notes](../backend/README_DB.md) for how past observations are stored and retrieved.
