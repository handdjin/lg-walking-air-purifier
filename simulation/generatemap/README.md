# generatemap — 실제로 쓸 때 지도를 만드는 방법 (예시)

`simulation/house_map.json`은 손으로 그린 지도입니다. 실제 제품이라면 지도는 두 단계로 만들어집니다.

1. **처음 설치할 때** 사용자가 올린 평면도 이미지에서 벽, 문, 방을 찾습니다. → `floorplan_to_map.py`
2. **사용하면서** 로봇 센서가 매일 보는 장애물 중 여러 날 계속 보이는 것을 가구(`X`)로 기억하고, 치워진 가구는 지웁니다. → `furniture_memory.py`

이 폴더는 시뮬레이션과 앱 코드를 바꾸지 않습니다. 만든 지도가 `simulation.house_map.HouseMap` 검증과 `Simulator` 경로 계산을 통과하는지 확인하고, 데모의 가상 로봇 경로를 `simulation.pathfinding.DStarLite`로 계산합니다. 모두 읽기 전용으로 불러 씁니다.

## 실행

프로젝트 루트에서 실행합니다.

```sh
python3 -m venv simulation/generatemap/.venv
simulation/generatemap/.venv/bin/pip install -r simulation/generatemap/requirements.txt
simulation/generatemap/.venv/bin/python simulation/generatemap/demo.py          # output/demo_result.png 저장
simulation/generatemap/.venv/bin/python simulation/generatemap/demo.py --show   # 창으로도 보기
```

각 단계를 따로 실행할 수도 있습니다.

```sh
simulation/generatemap/.venv/bin/python simulation/generatemap/floorplan_to_map.py simulation/generatemap/sample_floorplan.png \
    --hints simulation/generatemap/sample_floorplan_rooms.json -o simulation/generatemap/output/house_map.json
simulation/generatemap/.venv/bin/python simulation/generatemap/furniture_memory.py simulation/generatemap/output/house_map.json \
    simulation/generatemap/output/sensor_log.json -o simulation/generatemap/output/house_map_with_furniture.json
```

## 파일

| 파일 | 역할 |
|---|---|
| `floorplan_to_map.py` | ① 평면도 PNG/JPG → `house_map.json` 형식 |
| `furniture_memory.py` | ② 하루 단위 센서 기록 → 가구 `X` 추가/삭제, 상태 JSON 저장 |
| `make_sample_floorplan.py` | 예시 평면도와 방 위치 힌트 생성 |
| `sample_floorplan.png` | 예시 평면도 (문 열림 호, 글자, 잡음, 현관 포함) |
| `sample_floorplan_rooms.json` | 방 위치 힌트. 앱에서 사용자가 방마다 한 번씩 찍은 위치(원본 픽셀 좌표) |
| `demo.py` | ①→② 연결 실행, 결과 그림 저장 |
| `output/` | 데모 결과 (지도, 센서 기록, 가구 상태, 그림) |

## ① 평면도 → 지도

| 단계 | OpenCV | 설명 |
|---|---|---|
| 이진화 | `threshold(OTSU)` | 어두운 픽셀 = 벽 후보 |
| 잡음 제거 | `morphologyEx(OPEN)` | 벽보다 얇은 문 열림 호, 글자, 치수선 제거 |
| 칸 크기 | 검은 픽셀 연속 길이의 최빈값 | 벽 두께를 한 칸으로 사용 (`--cell-px`로 지정 가능) |
| 문 | `morphologyEx(CLOSE)` 후 원래 벽과의 차이 | 벽 틈을 메운 부분 = 문. 바깥과 닿은 문(현관)은 벽으로 막음 |
| 방 | `connectedComponents` | 문을 메운 벽으로 나뉜 빈 공간. 이미지 가장자리와 닿으면 집 바깥 |
| 칸 변환 | 칸마다 픽셀 비율 | 벽 25% 이상 `#`, 문 25% 이상 `D`, 한 방이 50% 이상 `.` |

방 ID(`living_room`, `kitchen`, `bedroom`)는 힌트 파일로 붙입니다. 힌트가 없으면 넓은 순서로 거실, 침실, 주방을 붙이고 경고를 출력합니다. 방 목표 칸(target)은 방 중심에 가장 가까운 바닥 칸, 시작점은 거실 목표 칸, 충전 독은 거실 왼쪽 아래 모서리 칸입니다.

**한계**: `house_map.json`은 방을 직사각형(bounds)으로 나타내므로 ㄱ자 방은 직사각형 여러 개로 나눠야 합니다. 사선 벽, 손그림, 컬러 평면도는 이진화 전에 전처리가 더 필요합니다.

## ② 센서 기록 → 가구

하루 기록 형식:

```json
{"date": "2026-11-01", "scanned": [[x, y], ...], "detected": [[x, y], ...]}
```

- `scanned`: 그날 센서가 실제로 살펴본 바닥 칸
- `detected`: 그중 장애물이 감지된 칸

| 규칙 | 기본값 | 의미 |
|---|---|---|
| 등록 `promote_days` | 3 | 최근 `window_days`(7)일 안에 서로 다른 3일 감지되면 `X` |
| 삭제 `forget_days` | 3 | 가구 칸을 살펴봤는데 비어 있던 날이 3일 쌓이면 삭제 |

- 그날 살펴보지 않은 칸(예: 방문이 닫힌 날)은 삭제 근거로 세지 않습니다.
- 벽과 문 칸에는 가구를 넣지 않습니다.
- 방 목표 칸, 시작점, 독이 가구로 막히면 같은 방에서 로봇이 갈 수 있는 가장 가까운 빈 칸으로 옮깁니다.
- 상태는 `furniture_state.json`에 저장되므로 다음 날 기록만 이어서 반영할 수 있습니다.

## 데모의 가상 센서

`demo.py`의 `simulate_sensor_log`는 방 전체를 다 봤다고 가정하지 않습니다. 로봇이 실제로 움직인 칸에서 본 것만 기록합니다.

1. **경로**: 시뮬레이터와 같은 순서로 독 → 거실 → 주방 → 침실 → 독, 각 방의 목표 칸(target)으로 갑니다. 로봇은 **평면도와 전날까지 저장된 가구만 알고** `simulation.pathfinding.DStarLite`로 경로를 짭니다. 실제 물체 위치는 미리 알지 못합니다.
2. **광선 센서**: 경로의 모든 칸에서 주변 2칸(5×5) 범위의 칸마다 Bresenham 직선으로 광선을 쏩니다.
   - 벽(`#`)에 닿으면 그 뒤는 안 보입니다. 문(`D`)은 통과합니다.
   - 물체에 닿으면 물체 칸까지만 보이고 그 뒤는 가려집니다.
   - 대각선으로 넘어갈 때 양옆이 모두 막혀 있으면 모서리 틈으로 보지 못합니다.
3. **기록**: 보인 바닥 칸은 `scanned`, 보인 물체 칸은 볼 때마다 90% 확률로 `detected`에 들어갑니다. 매일 보인 칸 중 무작위 2칸을 사람·반려동물로 잘못 감지합니다.

그래서 하루에 살펴보는 바닥은 전체 134칸 중 88–107칸이고, 경로에서 먼 구석과 가구 뒤쪽 칸은 한 번도 보지 못합니다. 그림의 (d)는 하루치 경로와 보인 칸, (e)는 칸마다 며칠 보였는지를 보여 줍니다.

## 경로 다시 계산 (D* Lite)

`demo.py`의 `Patrol`은 한 칸 움직일 때마다 다음을 합니다.

1. `visible_cells`로 주변을 봅니다.
2. 로봇 지도에 없던 물체를 발견하면 `planner.update_cells(blocked=...)`로 D* Lite에 알리고 경로를 다시 계산합니다. 지도에는 가구가 있는데 비어 있는 칸을 보면 `cleared=...`로 알립니다(치운 의자).
3. 센서가 놓친 물체에 부딪히면 범퍼로 발견한 것으로 보고 같은 방식으로 다시 계산합니다.
4. 목표 칸이 물체로 막힌 것을 알게 되면 가장 가까운 빈 칸으로 목표를 바꿉니다.

하루 순찰이 끝나면 그 기록으로 `FurnitureMemory`를 갱신하고, 다음 날 순찰은 갱신된 가구 목록으로 시작합니다. 비교를 위해 같은 날을 **평면도만 아는 로봇**으로도 순찰해 다시 계산 횟수를 셉니다(그림 (i)).

| 날 | 아는 가구 칸 | 다시 계산 (가구 기억) | 다시 계산 (평면도만) |
|---|---|---|---|
| 1–3일 | 0 | 5–6회 | 5–6회 |
| 4–6일 | 7–8 | 0–2회 | 6–8회 |
| 7–10일 | 7–8 | 1–2회 | 5–6회 |
| 11–14일 | 8 | 0회 | 5–6회 |

- 7–10일에 다시 계산하는 것은 두 가지 변화 때문입니다. 하나는 치운 의자 칸이 비어 있는 것을 보고 지도에서 지우는 경우이고(9일째 `FurnitureMemory`에서 삭제), 다른 하나는 8일째 새로 들여놓은 화분을 발견하는 경우입니다(10일째 가구로 저장). 둘 다 지도에 반영된 11일부터는 다시 계산이 0회입니다.

## 데모 시나리오 (14일)

| 물체 | 있는 날 | 결과 |
|---|---|---|
| sofa | 1–14일 | 3일째 `X` 등록 |
| table | 1–14일 | 3일째 `(12,2)`, 5일째 `(13,2)` 등록. 주방 목표 칸을 덮어서 목표 칸이 `[12,1]`로 이동 |
| bed (2×2) | 1–14일 | 로봇 쪽 앞줄 `(13,8)`, `(13,9)`만 등록. 뒷줄 `(14,8)`, `(14,9)`는 앞줄에 가려 한 번도 보이지 않아 지도에 없음 |
| chair | 1–6일 | 3일째 등록, 치운 뒤 3일(7–9일) 비어 있어 9일째 삭제 |
| bag | 4일 | 하루만 있어 등록 안 됨 |
| plant | 8–14일 | 10일째 등록 |
| 사람·반려동물 | 매일 무작위 2칸 | 등록 안 됨 |

9–11일에는 침실에 들어가지 않습니다. 이 기간에도 침대는 지워지지 않습니다. 등록 날짜와 다시 계산 횟수는 센서 잡음 시드(`seed=7`)에 따라 조금 달라질 수 있습니다.
