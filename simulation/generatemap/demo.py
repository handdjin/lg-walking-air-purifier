"""①평면도 → 지도, ②센서 기록 → 가구 기억 을 이어서 실행하고 결과를 그림으로 저장한다.

프로젝트 루트에서:
    simulation/generatemap/.venv/bin/python simulation/generatemap/demo.py          # 그림 저장
    simulation/generatemap/.venv/bin/python simulation/generatemap/demo.py --show   # 창으로도 보기

결과는 simulation/generatemap/output/ 에 생긴다.
  house_map.json                 ① 평면도에서 만든 지도 (가구 없음)
  sensor_log.json                가상 센서 14일치 감지 기록
  furniture_state.json           ② 가구 기억 상태 (다음 날 이어서 갱신할 때 사용)
  house_map_with_furniture.json  ② 가구 X 가 반영된 최종 지도
  demo_result.png                결과 그림
"""

import argparse
import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path

import matplotlib
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]  # simulation/generatemap → 프로젝트 루트
OUT = HERE / "output"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))  # simulation 패키지는 읽기만 한다 (검증용)

import make_sample_floorplan  # noqa: E402
from floorplan_to_map import DOOR, EXTERIOR, WALL, floorplan_to_house_map, save_house_map  # noqa: E402
from furniture_memory import FurnitureMemory  # noqa: E402
from simulation import Simulator  # noqa: E402
from simulation.house_map import HouseMap  # noqa: E402
from simulation.pathfinding import DStarLite, NoPathError  # noqa: E402

DAYS = 14
FIRST_DAY = date(2026, 11, 1)

# 가상 세계의 실제 물체: 이름 -> (칸 목록, 있는 날 범위 [시작일, 끝일])
TRUE_OBJECTS = {
    "sofa": ([(2, 8), (3, 8), (4, 8)], (1, 14)),
    "table": ([(12, 2), (13, 2)], (1, 14)),          # 주방 목표 칸을 덮음 → 목표 이동
    "bed": ([(13, 8), (14, 8), (13, 9), (14, 9)], (1, 14)),
    "chair": ([(6, 3)], (1, 6)),                       # 6일 뒤 치움 → 등록 후 삭제
    "bag": ([(5, 6)], (4, 4)),                         # 하루만 → 등록 안 됨
    "plant": ([(7, 10)], (8, 14)),                     # 8일부터 → 나중에 등록
}
BEDROOM_SKIPPED_DAYS = {9, 10, 11}  # 침실 문이 닫혀 못 들어간 날 (안 본 날은 삭제 근거가 아님)
SAMPLE_DAY = 4  # 그림 (d)에 보여 줄 날 (의자와 가방이 있는 날)


SENSOR_RANGE = 2        # 센서가 보는 거리 (칸)
DETECT_PROB = 0.9       # 보이는 물체를 한 번 볼 때 감지할 확률
PEOPLE_PER_DAY = 2      # 하루에 잘못 감지되는 사람·반려동물 수


def object_cells_on(day):
    """그날 실제로 놓여 있는 물체 칸."""
    return {c for cells, (first, last) in TRUE_OBJECTS.values() if first <= day <= last
            for c in cells}


def visible_cells(grid, objects, pos):
    """pos에서 주변 SENSOR_RANGE 칸까지 광선을 쏴서 보이는 칸을 돌려준다.

    광선은 Bresenham 직선으로 한 칸씩 나아간다. 벽(#)에 닿으면 그 칸부터 안 보이고,
    물체에 닿으면 물체 칸까지만 보이고 그 뒤는 가려진다.
    대각선으로 넘어갈 때 양옆이 모두 막혀 있으면 모서리 틈으로 보지 못한다.
    """
    h, w = len(grid), len(grid[0])

    def opaque(c):
        x, y = c
        return not (0 <= x < w and 0 <= y < h) or grid[y][x] == "#" or c in objects

    seen = {pos}
    px, py = pos
    for ty in range(py - SENSOR_RANGE, py + SENSOR_RANGE + 1):
        for tx in range(px - SENSOR_RANGE, px + SENSOR_RANGE + 1):
            for prev, cell in _ray(pos, (tx, ty)):
                dx, dy = cell[0] - prev[0], cell[1] - prev[1]
                if dx and dy and opaque((prev[0] + dx, prev[1])) and opaque((prev[0], prev[1] + dy)):
                    break  # 벽 모서리 틈
                x, y = cell
                if not (0 <= x < w and 0 <= y < h) or grid[y][x] == "#":
                    break
                seen.add(cell)
                if cell in objects:
                    break  # 물체 뒤는 가려짐
    return seen


def _ray(a, b):
    """a→b Bresenham 직선의 (이전 칸, 다음 칸) 쌍."""
    (x0, y0), (x1, y1) = a, b
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x1 > x0 else -1), (1 if y1 > y0 else -1)
    err, x, y = dx + dy, x0, y0
    while (x, y) != (x1, y1):
        prev = (x, y)
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x += sx
        if e2 <= dx:
            err += dx
            y += sy
        yield prev, (x, y)


class Patrol:
    """하루 순찰. 로봇은 평면도와 어제까지 저장된 가구(known)만 알고 경로를 짠다.

    순찰 순서: 독 → 거실 → 주방 → 침실(문이 닫힌 날은 건너뜀) → 독.
    시뮬레이터처럼 방마다 목표 칸(target)으로 간다.

    한 칸 움직일 때마다
    1. visible_cells 로 주변을 본다. 광선 가림은 실제 물체 기준이다(센서는 현실을 본다).
    2. 지도에 없던 물체를 발견하면 planner.update_cells(blocked=...) 로 D* Lite에 알리고,
       지도에는 가구가 있는데 비어 있는 칸을 보면 cleared 로 알린다. → 경로 다시 계산 1회.
    3. 센서가 놓친 물체에 부딪히면(다음 칸이 실제 물체) 범퍼로 발견해 같은 방식으로 다시 계산한다.
    목표 칸이 물체로 막힌 것을 알게 되면 가장 가까운 빈 칸으로 목표를 바꿔 새로 계산한다.
    """

    def __init__(self, house, base, known, day, rng):
        self.house, self.grid, self.rng = house, base["grid"], rng
        self.objects = object_cells_on(day)          # 실제 세계 (로봇은 모름)
        self.blocked = set(known)                    # 로봇이 아는 막힌 칸
        self.scanned, self.hits = set(), set()
        self.replans = 0
        self.replan_cells = []                       # 다시 계산한 위치 (그림용)
        rooms = {r["id"]: r for r in base["rooms"]}
        order = ["living_room", "kitchen", "bedroom"]
        if day in BEDROOM_SKIPPED_DAYS:
            order.remove("bedroom")
        self.goals = [tuple(rooms[r]["target"]) for r in order] + [tuple(base["dock"])]
        self.pos = tuple(base["dock"])
        self.path = [self.pos]

    def _free_goal(self, goal):
        """goal 이 막혔다고 알고 있으면 가장 가까운, 막히지 않은 바닥 칸."""
        cells = [(x, y) for y in range(self.house.height) for x in range(self.house.width)
                 if self.house.is_walkable((x, y)) and (x, y) not in self.blocked]
        return min(cells, key=lambda c: (abs(c[0] - goal[0]) + abs(c[1] - goal[1]), c[1], c[0]))

    def _new_planner(self, goal):
        self.target = self._free_goal(goal)
        self.blocked.discard(self.pos)  # 서 있는 칸은 비어 있다
        self.planner = DStarLite(self.house, self.pos, self.target)
        self.planner.update_cells(blocked=self.blocked)

    def _sense(self):
        """주변을 보고 기록한다. 로봇 지도와 달라진 칸 (새 물체, 사라진 가구)을 돌려준다."""
        view = visible_cells(self.grid, self.objects, self.pos)
        self.scanned |= {c for c in view if self.grid[c[1]][c[0]] == "."}
        found = {c for c in view & self.objects if self.rng.random() < DETECT_PROB}
        self.hits |= found
        return found - self.blocked, (view - self.objects) & self.blocked

    def _tell_planner(self, goal, new, gone):
        """새로 알게 된 칸을 D* Lite에 반영하고 경로를 다시 계산한다."""
        self.blocked |= new
        self.blocked -= gone
        self.replans += 1
        self.replan_cells.append(self.pos)
        if self.target in new:
            self._new_planner(goal)  # 목표 칸이 막혔다 → 목표를 옮겨 새로 계산
        else:
            self.planner.update_cells(blocked=new, cleared=gone)

    def run(self, max_steps=500):
        for goal in self.goals:
            self._new_planner(goal)
            while self.pos != self.target and max_steps:
                max_steps -= 1
                new, gone = self._sense()
                if new or gone:
                    self._tell_planner(goal, new, gone)
                try:
                    nxt = self.planner.path()[1]
                except NoPathError:
                    break  # 갈 수 없으면 다음 목표로
                if nxt in self.objects:  # 센서가 놓친 물체에 부딪힘
                    self.hits.add(nxt)
                    self._tell_planner(goal, {nxt}, set())
                    continue
                self.pos = nxt
                self.planner.move_start(nxt)
                self.path.append(nxt)
        self._sense()
        return self

    def record(self, date_text):
        scan_list = sorted(self.scanned)
        people = self.rng.sample(scan_list, PEOPLE_PER_DAY)  # 지나가던 사람·반려동물 (기록 잡음)
        return {"date": date_text, "scanned": [list(c) for c in scan_list],
                "detected": [list(c) for c in sorted(self.hits | set(people))]}


def run_days(base, memory, seed=7):
    """매일: 저장된 가구로 순찰 → 그날 기록으로 FurnitureMemory 갱신 → 다음 날.

    비교용으로 같은 날을 '평면도만 아는 로봇'(가구 기억 없음)으로도 순찰해 다시 계산 횟수를 센다.
    """
    house = HouseMap(base)
    days = []
    for day in range(1, DAYS + 1):
        known = set(memory.furniture_cells())
        patrol = Patrol(house, base, known, day, random.Random(seed * 100 + day)).run()
        blind = Patrol(house, base, set(), day, random.Random(seed * 100 + day)).run()
        record = patrol.record((FIRST_DAY + timedelta(days=day - 1)).isoformat())
        added, removed = memory.update(record)
        days.append({"record": record, "path": patrol.path, "replans": patrol.replans,
                     "replan_cells": patrol.replan_cells, "blind_replans": blind.replans,
                     "known": len(known), "furniture": set(memory.furniture_cells()),
                     "added": added, "removed": removed})
    return days


def check_with_simulator(data, label):
    """simulation 쪽 HouseMap 검증 + 각 방까지 실제로 경로가 나오는지 확인."""
    house = HouseMap(data)
    steps = {}
    for room in ("kitchen", "bedroom", "living_room"):
        sim = Simulator(house)
        sim.move_to(room)
        steps[room] = sim.get_state()["remaining_steps"]
    print(f"  [{label}] HouseMap 검증 통과, 시작점에서 이동 칸 수: {steps}")


# ---------------------------------------------------------------- 그림
COLORS = {"#": (0.25, 0.25, 0.25), "D": (0.95, 0.55, 0.15), "X": (0.55, 0.33, 0.18)}
ROOM_COLORS = {"living_room": (0.80, 0.90, 1.00), "kitchen": (1.00, 0.93, 0.80),
               "bedroom": (0.87, 0.95, 0.85)}


def grid_image(data):
    grid = data["grid"]
    img = np.ones((len(grid), len(grid[0]), 3))
    for y, row in enumerate(grid):
        for x, t in enumerate(row):
            if t in COLORS:
                img[y, x] = COLORS[t]
            else:
                for room in data["rooms"]:
                    x1, y1, x2, y2 = room["bounds"]
                    if x1 <= x <= x2 and y1 <= y <= y2:
                        img[y, x] = ROOM_COLORS.get(room["id"], (1, 1, 1))
    return img


def draw_grid(ax, data, title, extra=None):
    ax.imshow(grid_image(data), interpolation="nearest")
    h, w = len(data["grid"]), len(data["grid"][0])
    ax.set_xticks(np.arange(-0.5, w), minor=True)
    ax.set_yticks(np.arange(-0.5, h), minor=True)
    ax.grid(which="minor", color="white", lw=0.4)
    ax.tick_params(which="both", length=0, labelsize=7)
    for room in data["rooms"]:
        tx, ty = room["target"]
        ax.plot(tx, ty, marker="*", color="crimson", ms=11)
        x1, y1, _, _ = room["bounds"]
        ax.text(x1 + 0.1, y1 - 0.15, room["id"], fontsize=7, va="top")
    ax.plot(*data["dock"], marker="s", color="royalblue", ms=7)
    if extra:
        extra(ax)
    ax.set_title(title, fontsize=10)


def make_figure(seg, base, days, final, path, show):
    if not show:
        matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    from matplotlib.gridspec import GridSpec

    log = [d["record"] for d in days]
    snapshots = [d["furniture"] for d in days]
    fig = plt.figure(figsize=(21, 14))
    gs = GridSpec(3, 4, figure=fig, height_ratios=[1, 1, 0.75])
    axes = np.array([[fig.add_subplot(gs[r, c]) for c in range(4)] for r in range(2)])

    # (a) 입력 평면도
    axes[0, 0].imshow(seg["gray"], cmap="gray")
    axes[0, 0].set_title("(a) input floor plan (door arcs, text, noise)", fontsize=10)
    axes[0, 0].axis("off")

    # (b) OpenCV 분할 결과
    labels = seg["labels"]
    over = np.ones(labels.shape + (3,))
    over[labels == WALL] = (0.2, 0.2, 0.2)
    over[labels == EXTERIOR] = (1, 1, 1)
    over[labels == DOOR] = (0.95, 0.4, 0.1)
    for i in range(len(seg["rooms_px"])):
        over[labels == i] = plt.cm.Pastel1(i)[:3]
    for door in seg["doors"]:
        if door["sealed"]:
            over[door["pixels"]] = (0.85, 0.1, 0.1)
    axes[0, 1].imshow(over)
    axes[0, 1].set_title(f"(b) OpenCV: walls / doors / rooms  (wall={seg['thickness']}px = 1 cell)",
                         fontsize=10)
    axes[0, 1].axis("off")
    axes[0, 1].legend(handles=[Patch(color=(0.95, 0.4, 0.1), label="door"),
                               Patch(color=(0.85, 0.1, 0.1), label="entrance -> sealed")],
                      loc="lower right", fontsize=7)

    # (c) ① 결과 격자
    draw_grid(axes[0, 2], base, "(c) step 1 result: house_map.json")

    # (d) 하루치 순찰: 경로와 광선 센서로 본 칸
    day = SAMPLE_DAY
    record, route = log[day - 1], days[day - 1]["path"]
    ax = axes[0, 3]
    img = grid_image(base)
    for x, y in record["scanned"]:
        img[y, x] = (0.55, 0.85, 0.95)
    for x, y in object_cells_on(day):
        img[y, x] = COLORS["X"]
    ax.imshow(img, interpolation="nearest")
    xs, ys = zip(*route)
    ax.plot(xs, ys, color="navy", lw=1.2, alpha=0.8)
    det = np.array(record["detected"])
    ax.scatter(det[:, 0], det[:, 1], marker="x", color="red", s=40, zorder=3)
    if days[day - 1]["replan_cells"]:
        rp = np.array(days[day - 1]["replan_cells"])
        ax.scatter(rp[:, 0], rp[:, 1], marker="o", facecolors="none", edgecolors="gold",
                   s=110, lw=2, zorder=4)
    ax.set_title(f"(d) day {day}: robot path, cells seen by rays (cyan), real objects (brown),\n"
                 "detections (red x), where D* Lite re-planned (gold o)", fontsize=10)
    ax.tick_params(labelsize=7)

    h, w = len(base["grid"]), len(base["grid"][0])
    walls = np.array([[t == "#" for t in row] for row in base["grid"]])

    def heat(ax, key, title, cmap):
        counts = np.zeros((h, w))
        for rec in log:
            for x, y in rec[key]:
                counts[y, x] += 1
        im = ax.imshow(np.ma.masked_where(walls, counts), cmap=cmap, vmin=0, vmax=DAYS)
        ax.set_title(title, fontsize=10)
        fig.colorbar(im, ax=ax, fraction=0.035)
        ax.tick_params(labelsize=7)

    # (e) 며칠 살펴봤는지 / (f) 며칠 감지됐는지
    heat(axes[1, 0], "scanned", f"(e) days each cell was seen (of {DAYS})", "Blues")
    heat(axes[1, 1], "detected", f"(f) days each cell had a detection (of {DAYS})", "magma_r")
    for name, (cells, _) in TRUE_OBJECTS.items():
        x, y = cells[0]
        axes[1, 1].annotate(name, (x, y), (x + 0.3, y - 0.5), fontsize=7, color="teal")

    # (g) 날짜별 가구 등록 여부
    ax = axes[1, 2]
    day_axis = list(range(1, DAYS + 1))
    for name, (cells, _) in TRUE_OBJECTS.items():
        known = [sum(tuple(c) in snap for c in cells) / len(cells) for snap in snapshots]
        ax.step(day_axis, [k + 0.02 * list(TRUE_OBJECTS).index(name) for k in known],
                where="mid", label=name)
    for d in BEDROOM_SKIPPED_DAYS:
        ax.axvspan(d - 0.5, d + 0.5, color="gray", alpha=0.12)
    ax.set_xticks(day_axis)
    ax.set_yticks([0, 1], ["not in map", "in map (X)"])
    ax.set_xlabel("day  (gray = bedroom not scanned)")
    ax.set_title("(g) step 2: when each object becomes / stops being X", fontsize=10)
    ax.legend(fontsize=7, loc="center right")

    # (h) ② 최종 지도
    draw_grid(axes[1, 3], final, f"(h) step 2 result after day {DAYS}:\nhouse_map_with_furniture.json")

    # (i) 날짜별 경로 다시 계산 횟수
    ax = fig.add_subplot(gs[2, :])
    xs = np.arange(1, DAYS + 1)
    ax.bar(xs - 0.2, [d["blind_replans"] for d in days], 0.4, color="#bbbbbb",
           label="robot knows floor plan only")
    ax.bar(xs + 0.2, [d["replans"] for d in days], 0.4, color="#2b7bba",
           label="robot knows floor plan + furniture saved so far")
    for x, d in zip(xs, days):
        ax.text(x + 0.2, d["replans"] + 0.1, str(d["replans"]), ha="center", fontsize=8)
    ax.set_xticks(xs)
    ax.set_xlabel("day")
    ax.set_ylabel("D* Lite re-plans")
    ax2 = ax.twinx()
    ax2.step(xs, [d["known"] for d in days], where="mid", color="#8c510a", lw=2,
             label="furniture cells known at start of day")
    ax2.set_ylabel("known furniture cells", color="#8c510a")
    ax2.set_ylim(0, max(d["known"] for d in days) * 1.6 + 1)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, fontsize=8, loc="upper right")
    ax.set_title("(i) re-plans per day: once furniture is saved, the robot plans around it "
                 "from the start and rarely has to re-plan", fontsize=10)

    fig.text(0.5, 0.005, "* = room target   ■ = dock   brown = furniture X   orange = door D",
             ha="center", fontsize=9)
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(path, dpi=130)
    print(f"그림 저장: {path}")
    if show:
        plt.show()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--show", action="store_true", help="그림 창 띄우기")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)

    print("0) 예시 평면도 만들기")
    make_sample_floorplan.main()

    print("\n1) 평면도 → 지도")
    hints = json.loads((HERE / "sample_floorplan_rooms.json").read_text("utf-8"))
    base, seg = floorplan_to_house_map(HERE / "sample_floorplan.png", hints)
    save_house_map(base, OUT / "house_map.json")
    print(f"  벽 두께 {seg['thickness']}px → 한 칸 {seg['cell']}px, "
          f"문 {sum(not d['sealed'] for d in seg['doors'])}개 (현관 {sum(d['sealed'] for d in seg['doors'])}개는 막음)")
    print("  " + "\n  ".join(base["grid"]))
    check_with_simulator(base, "①")

    print("\n2) 순찰(센서 기록) → 가구 기억 → 다음 날 순찰에 사용")
    state_path = OUT / "furniture_state.json"
    state_path.unlink(missing_ok=True)  # 데모는 매번 처음부터
    memory = FurnitureMemory(base, promote_days=3, window_days=7, forget_days=3)
    days = run_days(base, memory)
    memory.save(state_path)  # 실제로는 하루가 끝날 때마다 저장하고 다음 날 load
    log = [d["record"] for d in days]
    (OUT / "sensor_log.json").write_text(json.dumps(log), "utf-8")
    seen_days = [len(r["scanned"]) for r in log]
    print(f"  하루에 살펴본 바닥 칸: {min(seen_days)}~{max(seen_days)}칸 "
          f"(전체 바닥 {sum(row.count('.') for row in base['grid'])}칸)")
    print("  날짜        아는가구  다시계산(가구기억)  다시계산(평면도만)  변화")
    for d in days:
        change = (f"추가 {d['added']} " if d["added"] else "") + (f"삭제 {d['removed']}" if d["removed"] else "")
        print(f"  {d['record']['date']}  {d['known']:>6}칸  {d['replans']:>14}회  "
              f"{d['blind_replans']:>14}회  {change}")
    final = memory.apply()
    save_house_map(final, OUT / "house_map_with_furniture.json")
    print("  " + "\n  ".join(final["grid"]))
    moved = [(a["id"], a["target"], b["target"]) for a, b in zip(base["rooms"], final["rooms"])
             if a["target"] != b["target"]]
    for room_id, old, new in moved:
        print(f"  {room_id} 목표 칸이 가구로 막혀 {old} → {new} 로 옮김")
    check_with_simulator(final, "②")

    print()
    make_figure(seg, base, days, final, OUT / "demo_result.png", args.show)


if __name__ == "__main__":
    main()
