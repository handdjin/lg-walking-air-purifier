"""③ 위치 추정: AMCL을 단순화한 파티클 필터 데모.

실제 공기청정기는 자기 위치를 정확히 모른다. 바퀴 회전으로 계산한 이동량(오도메트리)은
바퀴가 미끄러지면 틀리고, 그 오차는 계속 쌓인다. 그래서 지도(평면도 + 가구)와 센서 관측을
비교해 위치를 고친다. 이 파일은 그 과정을 격자 위에서 보여 준다.

파티클 필터 (Monte Carlo Localization) 한 번의 반복
  1. 예측: 로봇이 한 칸 움직이라는 명령을 받으면, 모든 후보(파티클)도 같은 명령으로 움직인다.
          이때 미끄러짐을 흉내 내서 일부는 제자리에 있거나 한 칸 더 간다.
  2. 관측: 실제 로봇이 8방향 광선으로 주변 SENSOR_RANGE 칸 안의 벽·가구까지 거리를 잰다.
  3. 가중치: 각 후보 위치에서 '보였어야 할 거리'를 지도에서 계산해 실제 관측과 비교한다.
            비슷할수록 가중치가 크다.
  4. 재추출: 가중치가 큰 후보는 여러 개로 복제하고, 작은 후보는 버린다.
            소수(RANDOM_RATIO)는 지도 아무 곳에나 새로 뿌려서, 추정이 틀렸을 때 회복할 수 있게 한다.
  추정 위치 = 후보가 가장 많이 모인 칸.

실제 AMCL과 다른 점 (단순화)
  - 위치를 격자 칸 단위로만 다룬다 (실제는 연속 좌표 x, y와 방향 θ).
  - 후보 수가 고정이다 (AMCL의 A = Adaptive: 확실해지면 후보 수를 줄이는 기능은 없음).
  - LiDAR 대신 8방향, 최대 SENSOR_RANGE 칸 광선 센서를 쓴다.
  - 이동 명령은 실제 위치 기준 경로에서 만든다. 이 데모는 '위치 추정'이 얼마나 맞는지만 본다.

두 가지 상황을 실행한다.
  (A) 위치 추적: 독에서 출발하는 것은 안다. 오도메트리만 쓴 로봇과 파티클 필터를 비교한다.
  (B) 전역 위치 추정: 처음 위치를 전혀 모른다 (거실 한가운데에서 출발: 주변이 다 비어 있어
      첫 관측만으로는 어디인지 구별이 안 되는 곳). 후보를 지도 전체에 뿌리고 모이는 과정을 본다.

먼저 demo.py 를 실행해 output/house_map_with_furniture.json 을 만든 뒤, 프로젝트 루트에서:
    simulation/generatemap/.venv/bin/python simulation/generatemap/localization.py
    simulation/generatemap/.venv/bin/python simulation/generatemap/localization.py --show
결과 그림: simulation/generatemap/output/localization_result.png
"""

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

import matplotlib
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]  # simulation/generatemap → 프로젝트 루트
OUT = HERE / "output"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))  # simulation 패키지는 읽기만 한다

from demo import grid_image  # noqa: E402
from simulation.house_map import HouseMap  # noqa: E402
from simulation.pathfinding import find_path  # noqa: E402

MAP_PATH = OUT / "house_map_with_furniture.json"

N_PARTICLES = 500       # 후보 위치 수
SENSOR_RANGE = 2        # 광선이 재는 최대 거리 (칸)
DIRECTIONS = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]
SLIP_STAY = 0.10        # 바퀴가 헛돌아 제자리에 있을 확률
SLIP_OVER = 0.05        # 한 칸 더 가 버릴 확률
SENSOR_NOISE = 0.10     # 광선 하나가 한 칸 틀리게 잴 확률
RANDOM_RATIO = 0.02     # 매번 지도 전체에 새로 뿌리는 후보 비율
SNAPSHOT_STEPS = (0, 1, 3, 8)   # 그림 (B)에 보여 줄 단계
ROUNDS = 2              # 순찰 바퀴 수 (오도메트리 오차가 쌓이는 것을 보려고 두 바퀴)


# ---------------------------------------------------------------- 센서 / 이동 모델
def scan(house, pos):
    """pos에서 8방향으로 광선을 쏴서, 막힌 칸(벽·가구)까지 빈 칸이 몇 개인지 잰다.

    SENSOR_RANGE 안에 막힌 칸이 없으면 SENSOR_RANGE 를 돌려준다.
    """
    reading = []
    for dx, dy in DIRECTIONS:
        dist = 0
        while dist < SENSOR_RANGE and house.is_walkable((pos[0] + dx * (dist + 1),
                                                         pos[1] + dy * (dist + 1))):
            dist += 1
        reading.append(dist)
    return tuple(reading)


def noisy_scan(rng, reading):
    """실제 센서: 광선마다 SENSOR_NOISE 확률로 한 칸 틀린다."""
    out = []
    for d in reading:
        if rng.random() < SENSOR_NOISE:
            d = min(SENSOR_RANGE, max(0, d + rng.choice((-1, 1))))
        out.append(d)
    return tuple(out)


def likelihood(expected, observed):
    """후보 위치에서 보였어야 할 거리와 실제 관측이 얼마나 비슷한지 (클수록 비슷)."""
    p = 1.0
    for e, o in zip(expected, observed):
        p *= 0.8 if e == o else 0.15 if abs(e - o) == 1 else 0.05
    return p


def move(house, pos, step):
    """한 칸 이동. 벽·가구로 막혀 있으면 제자리."""
    nxt = (pos[0] + step[0], pos[1] + step[1])
    return nxt if house.is_walkable(nxt) else pos


def noisy_move(rng, house, pos, step):
    """실제 바퀴: 가끔 헛돌거나(제자리) 한 칸 더 간다."""
    r = rng.random()
    if r < SLIP_STAY:
        return pos
    nxt = move(house, pos, step)
    if r < SLIP_STAY + SLIP_OVER:
        nxt = move(house, nxt, step)
    return nxt


# ---------------------------------------------------------------- 파티클 필터
class ParticleFilter:
    def __init__(self, house, rng, start=None):
        self.house, self.rng = house, rng
        self.free = [(x, y) for y in range(house.height) for x in range(house.width)
                     if house.is_walkable((x, y))]
        self.expected = {c: scan(house, c) for c in self.free}  # 지도에서 미리 계산
        if start is None:
            self.particles = [rng.choice(self.free) for _ in range(N_PARTICLES)]  # 어디인지 모름
        else:
            self.particles = [tuple(start)] * N_PARTICLES                         # 출발점은 앎

    def predict(self, step):
        """1. 예측: 후보들도 같은 명령으로 움직인다 (미끄러짐 포함)."""
        self.particles = [noisy_move(self.rng, self.house, p, step) for p in self.particles]

    def update(self, observed):
        """2~4. 관측과 비교해 가중치를 주고, 가중치대로 다시 뽑는다."""
        weights = [likelihood(self.expected[p], observed) for p in self.particles]
        total = sum(weights)
        n_random = int(N_PARTICLES * RANDOM_RATIO)
        n_keep = N_PARTICLES - n_random
        # 저분산 재추출: 일정 간격으로 뽑아서 운에 덜 흔들린다
        start, step = self.rng.random() * total / n_keep, total / n_keep
        picked, acc, i = [], weights[0], 0
        for k in range(n_keep):
            u = start + k * step
            while u > acc and i < len(weights) - 1:
                i += 1
                acc += weights[i]
            picked.append(self.particles[i])
        self.particles = picked + [self.rng.choice(self.free) for _ in range(n_random)]

    def estimate(self):
        """후보가 가장 많이 모인 칸과, 그 칸 주변 1칸 안에 모인 후보 비율."""
        cell, _ = Counter(self.particles).most_common(1)[0]
        near = sum(abs(p[0] - cell[0]) + abs(p[1] - cell[1]) <= 1 for p in self.particles)
        return cell, near / N_PARTICLES


# ---------------------------------------------------------------- 시나리오
def patrol_goals(data):
    rooms = {r["id"]: r for r in data["rooms"]}
    return [tuple(rooms[r]["target"]) for r in ("living_room", "kitchen", "bedroom")] + \
        [tuple(data["dock"])]


def run(data, start, start_known, seed, rounds=ROUNDS, max_steps=800):
    """start 에서 출발해 거실 → 주방 → 침실 → 독 순찰을 rounds 번 돈다."""
    house = HouseMap(data)
    world = random.Random(seed)            # 실제 세계의 미끄러짐·센서 잡음
    pf = ParticleFilter(house, random.Random(seed + 1), start if start_known else None)
    truth = odo = tuple(start)
    history = []

    def record(step_no):
        est, conf = pf.estimate()
        history.append({"step": step_no, "truth": truth, "odo": odo, "est": est, "conf": conf,
                        "pf_err": abs(est[0] - truth[0]) + abs(est[1] - truth[1]),
                        "odo_err": abs(odo[0] - truth[0]) + abs(odo[1] - truth[1]),
                        "particles": list(pf.particles) if step_no in SNAPSHOT_STEPS else None})

    record(0)
    n = 0
    for goal in patrol_goals(data) * rounds:
        while truth != goal and n < max_steps:
            nxt = find_path(house, truth, goal)[1]
            command = (nxt[0] - truth[0], nxt[1] - truth[1])
            truth = noisy_move(world, house, truth, command)   # 실제로 간 곳 (로봇은 모름)
            odo = move(house, odo, command)                     # 바퀴 계산: 명령대로 갔다고 믿음
            pf.predict(command)
            pf.update(noisy_scan(world, scan(house, truth)))
            n += 1
            record(n)
    return history


def summarize(name, history, with_odo):
    pf = [h["pf_err"] for h in history[1:]]
    line = f"  {name}: {len(pf)}걸음, 파티클 필터 평균 오차 {np.mean(pf):.2f}칸 (최대 {max(pf)})"
    if with_odo:
        odo = [h["odo_err"] for h in history[1:]]
        line += f" / 오도메트리만 평균 {np.mean(odo):.2f}칸 (최대 {max(odo)}, 마지막 {odo[-1]})"
    print(line)
    # 마지막까지 오차 1칸 이하로 유지된 첫 걸음
    settled = next((h["step"] for i, h in enumerate(history)
                    if all(x["pf_err"] <= 1 for x in history[i:])), None)
    if settled is not None:
        print(f"    {settled}걸음째부터 끝까지 오차 1칸 이하")


def trials(data, n):
    """시드를 바꿔 n번 반복한 평균. 한 번 운 좋게 맞은 결과가 아닌지 확인한다."""
    pf_a, odo_a, odo_last, pf_b, settle_b = [], [], [], [], []
    for seed in range(n):
        a = run(data, data["dock"], True, seed)[1:]
        b = run(data, data["start"], False, seed)
        pf_a.append(np.mean([h["pf_err"] for h in a]))
        odo_a.append(np.mean([h["odo_err"] for h in a]))
        odo_last.append(a[-1]["odo_err"])
        pf_b.append(np.mean([h["pf_err"] for h in b[1:]]))
        settle_b.append(next(h["step"] for i, h in enumerate(b)
                             if all(x["pf_err"] <= 1 for x in b[i:])))
    print(f"  시드 {n}개 평균: (A) 파티클 필터 {np.mean(pf_a):.2f}칸, 오도메트리만 {np.mean(odo_a):.2f}칸 "
          f"(순찰 끝 오차 평균 {np.mean(odo_last):.1f}칸, 최대 {max(odo_last)})")
    print(f"               (B) 파티클 필터 {np.mean(pf_b):.2f}칸, 오차 1칸 이하로 자리 잡는 데 "
          f"평균 {np.mean(settle_b):.1f}걸음 (최대 {max(settle_b)})")


# ---------------------------------------------------------------- 그림
def make_figure(data, tracking, global_run, path, show):
    if not show:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.gridspec import GridSpec

    base_img = grid_image(data)
    fig = plt.figure(figsize=(20, 10))
    gs = GridSpec(2, 4, figure=fig, height_ratios=[1, 0.9])

    # (B) 전역 위치 추정: 후보가 모이는 과정
    snaps = [h for h in global_run if h["particles"] is not None]
    for col, h in enumerate(snaps):
        ax = fig.add_subplot(gs[0, col])
        ax.imshow(base_img, interpolation="nearest")
        counts = Counter(h["particles"])
        xs, ys = zip(*counts)
        sizes = [8 + 900 * counts[c] / N_PARTICLES for c in counts]
        ax.scatter(xs, ys, s=sizes, color="tab:blue", alpha=0.55, label="particles")
        ax.plot(*h["truth"], marker="*", color="crimson", ms=16, mec="white", label="true position")
        ax.set_title(f"(B{col + 1}) unknown start, step {h['step']}: "
                     f"{h['conf'] * 100:.0f}% of particles near estimate", fontsize=10)
        ax.tick_params(labelsize=7)
        if col == 0:
            ax.legend(fontsize=7, loc="lower right")

    # (A) 위치 추적: 경로 비교
    ax = fig.add_subplot(gs[1, 0:2])
    ax.imshow(base_img, interpolation="nearest")
    for key, color, label, lw in (("truth", "crimson", "true path", 3),
                                  ("odo", "gray", "odometry only (wheel count)", 1.8),
                                  ("est", "tab:blue", "particle filter estimate", 1.8)):
        xs, ys = zip(*[h[key] for h in tracking])
        off = {"truth": 0, "odo": -0.15, "est": 0.15}[key]
        ax.plot(np.array(xs) + off, np.array(ys) + off, color=color, lw=lw, label=label, alpha=0.85)
    ax.plot(*tracking[-1]["odo"], marker="X", color="gray", ms=12)
    ax.plot(*tracking[-1]["truth"], marker="*", color="crimson", ms=14, mec="white")
    ax.set_title("(A1) known start (dock): odometry drifts because of wheel slip, "
                 "the particle filter stays on the true path", fontsize=10)
    ax.legend(fontsize=8, loc="lower right")
    ax.tick_params(labelsize=7)

    # 오차 그래프
    ax = fig.add_subplot(gs[1, 2:4])
    steps = [h["step"] for h in tracking]
    ax.plot(steps, [h["odo_err"] for h in tracking], color="gray", lw=2,
            label="(A) odometry only")
    ax.plot(steps, [h["pf_err"] for h in tracking], color="tab:blue", lw=2,
            label="(A) particle filter, known start")
    ax.plot([h["step"] for h in global_run], [h["pf_err"] for h in global_run],
            color="tab:orange", lw=1.5, ls="--", label="(B) particle filter, unknown start")
    ax.set_xlabel("step (one move command)")
    ax.set_ylabel("position error (cells, Manhattan)")
    ax.set_title("(A2) position error over the patrol", fontsize=10)
    ax.legend(fontsize=8)
    ax.grid(alpha=0.3)

    fig.text(0.5, 0.005, f"{N_PARTICLES} particles, 8 rays up to {SENSOR_RANGE} cells, "
             f"slip: stay {SLIP_STAY:.0%} / overshoot {SLIP_OVER:.0%}, "
             f"sensor noise {SENSOR_NOISE:.0%} per ray", ha="center", fontsize=9)
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(path, dpi=130)
    print(f"그림 저장: {path}")
    if show:
        plt.show()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--map", type=Path, default=MAP_PATH, help="house_map 형식 JSON")
    parser.add_argument("--seed", type=int, default=3)
    parser.add_argument("--show", action="store_true", help="그림 창 띄우기")
    parser.add_argument("--trials", type=int, default=20, help="시드를 바꿔 반복한 평균 (0이면 생략)")
    args = parser.parse_args()
    if not args.map.exists():
        sys.exit(f"{args.map} 가 없습니다. 먼저 demo.py 를 실행하세요.")
    data = json.loads(args.map.read_text("utf-8"))

    print("③ 위치 추정 (단순화한 AMCL)")
    tracking = run(data, data["dock"], start_known=True, seed=args.seed)
    summarize("(A) 출발점(독)을 아는 경우", tracking, with_odo=True)
    global_run = run(data, data["start"], start_known=False, seed=args.seed)
    summarize("(B) 출발점(거실 가운데)을 모르는 경우", global_run, with_odo=False)
    if args.trials:
        trials(data, args.trials)
    make_figure(data, tracking, global_run, OUT / "localization_result.png", args.show)


if __name__ == "__main__":
    main()
