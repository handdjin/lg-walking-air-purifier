"""① 평면도 이미지(흰 바탕 + 검은 벽) → simulation/house_map.json 형식의 격자 지도.

처리 순서
1. 이진화: 회색조로 읽고 Otsu 임계값으로 어두운 픽셀을 벽 후보로 만든다.
2. 잡음 제거: 벽보다 얇은 선(문 열림 호, 글자, 치수선)은 opening으로 지운다.
3. 격자 크기: 벽 두께(가장 흔한 검은 픽셀 연속 길이)를 한 칸 크기로 쓴다.
4. 문 찾기: closing으로 벽의 틈을 메운다. 메워진 부분 = 문.
   바깥(외부)과 닿은 문은 현관이므로 로봇이 나가지 않도록 벽으로 막는다.
5. 방 찾기: 문을 메운 벽으로 나뉜 빈 공간의 연결 요소 = 방.
   이미지 가장자리와 닿은 요소는 집 바깥이다.
6. 방 이름: 사용자가 앱에서 방마다 한 번씩 찍은 위치(room_hints)로 정한다.
   힌트가 없으면 넓은 순서대로 living_room, bedroom, kitchen을 붙인다.
7. 픽셀 → 칸: 칸마다 벽/문/방 비율로 #, D, . 를 정한다.

실행 예
    python simulation/generatemap/floorplan_to_map.py simulation/generatemap/sample_floorplan.png \
        --hints simulation/generatemap/sample_floorplan_rooms.json -o simulation/generatemap/output/house_map.json
"""

import argparse
import json
from collections import deque
from pathlib import Path

import cv2
import numpy as np

ROOM_NAMES = {"living_room": "Living room", "kitchen": "Kitchen", "bedroom": "Bedroom"}
# 힌트가 없을 때 넓은 방부터 붙일 이름 (거실 > 침실 > 주방이 보통이다)
DEFAULT_ID_ORDER = ["living_room", "bedroom", "kitchen"]
OUTPUT_ORDER = ["living_room", "kitchen", "bedroom"]

WALL, DOOR, EXTERIOR = -1, -2, -3  # 픽셀 라벨 (0 이상은 방 번호)


def load_wall_mask(image_path):
    """흰 바탕/검은 벽 이미지를 읽어 벽=255, 나머지=0 인 마스크로 만든다."""
    gray = cv2.imread(str(image_path), cv2.IMREAD_GRAYSCALE)
    if gray is None:
        raise FileNotFoundError(f"이미지를 읽을 수 없습니다: {image_path}")
    gray = cv2.GaussianBlur(gray, (3, 3), 0)  # 스캔/압축 잡음 완화
    _, walls = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    return gray, walls


def estimate_wall_thickness(walls):
    """가로·세로로 이어진 검은 픽셀 길이 중 가장 흔한 값 = 벽 두께.

    긴 벽은 '가로지르는 방향'의 연속 길이(=두께)를 벽 길이만큼 많이 만들기 때문에
    최빈값이 두께가 된다.
    """
    runs = []
    for mask in (walls > 0, (walls > 0).T):
        padded = np.pad(mask, ((0, 0), (1, 1))).astype(np.int8)
        diff = np.diff(padded, axis=1)
        starts = np.argwhere(diff == 1)
        ends = np.argwhere(diff == -1)
        runs.append(ends[:, 1] - starts[:, 1])
    runs = np.concatenate(runs)
    runs = runs[runs >= 3]  # 1~2px 잡음 제외
    if runs.size == 0:
        raise ValueError("벽을 찾지 못했습니다. 흰 바탕에 검은 벽인 이미지인지 확인하세요.")
    return int(np.bincount(runs).argmax())


def _crop_to_walls(walls):
    ys, xs = np.nonzero(walls)
    y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
    return walls[y0:y1, x0:x1], (x0, y0)


def segment_floorplan(image_path, cell_px=None, max_door_cells=3.0, min_room_cells=4):
    """픽셀 단위로 벽/문/방/외부를 나눈다. 결과는 그림과 격자 변환에 함께 쓴다."""
    gray, raw = load_wall_mask(image_path)
    thickness = estimate_wall_thickness(raw)

    # 얇은 선(문 호, 글자)은 벽 두께의 절반보다 얇으므로 opening으로 사라진다.
    k = max(3, thickness // 2) | 1
    walls = cv2.morphologyEx(raw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    thickness = estimate_wall_thickness(walls)
    cell = int(cell_px or thickness)

    walls, (ox, oy) = _crop_to_walls(walls)
    pad = cell  # 집 바깥이 한 덩어리로 이어지도록 흰 여백을 둔다.
    walls = cv2.copyMakeBorder(walls, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=0)

    # closing: 커널보다 좁은 벽 틈(=문)을 메운다.
    door_px = int(round(max_door_cells * cell)) + 1
    # borderValue=0: 이미지 가장자리를 벽으로 보지 않아야 바깥 여백이 메워지지 않는다.
    closed = cv2.morphologyEx(walls, cv2.MORPH_CLOSE,
                              cv2.getStructuringElement(cv2.MORPH_RECT, (door_px, door_px)),
                              borderType=cv2.BORDER_CONSTANT, borderValue=0)
    door_mask = (closed > 0) & (walls == 0)

    # 문을 메운 벽으로 나뉜 빈 공간 = 방 후보
    free = (closed == 0).astype(np.uint8)
    n, comp = cv2.connectedComponents(free, connectivity=4)
    border_ids = set(np.unique(np.concatenate([comp[0], comp[-1], comp[:, 0], comp[:, -1]])))

    labels = np.full(walls.shape, WALL, dtype=np.int32)
    labels[comp > 0] = EXTERIOR
    rooms_px = []
    for cid in range(1, n):
        if cid in border_ids:
            continue
        area = int((comp == cid).sum())
        if area < min_room_cells * cell * cell:  # 너무 작은 칸은 잡음
            continue
        rooms_px.append((cid, area))
    for index, (cid, _) in enumerate(rooms_px):
        labels[comp == cid] = index

    # 문 조각마다 어느 방(또는 외부)과 맞닿는지 확인한다.
    dn, dcomp = cv2.connectedComponents(door_mask.astype(np.uint8), connectivity=4)
    doors = []
    grow = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    for did in range(1, dn):
        piece = dcomp == did
        if piece.sum() < 0.25 * cell * cell:
            continue
        ring = cv2.dilate(piece.astype(np.uint8), grow).astype(bool) & ~piece
        touching = set(np.unique(labels[ring])) - {WALL}
        sealed = EXTERIOR in touching or len(touching) < 2
        doors.append({"pixels": piece, "touches": touching, "sealed": sealed})
        labels[piece] = WALL if sealed else DOOR

    return {
        "gray": gray, "raw_walls": raw, "walls": walls, "labels": labels,
        "rooms_px": rooms_px, "doors": doors, "cell": cell, "thickness": thickness,
        "offset": (ox - pad, oy - pad),  # 라벨 좌표 + offset = 원본 이미지 좌표
    }


def _assign_room_ids(seg, hints):
    """방 번호 → 방 ID. 힌트(원본 이미지 픽셀 좌표)를 우선 쓴다."""
    labels, (ox, oy) = seg["labels"], seg["offset"]
    count = len(seg["rooms_px"])
    mapping = {}
    if hints:
        for room_id, (px, py) in hints.items():
            x, y = int(px) - ox, int(py) - oy
            if not (0 <= y < labels.shape[0] and 0 <= x < labels.shape[1]) or labels[y, x] < 0:
                raise ValueError(f"'{room_id}' 힌트 {px, py}가 방 안을 가리키지 않습니다.")
            if labels[y, x] in mapping:
                raise ValueError(f"'{room_id}'와 '{mapping[labels[y, x]]}'가 같은 방을 가리킵니다.")
            mapping[int(labels[y, x])] = room_id
    else:
        order = sorted(range(count), key=lambda i: -seg["rooms_px"][i][1])
        for i, room_id in zip(order, DEFAULT_ID_ORDER):
            mapping[i] = room_id
        print("[경고] 방 힌트가 없어 넓은 순서로 이름을 붙였습니다:", mapping)
    missing = [i for i in range(count) if i not in mapping]
    if missing:
        raise ValueError(f"이름이 없는 방이 {len(missing)}개 있습니다. 힌트를 추가하세요.")
    return mapping


def labels_to_grid(seg, mapping):
    """픽셀 라벨을 칸 단위로 모은다. 칸마다 가장 알맞은 기호를 고른다."""
    labels, cell = seg["labels"], seg["cell"]
    pad = cell
    labels = labels[pad:-pad, pad:-pad]  # 여백 제거 → (0,0)이 바깥벽 모서리
    h, w = labels.shape
    rows, cols = int(np.ceil(h / cell)), int(np.ceil(w / cell))
    full = np.full((rows * cell, cols * cell), EXTERIOR, dtype=np.int32)
    full[:h, :w] = labels
    blocks = full.reshape(rows, cell, cols, cell).transpose(0, 2, 1, 3).reshape(rows, cols, -1)

    grid = [["#"] * cols for _ in range(rows)]
    room_of = {}
    for y in range(rows):
        for x in range(cols):
            block = blocks[y, x]
            wall = np.mean(block == WALL)
            door = np.mean(block == DOOR)
            if door >= 0.25 and door >= wall:
                grid[y][x] = "D"
            elif wall >= 0.25:
                grid[y][x] = "#"
            else:
                values, counts = np.unique(block[block >= 0], return_counts=True)
                if values.size and counts.max() >= 0.5 * block.size:
                    grid[y][x] = "."
                    room_of[(x, y)] = mapping[int(values[counts.argmax()])]

    # 문 칸은 양쪽이 바닥으로 이어져야 한다. 어긋나 생긴 문 조각은 벽으로 되돌린다.
    changed = True
    while changed:
        changed = False
        for y in range(rows):
            for x in range(cols):
                if grid[y][x] != "D":
                    continue
                open_sides = sum(
                    0 <= nx < cols and 0 <= ny < rows and grid[ny][nx] in ".D"
                    for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))
                if open_sides < 2:
                    grid[y][x] = "#"
                    changed = True
    return grid, room_of


def _nearest_floor(cells, point):
    px, py = point
    return min(cells, key=lambda c: ((c[0] - px) ** 2 + (c[1] - py) ** 2, c[1], c[0]))


def _reachable(grid, start):
    seen, queue = {start}, deque([start])
    while queue:
        x, y = queue.popleft()
        for n in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if (0 <= n[1] < len(grid) and 0 <= n[0] < len(grid[0])
                    and grid[n[1]][n[0]] in ".D" and n not in seen):
                seen.add(n)
                queue.append(n)
    return seen


def build_house_map(grid, room_of):
    """격자와 칸별 방 ID로 rooms / start / dock 을 채워 house_map.json 딕셔너리를 만든다."""
    rooms = []
    for room_id in OUTPUT_ORDER + sorted(set(room_of.values()) - set(OUTPUT_ORDER)):
        cells = [c for c, r in room_of.items() if r == room_id]
        if not cells:
            continue
        xs, ys = [c[0] for c in cells], [c[1] for c in cells]
        bounds = [min(xs), min(ys), max(xs), max(ys)]
        centroid = (sum(xs) / len(xs), sum(ys) / len(ys))
        rooms.append({"id": room_id, "name": ROOM_NAMES.get(room_id, room_id),
                      "bounds": bounds, "target": list(_nearest_floor(cells, centroid))})

    # house_map 형식은 방을 직사각형(bounds)으로 표현하므로 겹치면 쓸 수 없다.
    for i, a in enumerate(rooms):
        for b in rooms[i + 1:]:
            ax1, ay1, ax2, ay2 = a["bounds"]
            bx1, by1, bx2, by2 = b["bounds"]
            if ax1 <= bx2 and bx1 <= ax2 and ay1 <= by2 and by1 <= ay2:
                raise ValueError(f"{a['id']}와 {b['id']}의 사각형 범위가 겹칩니다. "
                                 "ㄱ자 방은 직사각형 여러 개로 나눠야 합니다.")

    base = next(r for r in rooms if r["id"] == "living_room") if any(
        r["id"] == "living_room" for r in rooms) else rooms[0]
    start = tuple(base["target"])
    reach = _reachable(grid, start)
    unreachable = [r["id"] for r in rooms if tuple(r["target"]) not in reach]
    if unreachable:
        raise ValueError(f"문이 없어 갈 수 없는 방이 있습니다: {unreachable}")
    # 충전 독: 시작 방의 왼쪽 아래 모서리에 가장 가까운 바닥 칸
    x1, _, _, y2 = base["bounds"]
    base_cells = [c for c, r in room_of.items() if r == base["id"]]
    dock = _nearest_floor(base_cells, (x1, y2))
    return {"grid": ["".join(row) for row in grid], "rooms": rooms,
            "start": list(start), "dock": list(dock)}


def floorplan_to_house_map(image_path, hints=None, cell_px=None, max_door_cells=3.0):
    """평면도 이미지 하나로 house_map 딕셔너리를 만든다. (seg 는 시각화용)"""
    seg = segment_floorplan(image_path, cell_px=cell_px, max_door_cells=max_door_cells)
    mapping = _assign_room_ids(seg, hints)
    grid, room_of = labels_to_grid(seg, mapping)
    return build_house_map(grid, room_of), seg


def save_house_map(data, path):
    """simulation/house_map.json 과 같은 모양(격자는 한 줄에 한 행)으로 저장한다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = ",\n".join(f"    {json.dumps(r)}" for r in data["grid"])
    rooms = ",\n".join(f"    {json.dumps(r)}" for r in data["rooms"])
    text = (f'{{\n  "grid": [\n{rows}\n  ],\n  "rooms": [\n{rooms}\n  ],\n'
            f'  "start": {json.dumps(data["start"])},\n  "dock": {json.dumps(data["dock"])}\n}}\n')
    path.write_text(text, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="평면도 이미지 → house_map.json")
    parser.add_argument("image")
    parser.add_argument("--hints", help='방 위치 힌트 JSON: {"living_room": [x, y], ...} (원본 픽셀 좌표)')
    parser.add_argument("--cell-px", type=int, help="한 칸의 픽셀 수 (기본: 벽 두께 자동 추정)")
    parser.add_argument("--max-door-cells", type=float, default=3.0, help="문으로 볼 최대 틈 너비(칸)")
    parser.add_argument("-o", "--output", default="simulation/generatemap/output/house_map.json")
    args = parser.parse_args()
    hints = json.loads(Path(args.hints).read_text(encoding="utf-8")) if args.hints else None
    data, seg = floorplan_to_house_map(args.image, hints, args.cell_px, args.max_door_cells)
    save_house_map(data, args.output)
    print(f"벽 두께 {seg['thickness']}px, 한 칸 {seg['cell']}px → "
          f"{len(data['grid'][0])}x{len(data['grid'])} 격자")
    print("\n".join(data["grid"]))
    print(f"저장: {args.output}")


if __name__ == "__main__":
    main()
