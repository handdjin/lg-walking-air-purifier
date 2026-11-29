"""② 센서 감지 기록 → 가구(X) 칸 기억하기.

로봇이 하루 동안 돌아다니며 남긴 기록을 하루 단위로 받는다.

    {"date": "2026-11-01",
     "scanned":  [[x, y], ...],   # 그날 센서가 실제로 살펴본 바닥 칸
     "detected": [[x, y], ...]}   # 그중 장애물이 있던 칸

규칙 (값은 FurnitureMemory 인자로 바꿀 수 있다)
- 등록: 최근 window_days 일 안에 서로 다른 날 promote_days 번 이상 감지되면 가구(X).
  사람·가방처럼 하루 이틀만 있던 물체는 등록되지 않는다.
- 삭제: 가구 칸을 살펴봤는데 비어 있던 날이 forget_days 일 이상 쌓이면 지운다.
  '안 살펴본 날'은 세지 않는다. 로봇이 그 방에 안 갔다고 가구를 지우면 안 되기 때문이다.
- 벽(#)·문(D) 칸에는 가구를 넣지 않는다. 방 목표 칸(target)/시작/독이 가구로 막히면
  같은 방의 가장 가까운 빈 칸으로 옮긴다.

상태는 JSON 파일에 저장해 다음 날 이어서 갱신한다.

실행 예
    python simulation/generatemap/furniture_memory.py simulation/generatemap/output/house_map.json \
        simulation/generatemap/output/sensor_log.json -o simulation/generatemap/output/house_map_with_furniture.json
"""

import argparse
import json
from collections import deque
from datetime import date
from pathlib import Path


def _key(cell):
    return f"{cell[0]},{cell[1]}"


def _cell(key):
    x, y = key.split(",")
    return int(x), int(y)


class FurnitureMemory:
    def __init__(self, base_map, promote_days=3, window_days=7, forget_days=3, state=None):
        self.base = base_map  # 가구가 없는 지도 (① 의 결과)
        self.promote_days = promote_days
        self.window_days = window_days
        self.forget_days = forget_days
        # 칸별 기록: hits=감지된 날짜들(최근 window 안), misses=가구 등록 후 비어 있던 날 수
        self.cells = (state or {}).get("cells", {})
        self.last_date = (state or {}).get("last_date")

    # ---------- 저장 / 불러오기 ----------
    def to_state(self):
        return {"last_date": self.last_date, "cells": self.cells,
                "rules": {"promote_days": self.promote_days, "window_days": self.window_days,
                          "forget_days": self.forget_days}}

    def save(self, path):
        Path(path).write_text(json.dumps(self.to_state(), ensure_ascii=False, indent=1), "utf-8")

    @classmethod
    def load(cls, base_map, path, **rules):
        path = Path(path)
        state = json.loads(path.read_text("utf-8")) if path.exists() else None
        return cls(base_map, state=state, **rules)

    # ---------- 하루치 기록 반영 ----------
    def _is_floor(self, cell):
        x, y = cell
        grid = self.base["grid"]
        return 0 <= y < len(grid) and 0 <= x < len(grid[0]) and grid[y][x] == "."

    def update(self, record):
        """하루치 기록을 반영하고, 그날 새로 생기거나 지워진 가구 칸을 돌려준다."""
        today = date.fromisoformat(record["date"])
        if self.last_date and today <= date.fromisoformat(self.last_date):
            raise ValueError(f"{record['date']}는 이미 반영한 날짜({self.last_date}) 이후가 아닙니다.")
        detected = {tuple(c) for c in record["detected"] if self._is_floor(c)}
        scanned = {tuple(c) for c in record["scanned"]} | detected

        added, removed = [], []
        for cell in detected:
            info = self.cells.setdefault(_key(cell), {"hits": [], "misses": 0, "furniture": False})
            info["hits"].append(record["date"])
            info["misses"] = 0
        for key, info in list(self.cells.items()):
            cell = _cell(key)
            # 오래된 감지 날짜는 창(window) 밖으로 버린다.
            info["hits"] = [d for d in info["hits"]
                            if (today - date.fromisoformat(d)).days < self.window_days]
            if info["furniture"]:
                if cell in scanned and cell not in detected:
                    info["misses"] += 1  # 살펴봤는데 비어 있었다
                if info["misses"] >= self.forget_days:
                    info["furniture"] = False
                    info["hits"] = []
                    removed.append(cell)
            elif len(set(info["hits"])) >= self.promote_days:
                info["furniture"] = True
                info["misses"] = 0
                added.append(cell)
            if not info["furniture"] and not info["hits"]:
                del self.cells[key]  # 더 기억할 필요 없는 칸
        self.last_date = record["date"]
        return sorted(added), sorted(removed)

    def furniture_cells(self):
        return sorted(_cell(k) for k, v in self.cells.items() if v["furniture"])

    # ---------- 지도에 가구 반영 ----------
    def apply(self):
        """기본 지도에 가구 X 를 넣은 house_map 딕셔너리를 만든다."""
        grid = [list(row) for row in self.base["grid"]]
        for x, y in self.furniture_cells():
            grid[y][x] = "X"
        data = json.loads(json.dumps(self.base))  # 깊은 복사
        data["grid"] = ["".join(row) for row in grid]

        reach = _reachable(grid, _first_free(grid, data))
        for room in data["rooms"]:
            room["target"] = list(_free_cell_in_room(grid, room, room["target"], reach))
        home = next((r for r in data["rooms"] if r["id"] == "living_room"), data["rooms"][0])
        data["start"] = list(_free_cell_in_room(grid, home, data["start"], reach))
        data["dock"] = list(_free_cell_in_room(grid, home, data["dock"], reach))
        return data


def _inside(grid, cell):
    x, y = cell
    return 0 <= y < len(grid) and 0 <= x < len(grid[0])


def _reachable(grid, start):
    seen, queue = {start}, deque([start])
    while queue:
        x, y = queue.popleft()
        for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if _inside(grid, n) and grid[n[1]][n[0]] in ".D" and n not in seen:
                seen.add(n)
                queue.append(n)
    return seen


def _first_free(grid, data):
    """도달 가능 영역을 셀 기준점: 원래 시작점이 막혔으면 가장 가까운 빈 바닥."""
    sx, sy = data["start"]
    if grid[sy][sx] == ".":
        return sx, sy
    free = [(x, y) for y, row in enumerate(grid) for x, t in enumerate(row) if t == "."]
    return min(free, key=lambda c: abs(c[0] - sx) + abs(c[1] - sy))


def _free_cell_in_room(grid, room, preferred, reach):
    """preferred 가 막혔으면 같은 방 안에서 가장 가까운, 로봇이 갈 수 있는 빈 칸."""
    px, py = preferred
    if grid[py][px] == "." and (px, py) in reach:
        return px, py
    x1, y1, x2, y2 = room["bounds"]
    candidates = [(x, y) for y in range(y1, y2 + 1) for x in range(x1, x2 + 1)
                  if grid[y][x] == "." and (x, y) in reach]
    if not candidates:
        raise ValueError(f"{room['id']}에 로봇이 갈 수 있는 빈 칸이 없습니다.")
    return min(candidates, key=lambda c: (abs(c[0] - px) + abs(c[1] - py), c[1], c[0]))


def main():
    from floorplan_to_map import save_house_map

    parser = argparse.ArgumentParser(description="센서 감지 기록 → 가구(X)가 반영된 house_map.json")
    parser.add_argument("base_map", help="가구 없는 house_map.json (floorplan_to_map.py 결과)")
    parser.add_argument("log", help="하루 단위 기록 목록 JSON")
    parser.add_argument("--state", default="simulation/generatemap/output/furniture_state.json")
    parser.add_argument("--promote-days", type=int, default=3)
    parser.add_argument("--window-days", type=int, default=7)
    parser.add_argument("--forget-days", type=int, default=3)
    parser.add_argument("-o", "--output", default="simulation/generatemap/output/house_map_with_furniture.json")
    args = parser.parse_args()

    base = json.loads(Path(args.base_map).read_text("utf-8"))
    memory = FurnitureMemory.load(base, args.state, promote_days=args.promote_days,
                                  window_days=args.window_days, forget_days=args.forget_days)
    for record in json.loads(Path(args.log).read_text("utf-8")):
        if memory.last_date and record["date"] <= memory.last_date:
            continue  # 이미 반영한 날
        added, removed = memory.update(record)
        print(f"{record['date']}: 추가 {added or '-'}  삭제 {removed or '-'}")
    memory.save(args.state)
    save_house_map(memory.apply(), args.output)
    print(f"가구 칸 {len(memory.furniture_cells())}개 → {args.output}")


if __name__ == "__main__":
    main()
