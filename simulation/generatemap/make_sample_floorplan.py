"""예시 평면도 sample_floorplan.png 와 방 위치 힌트 sample_floorplan_rooms.json 을 만든다.

실제 평면도처럼 문 열림 호, 방 이름 글자, 약한 잡음을 넣어
floorplan_to_map.py 가 이런 것들을 걸러내는지 볼 수 있게 했다.
현관(아래쪽 벽의 틈)은 외부와 닿으므로 지도에서는 벽으로 막혀야 한다.
"""

import json
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
CELL = 24     # 한 칸 = 24px (벽 두께도 24px)
MARGIN = 60   # 이미지 여백

# 칸 단위 설계 (가로 17칸 x 세로 12칸, 바깥벽 포함)
WIDTH, HEIGHT = 17, 12
WALLS = [  # (x1, y1, x2, y2) 칸 범위, 양끝 포함
    (0, 0, 16, 0), (0, 11, 16, 11), (0, 0, 0, 11), (16, 0, 16, 11),  # 바깥벽
    (9, 0, 9, 11),    # 거실 | 주방·침실
    (9, 5, 16, 5),    # 주방 / 침실
]
DOORS = [  # 벽에서 지울 칸 범위 (x1, y1, x2, y2)
    (9, 2, 9, 3),     # 거실 ↔ 주방 (2칸 너비)
    (9, 8, 9, 8),     # 거실 ↔ 침실 (1칸 너비)
    (3, 11, 4, 11),   # 현관 (외부로 나가는 문 → 지도에서는 막혀야 함)
]
ROOMS = {  # 방 이름 글자를 쓸 위치(칸)와 앱에서 사용자가 찍을 위치
    "living_room": ("LIVING", (2, 5)),
    "kitchen": ("KITCHEN", (11, 2)),
    "bedroom": ("BEDROOM", (11, 8)),
}


def px(cx, cy):
    return MARGIN + cx * CELL, MARGIN + cy * CELL


def draw():
    w, h = 2 * MARGIN + WIDTH * CELL, 2 * MARGIN + HEIGHT * CELL
    img = np.full((h, w), 255, np.uint8)
    for x1, y1, x2, y2 in WALLS:
        (a, b), (c, d) = px(x1, y1), px(x2 + 1, y2 + 1)
        cv2.rectangle(img, (a, b), (c - 1, d - 1), 0, -1)
    for x1, y1, x2, y2 in DOORS:
        (a, b), (c, d) = px(x1, y1), px(x2 + 1, y2 + 1)
        cv2.rectangle(img, (a, b), (c - 1, d - 1), 255, -1)
        # 문 열림 호 (얇은 선) - 지도 변환 때 지워져야 하는 잡음
        r = max(c - a, d - b)
        if c - a < d - b:  # 세로 벽의 문
            cv2.ellipse(img, (a, b), (r, r), 0, 0, 90, 0, 1)
            cv2.line(img, (a, b), (a - r, b), 0, 1)
        else:              # 가로 벽의 문
            cv2.ellipse(img, (a, b), (r, r), 0, 270, 360, 0, 1)
    for label, (cx, cy) in ROOMS.values():
        x, y = px(cx, cy)
        cv2.putText(img, label, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, 0, 1, cv2.LINE_AA)
    cv2.putText(img, "SAMPLE FLOOR PLAN  (1 cell = 0.5 m)", (MARGIN, MARGIN - 25),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, 0, 1, cv2.LINE_AA)
    # 스캔한 것 같은 약한 잡음
    rng = np.random.default_rng(0)
    noise = rng.normal(0, 8, img.shape)
    img = np.clip(img.astype(float) + noise, 0, 255).astype(np.uint8)
    return img


def main():
    cv2.imwrite(str(HERE / "sample_floorplan.png"), draw())
    hints = {}
    for room_id, (_, (cx, cy)) in ROOMS.items():
        x, y = px(cx + 0.5, cy + 1.5)  # 글자 바로 아래 바닥을 찍었다고 가정
        hints[room_id] = [int(x), int(y)]
    (HERE / "sample_floorplan_rooms.json").write_text(json.dumps(hints, indent=1) + "\n", "utf-8")
    print("만듦:", HERE / "sample_floorplan.png", HERE / "sample_floorplan_rooms.json")


if __name__ == "__main__":
    main()
