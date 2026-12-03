# LG Airy — Proactive Mobile Air Purifier

LG Airy is a software prototype for an autonomous mobile air purifier. In a simulated three-room home, it forecasts fine particulate matter (PM2.5) 30 minutes ahead, chooses a destination in Auto Mode, and navigates there using D\* Lite. It measures air quality on arrival and uses the measured concentration to decide whether to purify.

This project was developed for the Software Engineering course in the Department of Information Systems at Hanyang University, in collaboration with LG Electronics.


<p align="center">
  <img src="docs/automatic-movement.webp" width="600">
</p>

## 1. How it works

1. **Simulate and measure.** The simulator models household activities, natural decay, and purification in the living room, kitchen, and bedroom. An initial patrol collects a reading for each room. The purifier measures on arrival and remeasures periodically while it stays in a room.
2. **Forecast.** A scikit-learn Random Forest predicts each room’s PM2.5 30 minutes ahead. Its inputs include the target room, clock time, latest reading, measurement age, and summaries of up to 14 previous days of observations. The backend checks for forecasts at 10-minute virtual-time boundaries.
3. **Select and navigate.** In Auto Mode, the controller weighs forecast PM2.5 against travel time and can revisit a room with an old reading. D\* Lite computes a route on the home grid and supports incremental replanning. In Manual Mode, the user selects a destination.
4. **Display and record.** The React Native / Expo app signs users in through Amazon Cognito and polls FastAPI for the floor plan, measurements, forecasts, device state, and recent activity. The Unity 3D viewer reads the same backend to display purifier movement and room air quality. SQLite stores run, measurement, forecast, decision, and activity records.

The app also supports starting and stopping the purifier and returning it to the dock. Device controls are separate from simulation-clock controls. A stopped or docked purifier stays in place while the simulation clock and pollution continue to advance.

## 2. Run the mobile app

From the repository root, with Node.js and npm installed:

```bash
cd mobile
npm ci
npx expo start
```

Open the project using an Expo client compatible with the SDK in [`mobile/package.json`](mobile/package.json), or press `w` in the Expo terminal to open the web version. Sign in with a project Cognito account. The app defaults to the configured hosted demo backend. To point it to another deployment, add the following to `mobile/.env.local` and restart Expo:

```dotenv
EXPO_PUBLIC_SERVER_URL=http://YOUR_COMPUTER_LAN_IP:8000
```

Use `http://127.0.0.1:8000` when the web browser and backend run on the same computer. For a phone, use the computer’s LAN IP and connect both devices to the same network. Use HTTPS for hosted deployments.

## 3. Run the Unity 3D viewer

1. In Unity Hub, add the repository's [`unity/`](unity/) folder and open it with **Unity 6000.3.29f1**.
2. Open [`Assets/Scenes/AiryHouse.unity`](unity/Assets/Scenes/AiryHouse.unity) and press **Play**.
3. Sign in with your existing LG Airy Cognito account. The viewer connects to the hosted backend over HTTPS, checks the map through `/map`, and polls `/status` for the purifier's position and room measurements.

The scene shows the purifier's movement and the latest measured PM2.5 for each room, with floor colors that reflect air quality. Press **C** to toggle the follow camera and **V** to switch to or from the purifier's viewpoint. Signed-in users can start, stop, or dock the purifier in the mobile app. The configured demo admin sees a separate **Demo Controls** menu to reset the simulation, start the clock, or advance it to 11:30.

## 4. Run the FastAPI backend locally

From the repository root on macOS or Linux, with Python installed:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install fastapi uvicorn 'PyJWT[crypto]' pandas numpy joblib 'scikit-learn==1.7.2'
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

The backend loads the checked-in [`uniform20_model.joblib`](ai/artifacts/uniform20_model.joblib) at startup. scikit-learn 1.7.2 matches the model’s recorded training version. Run a single backend process because it owns one shared in-memory simulation. The simulation clock starts automatically when the backend starts.

API requests require a Cognito **access token** as `Authorization: Bearer <access-token>`. The app supplies this header after sign-in. A direct unauthenticated request to `/` returns `401`. FastAPI’s interactive documentation is available at `http://127.0.0.1:8000/docs`.

### 4.1 API and demo controls

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/`, `/map`, `/status` | Check the API and retrieve the home map and current simulation state. |
| `GET` | `/predict`, `/history` | Request a forecast at an eligible time and read the current simulation’s activity history. |
| `POST` | `/mode`, `/move` | Select `auto` or `manual` mode and issue a manual destination request. |
| `POST` | `/device/start`, `/device/stop`, `/device/dock` | Control the purifier independently of the clock. |
| `POST` | `/reset`, `/start`, `/demo/advance-to-1130` | Reset, resume, or advance the demo clock to 11:30. These routes require the configured demo admin. |
| `POST` | `/pause`, `/step` | Pause the clock or advance the simulation by one tick while it is running. |

To move the purifier manually, send `{"mode":"manual"}` to `/mode` and check `/status` until `active_mode` is `manual`. If the purifier is already moving, the requested mode takes effect after the active route finishes. Then send `{"target_room":"kitchen"}` to `/move`. A move request made while Manual Mode is still pending returns `409`. Room IDs are `living_room`, `kitchen`, and `bedroom`.

`AIR_PURIFIER_DEMO_ADMIN_SUB` is a backend environment variable for the authorized Cognito subject. **Advance to 11:30** runs simulation ticks in batches and pauses the clock at the target. A demo reset starts a fresh run at midnight with the clock paused while preserving the previous run’s database records.

## 5. Forecasting and evaluation

The generator runs six synthetic household activity profiles for 60 virtual days each. It stores **155,520** simulated concentration records (`6 × 60 × 144 timestamps × 3 rooms`) and keeps the purifier’s simulated observations separately. Eligible room-time pairs produce **148,752** supervised examples. Each example combines information available at the reference time with the simulated concentration 30 minutes later as its label.

| Split | Days in each profile | Examples |
| --- | --- | ---: |
| Training | 1–42 | 104,148 |
| Validation | 43–51 | 22,284 |
| Test | 52–60 | 22,320 |

The Random Forest averages 120 trees. Validation compared a maximum depth of 8 with no explicit depth cap and selected the latter. On held-out dates, test MAE was **0.571 µg/m³**, compared with **1.397 µg/m³** for using the latest observed value as the forecast, a **59.2% lower MAE**. The dates are held out within the same six synthetic profiles. See [data rules](ai/air_quality_rules.md) and [saved model metrics](ai/artifacts/metrics.json).

A separate [nine-day policy evaluation](ai/policy_evaluation_report.md) compares Auto Mode with a fixed patrol. In that simulation, Auto Mode averaged 120.2 room-minutes above 20 µg/m³ per day versus 136.9 for fixed patrol, and traveled 271.6 versus 899 grid cells per day. Fixed patrol had fewer minutes above the threshold on some days. Forecast error and simulated purification outcomes are evaluated separately.

To regenerate the dataset, retrain the model, and run the paired policy evaluation, run these commands from the repository root in the Python environment above. Regeneration writes a fresh `ai/data/` directory and backs up the existing one. Training updates artifacts under `ai/artifacts/`.

```bash
python -m ai.generate_data
python -m ai.train_model
python -m ai.evaluate_policies
```

## 6. SQLite history and verification

The default database is `backend/data/app.db`. Set `AIR_PURIFIER_DB_PATH` to use another writable file. Records are grouped by `run_id` and virtual day. The same run continues across midnight, and reset creates a new run ID. Stored records survive resets and restarts. A restart begins a fresh live simulation, and the app’s `/history` endpoint reads the live simulator’s activity history. The database supports inspection of stored runs, and its past observations feed the live forecast for the current run.

From the repository root:

```bash
python -m backend.database --verify
python -m backend.verify_persistence
python -m backend.show_records
```

The verification commands use temporary databases. The inspector reads an initialized database. See the [database notes](backend/README_DB.md) for migration details and inspection options. Keep local database files, environment files, and credentials out of commits.

## 7. Repository guide

| Path | Contents |
| --- | --- |
| [`ai/`](ai/) | Synthetic data generation, Random Forest training and inference, and policy evaluation. |
| [`simulation/`](simulation/) | Home and air-quality models, device behavior, controller, and D\* Lite navigation. |
| [`backend/`](backend/) | FastAPI application, Cognito token validation, and SQLite persistence. |
| [`mobile/`](mobile/) | Expo app with sign-in, live floor plan, device controls, and activity history. |
| [`unity/`](unity/) | Unity 3D viewer with Cognito sign-in, live purifier tracking, and room air quality. |
| [`docs/`](docs/) | Course reports and system documentation. |

## 8. Team

| Member | Responsibilities |
| --- | --- |
| Haewon Kwon | Simulation, navigation, movement, and purification |
| Dongjin Son | Mobile app, interface design, visualization, and device controls |
| Yena Jo | Synthetic data, forecasting, model evaluation, and SQLite persistence |
